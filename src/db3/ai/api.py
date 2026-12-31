"""Authenticated, loopback-oriented ASGI adapter for short-passage embeddings."""

from __future__ import annotations

import asyncio
import hmac
import json
from typing import Any

from .embeddings import Embeddings, InvalidInput

MAX_BODY = 65536


async def _reply(send, status: int, data: dict[str, Any] | str) -> None:
	"""Emit an OpenAI-shaped result or a sanitised error without echoing user input."""
	if isinstance(data, str):
		data = {"error": {"message": data, "type": "invalid_request_error" if status < 500 else "server_error"}}
	body = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":")).encode()
	headers = [(b"content-type", b"application/json"), (b"cache-control", b"no-store")]
	if status == 401:
		headers.append((b"www-authenticate", b"Bearer"))
	await send({"type": "http.response.start", "status": status, "headers": headers})
	await send({"type": "http.response.body", "body": body})


class EmbeddingAPI:
	"""Serve one preloaded model. Only one inference runs at a time per process."""

	def __init__(self, model: Embeddings, key: str, *, idle_seconds: int = 0):
		"""Require an explicit local bearer secret even when serving development traffic."""
		if not key.isascii() or not key.isprintable() or " " in key or len(key) < 24:
			raise ValueError("Set DB3_AI_KEY to a random ASCII token of at least 24 characters")
		if type(idle_seconds) is not int or idle_seconds < 0:
			raise ValueError("Idle timeout must be zero or a positive number of seconds")
		self._idle_seconds = idle_seconds
		self._timer = None
		self._auth = b"Bearer " + key.encode()
		self._model = model
		self._busy = asyncio.Lock()

	def _disarm(self) -> None:
		"""Cancel the pending idle deadline before starting an inference or shutting down."""
		if self._timer is not None:
			self._timer.cancel()
			self._timer = None

	def _arm(self) -> None:
		"""Release the model once after inactivity without a recurring timer."""
		self._disarm()
		if self._idle_seconds:
			self._timer = asyncio.get_running_loop().call_later(self._idle_seconds, self._model.unload)

	async def _lifespan(self, receive, send) -> None:
		"""Start the idle deadline at readiness and release the model on shutdown."""
		if (await receive())["type"] == "lifespan.startup":
			self._arm()
			await send({"type": "lifespan.startup.complete"})
		if (await receive())["type"] == "lifespan.shutdown":
			self._disarm()
			await asyncio.to_thread(self._model.unload)
			await send({"type": "lifespan.shutdown.complete"})

	async def __call__(self, scope, receive, send) -> None:
		"""Authenticate before parsing, bound request size and reject unsupported routes."""
		if scope["type"] == "lifespan":
			return await self._lifespan(receive, send)
		if scope["type"] != "http":
			raise RuntimeError("Only HTTP is supported")
		auth = [v for k, v in scope["headers"] if k.lower() == b"authorization"]
		if len(auth) != 1 or not hmac.compare_digest(auth[0], self._auth):
			return await _reply(send, 401, "Invalid credentials")
		path = scope["path"]
		if path not in ("/v1/models", "/v1/embeddings"):
			return await _reply(send, 404, "Unknown endpoint")
		if path == "/v1/models" and scope["method"] == "GET":
			return await _reply(send, 200, {"object": "list", "data": [
				{"id": self._model.name, "object": "model", "owned_by": "local", "created": 0}]})
		if path != "/v1/embeddings" or scope["method"] != "POST":
			return await _reply(send, 405, "Method not allowed")
		content_type = dict(scope["headers"]).get(b"content-type", b"")
		if content_type.split(b";")[0].strip().lower() != b"application/json":
			return await _reply(send, 415, "Expected application/json")
		body = bytearray()
		try:
			async with asyncio.timeout(10):
				while True:
					message = await receive()
					if message["type"] == "http.disconnect":
						return
					chunk = message.get("body", b"")
					if len(body) + len(chunk) > MAX_BODY:
						return await _reply(send, 413, "Request too large")
					body.extend(chunk)
					if not message.get("more_body"):
						break
		except TimeoutError:
			return await _reply(send, 408, "Request timed out")
		try:
			request = json.loads(body.decode("utf-8"))
		except (ValueError, RecursionError):
			return await _reply(send, 400, "Invalid JSON")
		if self._busy.locked():
			return await _reply(send, 429, "Model busy")
		try:
			async with self._busy:
				self._disarm()
				try:
					response = await asyncio.to_thread(self._model.create, request)
				finally:
					self._arm()
		except InvalidInput as error:
			return await _reply(send, 400, str(error))
		except Exception:
			return await _reply(send, 500, "Inference failed")
		await _reply(send, 200, response)
