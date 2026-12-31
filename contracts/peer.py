"""One Python producer or consumer for the shared Redis contract harness."""

import asyncio
import json
import os
import sys

from db3 import Job, RedisQueue, Worker


async def preview(job: Job) -> dict:
	"""Return the exact data so other drivers can check the wire format."""
	return {"worker": "python", "input": job.data}


async def main() -> None:
	"""Use the same test-only command line as the Go and Rust peers."""
	url = os.environ["DB3_TEST_REDIS_URL"]
	prefix = sys.argv[1]
	if not url.startswith("redis://127.0.0.1:") or not prefix.startswith("db3_queue_test_"):
		raise ValueError("Only isolated fixtures are supported")
	async with RedisQueue(url, prefix=prefix, queue="notes") as queue:
		if len(sys.argv) == 3:
			print(await queue.dispatch("notes.preview", json.loads(sys.argv[2]), max_tries=2))
		else:
			attempt = await Worker(queue, {"notes.preview": preview}).work_once()
			if not attempt or attempt.status != "succeeded":
				raise RuntimeError("Expected one successful attempt")
			print(attempt.id)


if __name__ == "__main__":
	asyncio.run(main())
