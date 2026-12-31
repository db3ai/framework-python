"""Async job slots with renewable Redis leases and graceful shutdown."""

from __future__ import annotations

import asyncio
import copy
import math
import random
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .queue import Job, RedisQueue, _json, _Lease, _name

Handler = Callable[[Job], Awaitable[Any]]


class RejectJob(Exception):
	"""Mark invalid input as terminal. Messages never enter shared error records."""


@dataclass(frozen=True, slots=True)
class Attempt:
	"""Outcome of a single claim. A lost lease never implies a committed result."""

	id: str
	status: str
	attempt: int


def _number(value: Any) -> bool:
	"""Accept finite JSON numbers, excluding booleans."""
	return type(value) in (int, float) and abs(value) <= 2**53 - 1 and math.isfinite(value)


def _delay(lease: _Lease, fallback: float) -> float:
	"""Apply the db3 linear or exponential retry policy with optional equal jitter."""
	policy = lease.payload.get("backoff")
	if not isinstance(policy, dict) or policy.get("strategy") not in ("linear", "exponential"):
		return fallback
	initial, maximum = policy.get("initialSeconds"), policy.get("maxSeconds")
	if not (_number(initial) and _number(maximum) and 0 <= initial <= maximum <= 31536000):
		return fallback
	factor = lease.attempt if policy["strategy"] == "linear" else 2 ** min(lease.attempt - 1, 100)
	delay = min(initial * factor, maximum)
	if policy.get("jitter") is True:
		delay *= (1 + random.random()) / 2
	return math.ceil(delay)


class Worker:
	"""Run registered async functions in bounded slots on one dedicated queue."""

	def __init__(self, queue: RedisQueue, handlers: Mapping[str, Handler], *, slots: int = 1,
			lease_seconds: float = 60, timeout: float = 300, retry_seconds: float = 5,
			result_ttl: int = 60):
		"""Configure second-based limits. A zero result TTL disables receipt storage."""
		if not handlers or not all(callable(fn) for fn in handlers.values()):
			raise ValueError("Register at least one job handler")
		if type(slots) is not int or slots < 1:
			raise ValueError("Slots must be a positive integer")
		if not all(_number(x) and 0 < x <= 31536000 for x in (lease_seconds, timeout)):
			raise ValueError("Lease and handler timeout must be positive seconds")
		if not _number(retry_seconds) or not 0 <= retry_seconds <= 31536000:
			raise ValueError("Invalid retry delay")
		if type(result_ttl) is not int or not 0 <= result_ttl <= 31536000:
			raise ValueError("Invalid result lifetime")
		self.queue = queue
		self.handlers = {_name(name): fn for name, fn in handlers.items()}
		self.slots, self.lease, self.timeout = slots, lease_seconds, timeout
		self.retry_seconds, self.ttl_ms = retry_seconds, result_ttl * 1000

	async def _invoke(self, lease: _Lease) -> str:
		"""Resolve only local registrations and isolate the durable payload from mutations."""
		payload = lease.payload
		name, uid, data = payload.get("job"), payload.get("uuid"), payload.get("data")
		if not isinstance(name, str) or name not in self.handlers or payload.get("chained"):
			raise RejectJob()
		if not isinstance(uid, str) or not uid or not isinstance(data, dict):
			raise RejectJob()
		if type(payload.get("maxTries")) is not int or payload["maxTries"] < 1:
			raise RejectJob()
		if "retryUntil" in payload and not _number(payload["retryUntil"]):
			raise RejectJob()
		job = Job(lease.id, uid, name, copy.deepcopy(data), lease.attempt)
		async with asyncio.timeout(self.timeout):
			result = await self.handlers[name](job)
		if not self.ttl_ms:
			return ""
		try:
			return _json(result)
		except (TypeError, ValueError, RecursionError) as exc:
			raise RejectJob() from exc

	async def _failure(self, lease: _Lease, exc: Exception) -> str:
		"""Retry within the envelope budget. Never copy provider errors into Redis."""
		delay = _delay(lease, self.retry_seconds)
		deadline = lease.payload.get("retryUntil")
		if (not isinstance(exc, RejectJob) and lease.attempt < lease.payload["maxTries"]
				and (deadline is None or time.time() + delay <= deadline)):
			return "released" if await self.queue._release(lease, delay) else "lost"
		reason = "Rejected job" if isinstance(exc, RejectJob) else "Handler failed"
		if isinstance(exc, TimeoutError):
			reason = "Job timed out"
		return "failed" if await self.queue._settle(lease, error=reason) else "lost"

	async def _run(self, lease: _Lease) -> str:
		"""Renew only during execution. Broker errors never become application retries."""
		task = asyncio.create_task(self._invoke(lease))
		try:
			while not task.done():
				done, _ = await asyncio.wait({task}, timeout=self.lease / 3)
				if not done and not await self.queue._renew(lease, self.lease):
					return "lost"
			try:
				result = task.result()
			except Exception as exc:
				return await self._failure(lease, exc)
			owned = await self.queue._settle(lease, result=result, ttl_ms=self.ttl_ms)
			return "succeeded" if owned else "lost"
		finally:
			if not task.done():
				task.cancel()
			await asyncio.gather(task, return_exceptions=True)

	async def work_once(self) -> Attempt | None:
		"""Process at most one delivery without waiting for future jobs."""
		lease = await self.queue._claim(self.lease)
		if lease is None:
			return None
		return Attempt(lease.id, await self._run(lease), lease.attempt)

	async def _slot(self, stop: asyncio.Event) -> None:
		"""Block on queue notifications or the next Redis deadline while idle."""
		while not stop.is_set():
			if await self.work_once() is not None:
				continue
			waiters = {asyncio.create_task(self.queue._wait(stop)), asyncio.create_task(stop.wait())}
			try:
				done, _ = await asyncio.wait(waiters, return_when=asyncio.FIRST_COMPLETED)
				for task in done:
					task.result()
			finally:
				for task in waiters:
					task.cancel()
				await asyncio.gather(*waiters, return_exceptions=True)

	async def serve(self, stop: asyncio.Event) -> None:
		"""Run all slots until the host signals drain. Let already claimed jobs finish."""
		async with asyncio.TaskGroup() as group:
			for _ in range(self.slots):
				group.create_task(self._slot(stop))
