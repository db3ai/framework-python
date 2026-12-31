"""Perform short-passage CPU inference with one shared, bounded ONNX session."""

from __future__ import annotations

import asyncio
import base64
import threading
from typing import Any

from .. import Job, RejectJob
from .models import ModelStore

DIMENSIONS = 384
MAX_TOKENS = 256
MAX_BATCH = 8


class InvalidInput(ValueError):
	"""A permanent input error suitable for a public error message."""


class Embeddings:
	"""Run MiniLM offline and share one model instance between application requests."""

	def __init__(self, store: ModelStore | None = None, *, threads: int = 2):
		"""Bound inference parallelism without initialising any native dependency."""
		if type(threads) is not int or not 1 <= threads <= 32:
			raise ValueError("Expected 1 to 32 CPU threads")
		self.store = store or ModelStore()
		self.name = self.store.name
		self.threads = threads
		self._lock = threading.RLock()
		self._session = None
		self._tokenizer = None

	def load(self) -> None:
		"""Verify files and start a CPU-only session once. No downloads occur here."""
		with self._lock:
			if self._session is not None:
				return
			self.store.verify()
			from onnxruntime import InferenceSession, SessionOptions, disable_telemetry_events
			from tokenizers import Tokenizer

			disable_telemetry_events()
			tokenizer = Tokenizer.from_file(str(self.store.tokenizer_path))
			# The downloaded tokenizer defaults to fixed 128-token padding and truncation.
			# Process each item separately so batch neighbours cannot change quantisation.
			tokenizer.truncation = None
			tokenizer.padding = None
			options = SessionOptions()
			options.intra_op_num_threads = self.threads
			options.inter_op_num_threads = 1
			options.enable_cpu_mem_arena = False
			options.add_session_config_entry("session.intra_op.allow_spinning", "0")
			self._tokenizer = tokenizer.compile()
			self._session = InferenceSession(str(self.store.model_path), sess_options=options,
				providers=["CPUExecutionProvider"])

	def unload(self) -> None:
		"""Wait for active inference before releasing the model and tokenizer handles."""
		with self._lock:
			self._session = self._tokenizer = None

	def _encode(self, text: str) -> list[int]:
		"""Encode one passage including special tokens without silently dropping text."""
		if not isinstance(text, str) or not text.strip() or len(text) > 8192:
			raise InvalidInput("Expected nonblank text of at most 8192 characters")
		try:
			text.encode("utf-8")
		except UnicodeError as error:
			raise InvalidInput("Expected valid Unicode text") from error
		ids = self._tokenizer.encode(text).ids
		if len(ids) <= 2 or len(ids) > MAX_TOKENS:
			raise InvalidInput("Use 1 to 254 text tokens per passage")
		return ids

	def _infer(self, ids: list[int], encoding: str) -> list[float] | str:
		"""Mean pool unpadded hidden states and return an L2-normalised float32 vector."""
		import numpy as np

		tokens = np.asarray([ids], dtype=np.int64)
		inputs = {"input_ids": tokens, "attention_mask": np.ones_like(tokens),
			"token_type_ids": np.zeros_like(tokens)}
		hidden = self._session.run(["last_hidden_state"], inputs)[0]
		vector = hidden[0].mean(axis=0)
		norm = np.linalg.norm(vector)
		if vector.shape != (DIMENSIONS,) or not np.isfinite(norm) or norm <= 0:
			raise RuntimeError("Invalid embedding output")
		vector /= norm
		if encoding == "base64":
			return base64.b64encode(vector.astype("<f4").tobytes()).decode("ascii")
		return vector.tolist()

	def create(self, request: dict[str, Any]) -> dict[str, Any]:
		"""Handle the string-input subset of the OpenAI embeddings request and response."""
		if not isinstance(request, dict) or set(request) - {"model", "input", "encoding_format", "dimensions"}:
			raise InvalidInput("Unsupported embeddings request")
		if request.get("model") != self.name:
			raise InvalidInput("Unknown model. Use the exact ID from /v1/models")
		encoding = request.get("encoding_format", "float")
		if request.get("dimensions", DIMENSIONS) != DIMENSIONS or encoding not in ("float", "base64"):
			raise InvalidInput("Expected 384 dimensions and float or base64 encoding")
		texts = request.get("input")
		if isinstance(texts, str):
			texts = [texts]
		if not isinstance(texts, list) or not 1 <= len(texts) <= MAX_BATCH:
			raise InvalidInput("Provide a string or up to eight strings")
		with self._lock:
			self.load()
			rows = [self._encode(text) for text in texts]
			data = [{"index": index, "object": "embedding", "embedding": self._infer(ids, encoding)}
				for index, ids in enumerate(rows)]
			total = sum(map(len, rows))
			return {"object": "list", "data": data, "model": self.name,
				"usage": {"prompt_tokens": total, "total_tokens": total}}

	async def handle(self, job: Job) -> dict[str, Any]:
		"""Use the HTTP payload as a Redis job and reject invalid requests permanently."""
		try:
			return await asyncio.to_thread(self.create, job.data)
		except InvalidInput as error:
			raise RejectJob() from error
