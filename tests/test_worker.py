"""Integration tests for durable attempts, process-local slots and queue isolation."""

import asyncio
import json
import os
import secrets
import time
import unittest

from db3 import RedisQueue, Worker, RejectJob


class WorkerTests(unittest.IsolatedAsyncioTestCase):
	"""Each case owns an isolated prefix on the disposable Redis fixture."""

	async def asyncSetUp(self):
		"""Refuse production endpoints and close the scoped client after each case."""
		self.url = os.environ["DB3_TEST_REDIS_URL"]
		self.assertRegex(self.url, r"^redis://127\.0\.0\.1:\d+/0$")
		self.prefix = "db3_queue_test_" + secrets.token_hex(12)
		self.q = await self.enterAsyncContext(RedisQueue(self.url, prefix=self.prefix, queue="ai"))

	async def test_retry_preserves_data_and_identity(self):
		"""Retries receive the original JSON despite mutation inside a handler."""
		calls = []

		async def transient(job):
			"""Fail once before the external service returns a response."""
			calls.append((job.attempt, job.uuid))
			if len(calls) == 1:
				job.data["tags"].append("mutated")
				raise RuntimeError("temporary")
			return job.data

		data = {"tags": [], "number": 2**53-1, "text": "Crème 🧪", "empty": None}
		job_id = await self.q.dispatch("test", data, max_tries=2)
		worker = Worker(self.q, {"test": transient}, retry_seconds=0)
		self.assertEqual((await worker.work_once()).status, "released")
		self.assertEqual((await worker.work_once()).status, "succeeded")
		record = await self.q.inspect(job_id)
		self.assertEqual(record["result"], data)
		self.assertEqual(calls, [(1, calls[0][1]), (2, calls[0][1])])
		self.assertGreater(await self.q._client.pttl(self.prefix+":result:"+job_id), 0)

	async def test_unknown_job_and_invalid_data(self):
		"""Exercise terminal paths without importing code named by a payload."""
		async def invalid(job):
			"""Reject user input without leaking provider error details."""
			raise RejectJob("private details")

		worker = Worker(self.q, {"valid": invalid})
		for name in ("unregistered", "valid"):
			job_id = await self.q.dispatch(name, {}, max_tries=3)
			self.assertEqual((await worker.work_once()).status, "failed")
			self.assertIsNone(await self.q.inspect(job_id))
			record = json.loads(await self.q._client.lindex(self.prefix+":failed", 0))
			self.assertEqual(record["id"], job_id)
			self.assertEqual(record["exception"], "Rejected job")
			self.assertEqual(record["payload"]["job"], name)
		self.assertIsNone(await worker.work_once())

	async def test_timeout_and_retry_limit(self):
		"""A timed out delivery consumes its attempt and stops at the limit."""
		async def stall(job):
			"""Simulate an unresponsive provider."""
			await asyncio.Event().wait()

		await self.q.dispatch("test", {}, max_tries=2)
		worker = Worker(self.q, {"test": stall}, timeout=0.03, retry_seconds=0)
		self.assertEqual((await worker.work_once()).status, "released")
		self.assertEqual((await worker.work_once()).status, "failed")
		self.assertIsNone(await worker.work_once())

	async def test_deadline_and_backoff(self):
		"""Respect the retry deadline and producer-supplied linear delay."""
		async def broken(job):
			"""Fail before producing a receipt."""
			raise RuntimeError("secret token")

		for expired in (True, False):
			job_id = await self.q.dispatch("test", {}, max_tries=3)
			key = self.prefix + ":jobs"
			record = json.loads(await self.q._client.hget(key, job_id))
			record["payload"].update(backoff={"strategy": "linear", "initialSeconds": 20,
				"maxSeconds": 40, "jitter": False}, retryUntil=time.time() + (1 if expired else 120))
			await self.q._client.hset(key, job_id, json.dumps(record))
			outcome = await Worker(self.q, {"test": broken}).work_once()
			self.assertEqual(outcome.status, "failed" if expired else "released")
			if not expired:
				score = await self.q._client.zscore(self.prefix+":queues:ai:delayed", job_id)
				self.assertAlmostEqual(score - time.time(), 20, delta=2)

	async def test_fenced_expired_claim(self):
		"""The original worker cannot settle, renew or retry another worker's reservation."""
		job_id = await self.q.dispatch("test", {})
		old = await self.q._claim(0.05)
		await asyncio.sleep(0.1)
		new = await self.q._claim(30)
		self.assertEqual((new.id, new.attempt), (job_id, 2))
		self.assertFalse(await self.q._renew(old, 60))
		self.assertFalse(await self.q._release(old, 0))
		self.assertFalse(await self.q._settle(old, result='"old"', ttl_ms=60000))
		self.assertTrue(await self.q._settle(new, result='"new"', ttl_ms=60000))
		self.assertEqual((await self.q.inspect(job_id))["result"], "new")

	async def test_lease_renewal(self):
		"""Slow asynchronous work retains its reservation beyond the initial lease."""
		started, finish = asyncio.Event(), asyncio.Event()

		async def slow(job):
			"""Keep the application busy across multiple heartbeats."""
			started.set()
			await finish.wait()
			return True

		await self.q.dispatch("test", {})
		worker = Worker(self.q, {"test": slow}, lease_seconds=0.45)
		task = asyncio.create_task(worker.work_once())
		await asyncio.wait_for(started.wait(), 2)
		await asyncio.sleep(0.75)
		self.assertIsNone(await self.q._claim(1))
		finish.set()
		self.assertEqual((await task).status, "succeeded")

	async def test_lease_loss_cancels_handler(self):
		"""A worker that no longer owns its lease stops executing the async handler."""
		started, cancelled = asyncio.Event(), asyncio.Event()

		async def slow(job):
			"""Signal that cancellation ran handler cleanup."""
			started.set()
			try:
				await asyncio.Event().wait()
			finally:
				cancelled.set()

		job_id = await self.q.dispatch("test", {})
		task = asyncio.create_task(Worker(self.q, {"test": slow}, lease_seconds=0.3).work_once())
		await asyncio.wait_for(started.wait(), 2)
		await self.q._client.hdel(self.prefix+":claims", job_id)
		self.assertEqual((await asyncio.wait_for(task, 2)).status, "lost")
		self.assertTrue(cancelled.is_set())
		self.assertEqual((await self.q.inspect(job_id))["status"], "queued")

	async def test_concurrency_and_drain(self):
		"""Two slots process two jobs concurrently and leave the third queued on shutdown."""
		seen = set()
		full, stop, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()

		async def handle(job):
			"""Hold both slots while the caller requests shutdown."""
			seen.add(job.id)
			if len(seen) == 2:
				full.set()
			await finish.wait()
			return job.id

		ids = [await self.q.dispatch("test", {}) for _ in range(3)]
		worker = Worker(self.q, {"test": handle}, slots=2)
		task = asyncio.create_task(worker.serve(stop))
		await asyncio.wait_for(full.wait(), 2)
		stop.set()
		finish.set()
		await asyncio.wait_for(task, 2)
		self.assertEqual(seen, set(ids[:2]))
		self.assertEqual((await self.q.inspect(ids[2]))["status"], "queued")

	async def test_wake_deadline_and_idle_shutdown(self):
		"""Wake an idle worker, respect a future deadline and interrupt a blocked read."""
		stop, completed = asyncio.Event(), asyncio.Event()

		async def handle(job):
			"""Signal completion to the host."""
			completed.set()

		worker = Worker(self.q, {"test": handle}, result_ttl=0, slots=2)
		task = asyncio.create_task(worker.serve(stop))
		await asyncio.sleep(0.1)
		start = time.monotonic()
		job_id = await self.q.dispatch("test", {}, delay=0.15)
		await asyncio.wait_for(completed.wait(), 3)
		self.assertGreaterEqual(time.monotonic()-start, 0.13)
		stop.set()
		await asyncio.wait_for(task, 2)
		self.assertIsNone(await self.q.inspect(job_id))

	async def test_queue_isolation(self):
		"""A shared prefix must not cause the Python AI worker to claim unrelated jobs."""
		async with RedisQueue(self.url, prefix=self.prefix, queue="mail") as other:
			job_id = await other.dispatch("test", {})
			self.assertIsNone(await self.q._claim(2))
			self.assertIsNone(await self.q.inspect(job_id))
			self.assertEqual((await other.inspect(job_id))["status"], "queued")
