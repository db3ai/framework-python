"""Atomic Redis transitions shared with the db3 0.2.0 job drivers."""

from __future__ import annotations

import asyncio
import json
import math
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from importlib.resources import files
from typing import Any
from urllib.parse import parse_qs, urlsplit

_SCRIPTS = json.loads(files(__package__).joinpath("queue-scripts.json").read_text("utf-8"))


def _json(value: Any) -> str:
	"""Encode standard JSON without Python's non-portable floating point constants."""
	return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":"))


def _name(value: str) -> str:
	"""Reject empty names and delimiters that could escape a queue namespace."""
	if not isinstance(value, str) or not re.fullmatch(r"[\w.:-]{1,180}", value, re.ASCII):
		raise ValueError("Use a short, non-empty db3 name")
	return value


@dataclass(frozen=True, slots=True)
class Job:
	"""One handler invocation. The UUID stays constant across delivery attempts."""

	id: str
	uuid: str
	name: str
	data: dict[str, Any] = field(repr=False)
	attempt: int


@dataclass(frozen=True, slots=True)
class _Lease:
	"""Keep the original payload and private fencing token out of handler code."""

	id: str
	attempt: int
	token: str = field(repr=False)
	payload: dict[str, Any] = field(repr=False)


class RedisQueue:
	"""Operate on a single named queue with its own pool. Close after draining workers."""

	def __init__(self, url: str, *, prefix: str, queue: str):
		"""Use a trusted Redis URL, explicit application prefix and dedicated queue."""
		from redis.asyncio import Redis
		from redis.asyncio.retry import Retry
		from redis.backoff import NoBackoff

		parts = urlsplit(url)
		if parts.scheme not in ("redis", "rediss"):
			raise ValueError("Expected a redis:// or rediss:// URL")
		if set(parse_qs(parts.query)) - {"db"}:
			raise ValueError("Only the database number may be set in Redis URL options")
		self.prefix = _name(prefix)
		self.name = _name(queue)
		self._queue = f"{prefix}:queues:{queue}:"
		# Do not automatically repeat a push or claim after a lost response.
		options = dict(decode_responses=False, socket_connect_timeout=5, protocol=2)
		self._client = Redis.from_url(url, socket_timeout=5, retry=Retry(NoBackoff(), 0), **options)
		# XREAD waits for a signal or the Redis deadline. A normal command timeout can
		# both end an idle worker and swallow cancellation during a concurrent write.
		self._reader = Redis.from_url(url, socket_timeout=None, retry=Retry(NoBackoff(), 0), **options)

	async def __aenter__(self) -> RedisQueue:
		"""Open connections lazily on first use."""
		return self

	async def __aexit__(self, *exc: object) -> None:
		"""Close all connections owned by this queue."""
		await asyncio.gather(self._client.aclose(), self._reader.aclose())

	async def _eval(self, script: str, keys: list[str], *args: Any) -> Any:
		"""Run an upstream transition with ordered absolute Redis keys."""
		return await self._client.eval(_SCRIPTS[script], len(keys), *keys, *args)

	async def dispatch(self, name: str, data: dict[str, Any], *, max_tries: int = 3, delay: float = 0) -> str:
		"""Publish one portable job and return the broker's opaque string ID."""
		if not isinstance(data, dict) or type(max_tries) is not int or not 1 <= max_tries <= 2**53 - 1:
			raise ValueError("Expected an object and a positive max_tries")
		if not math.isfinite(delay) or not 0 <= delay <= 31536000:
			raise ValueError("Delay must be between zero and one year in seconds")
		payload = {"uuid": str(uuid.uuid4()), "displayName": name, "job": _name(name),
			"maxTries": max_tries, "data": data}
		seconds, micros = await self._client.time()
		now = seconds + micros / 1_000_000
		raw = _json({"queue": self.name, "attempts": 0, "payload": payload,
			"availableAt": now + delay, "reservedAt": None, "createdAt": now})
		p, q = self.prefix, self._queue
		value = await self._eval("push", [p+":ids", p+":jobs", q+"ready", q+"delayed", p+":wake"],
			raw, delay, now + delay, self.name)
		return value.decode("ascii")

	async def inspect(self, job_id: str) -> dict[str, Any] | None:
		"""Read an active job or retained completion in this queue. Missing receipts expire."""
		if not re.fullmatch(r"[0-9]+", job_id):
			raise ValueError("Expected a Redis job ID")
		p = self.prefix
		row = await self._eval("inspect", [p+":result:"+job_id, p+":jobs"], job_id)
		if row is None:
			return None
		status = row[0].decode()
		value = json.loads(row[1])
		record, result = value if status == "succeeded" else (value, None)
		if record["queue"] != self.name:
			return None
		return {"status": status, "payload": record["payload"], "result": result}

	async def _claim(self, seconds: float) -> _Lease | None:
		"""Reserve one eligible job. Redis assigns the attempt count using its own clock."""
		token = secrets.token_hex(16)
		p, q = self.prefix, self._queue
		row = await self._eval("claim", [q+"ready", q+"delayed", q+"reserved", p+":jobs", p+":claims"],
			token, seconds)
		if not row:
			return None
		record = json.loads(row[1])
		if record["queue"] != self.name or not isinstance(record["payload"], dict):
			raise ValueError("Invalid db3 job record")
		return _Lease(row[0].decode("ascii"), row[2], token, record["payload"])

	async def _renew(self, lease: _Lease, seconds: float) -> bool:
		"""Extend an unexpired reservation only if the original token still owns it."""
		return await self._eval("touch", [self.prefix+":claims", self._queue+"reserved"],
			lease.id, lease.token, seconds) == 1

	async def _release(self, lease: _Lease, delay: float) -> bool:
		"""Reschedule after a failed attempt and notify waiting workers."""
		p, q = self.prefix, self._queue
		return await self._eval("release", [p+":claims", q+"reserved", q+"delayed", p+":wake"],
			lease.id, lease.token, delay, 0, self.name) == 1

	async def _settle(self, lease: _Lease, *, result: str = "", ttl_ms: int = 0, error: str = "") -> bool:
		"""Commit a retained result or terminal failure atomically with lease removal."""
		p = self.prefix
		failure = ""
		if error:
			failure = _json({"id": lease.id, "connection": "redis", "queue": self.name,
				"payload": lease.payload, "exception": error,
				"failedAt": datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")})
		return await self._eval("settle", [p+":claims", self._queue+"reserved", p+":jobs",
			p+":failed", p+":result:"+lease.id, p+":results"], lease.id, lease.token, failure, result, ttl_ms) == 1

	async def _wait(self, stop: asyncio.Event) -> None:
		"""Capture the stream cursor before checking deadlines to avoid a missed wakeup."""
		q, wake = self._queue, self.prefix+":wake"
		last = await self._client.xrevrange(wake, count=1)
		cursor = last[0][0] if last else "0-0"
		delay = await self._eval("waitDeadline", [q+"ready", q+"delayed", q+"reserved"])
		if delay != 0 and not stop.is_set():
			await self._reader.xread({wake: cursor}, count=1, block=max(0, delay))
