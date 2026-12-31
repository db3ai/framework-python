"""End-to-end checks for the example process and its signal handling."""

import asyncio
import os
import sys
import unittest

from db3 import RedisQueue


class ExampleProcessTests(unittest.IsolatedAsyncioTestCase):
	"""Use broker notifications to observe results from an independent Python process."""

	async def test_warm_worker(self):
		"""Let a worker idle beyond the command timeout, process two jobs and drain on SIGTERM."""
		url, prefix = os.environ["DB3_TEST_REDIS_URL"], os.environ["QUEUE_REDIS_PREFIX"]
		self.assertRegex(url, r"^redis://127\.0\.0\.1:\d+/0$")
		self.assertTrue(prefix.startswith("db3_queue_test_"))
		self.assertEqual(os.environ["QUEUE_REDIS_URL"], url)
		async with RedisQueue(url, prefix=prefix, queue="ai") as queue:
			async with queue._reader.pubsub() as events:
				await events.subscribe(prefix + ":results")
				worker = await asyncio.create_subprocess_exec(sys.executable, "examples/ai_worker.py", "--slots", "2")
				try:
					async with asyncio.timeout(15):
						messages = events.listen()
						self.assertEqual((await anext(messages))["type"], "subscribe")
						await asyncio.sleep(6)
						self.assertIsNone(worker.returncode)
						expected = {
							await queue.dispatch("ai.classify", {"text": "Password reset"}): "support",
							await queue.dispatch("ai.classify", {"text": "Please send a quote"}): "sales",
						}
						for _ in range(2):
							job_id = (await anext(messages))["data"].decode()
							self.assertEqual((await queue.inspect(job_id))["result"], {"label": expected.pop(job_id)})
						await messages.aclose()
				finally:
					if worker.returncode is None:
						worker.terminate()
					try:
						await asyncio.wait_for(worker.wait(), 4)
					except TimeoutError:
						worker.kill()
						await worker.wait()
						raise
				self.assertEqual(worker.returncode, 0)
