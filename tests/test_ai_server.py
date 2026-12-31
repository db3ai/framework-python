"""Optional end-to-end checks against a real loopback HTTP server and Redis fixture."""

import asyncio
import http.client
import json
import os
import re
import secrets
import sqlite3
import sys
import unittest
from contextlib import closing
from pathlib import Path

from db3 import RedisQueue
from db3.ai import ModelStore
from examples.ai_server.search import Client, rebuild, search

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "ai_server"


@unittest.skipUnless(os.getenv("DB3_TEST_EMBEDDINGS") == "1", "requires AI Server extras and local weights")
class ServerTests(unittest.IsolatedAsyncioTestCase):
	"""Run a real CPU server on an OS-assigned port with a temporary bearer credential."""

	async def asyncSetUp(self):
		"""Discover readiness via a bounded startup event and register cleanup first."""
		self.env = dict(os.environ, DB3_AI_KEY=secrets.token_hex(32), DB3_AI_MODEL=ModelStore().name)
		self.server = await asyncio.create_subprocess_exec(sys.executable, "-m", "db3.ai.cli", "serve",
			"--port", "0", stderr=asyncio.subprocess.PIPE, env=self.env)
		self.addAsyncCleanup(self.stop_server)
		async with asyncio.timeout(40):
			while line := await self.server.stderr.readline():
				if match := re.search(rb"running on http://127\.0\.0\.1:(\d+)", line):
					self.port = int(match[1])
					self.env["DB3_AI_PORT"] = str(self.port)
					break
			else:
				self.fail("AI Server did not start")
		self.client = Client(self.port, self.env["DB3_AI_KEY"])

	async def stop_server(self):
		"""Terminate only the child started by this test and wait for it to exit."""
		if self.server.returncode is None:
			self.server.terminate()
		try:
			await asyncio.wait_for(self.server.wait(), 6)
		except TimeoutError:
			self.server.kill()
			await self.server.wait()
			raise

	async def run_child(self, *args, cwd=None):
		"""Run a CLI with a deadline and ensure no subprocess survives a failed check."""
		child = await asyncio.create_subprocess_exec(*args, cwd=cwd, env=self.env, stdout=asyncio.subprocess.PIPE)
		try:
			result, _ = await asyncio.wait_for(child.communicate(), 40)
			self.assertEqual(child.returncode, 0)
			return result.decode().strip()
		finally:
			if child.returncode is None:
				child.kill()
				await child.wait()

	async def test_http_and_index(self):
		"""Reject invalid requests, test real search results and update the index atomically."""
		self.assertEqual(self.client.model, self.env["DB3_AI_MODEL"])
		for token, body, expected in [("bad", b"{}", 401), (self.client.key, b"{}", 400),
				(self.client.key, b"x"*65537, 413), (self.client.key, b"{", 400)]:
			with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)) as conn:
				conn.request("POST", "/v1/embeddings", body, {"Authorization": "Bearer "+token,
					"Content-Type": "application/json"})
				self.assertEqual(conn.getresponse().status, expected)
		for text, expected in [("I need a receipt for my payment", "billing"), ("How tall is a tree?", "review")]:
			label = await self.run_child(sys.executable, EXAMPLE / "classify.py", text, "--port", str(self.port))
			self.assertEqual(label, expected)
		pages = json.loads((EXAMPLE / "pages.json").read_text())
		with closing(sqlite3.connect(":memory:")) as db:
			self.assertEqual(rebuild(db, self.client, pages), len(pages))
			self.assertEqual(rebuild(db, self.client, pages), 0)
			self.assertEqual(search(db, self.client, "What would it cost to turn my attic into a bedroom?")[0][1],
				"/loft-conversions")
			with self.assertRaises(RuntimeError):
				rebuild(db, self.client, [dict(pages[0], title="New"), dict(pages[1], text="word "*500)])
			self.assertEqual(rebuild(db, self.client, pages), 0)
			self.assertEqual(rebuild(db, self.client, [dict(pages[0], title="Revised")]), 1)
			self.assertEqual(len(search(db, self.client, "loft")), 1)
			db.execute("UPDATE pages SET model='other'")
			with self.assertRaises(ValueError):
				search(db, self.client, "loft")

	async def test_worker(self):
		"""Submit the same input over Redis and HTTP and compare the returned vectors."""
		url = self.env["QUEUE_REDIS_URL"]
		self.assertRegex(url, r"^redis://127\.0\.0\.1:\d+/0$")
		prefix = self.env["QUEUE_REDIS_PREFIX"]
		self.assertTrue(prefix.startswith("db3_queue_test_"))
		data = {"model": self.client.model, "input": "Home improvements"}
		async with RedisQueue(url, prefix=prefix, queue="embeddings") as queue:
			job_id = await queue.dispatch("ai.embed", data)
			await self.run_child(sys.executable, "-m", "db3.ai.cli", "worker", "--once")
			receipt = await queue.inspect(job_id)
			self.assertEqual(receipt["result"]["data"][0]["embedding"], self.client.embed(data["input"]))

	@unittest.skipUnless(os.getenv("DB3_PEER_PROJECT"), "requires the published TypeScript app")
	async def test_typescript(self):
		"""Verify published TypeScript 0.2.0 clients against both Python transports."""
		cwd = self.env["DB3_PEER_PROJECT"]
		self.assertRegex(self.env["QUEUE_REDIS_URL"], r"^redis://127\.0\.0\.1:\d+/0$")
		self.assertTrue(self.env["QUEUE_REDIS_PREFIX"].startswith("db3_queue_test_"))
		output = await self.run_child("node", EXAMPLE / "client.mjs", cwd=cwd)
		self.assertIn("384 dimensions", output)
		job_id = await self.run_child("node", EXAMPLE / "queue.mjs", cwd=cwd)
		self.assertTrue(job_id.isdigit())
		await self.run_child(sys.executable, "-m", "db3.ai.cli", "worker", "--once")
		self.assertEqual(await self.run_child("node", EXAMPLE / "queue.mjs", job_id, cwd=cwd), output)
