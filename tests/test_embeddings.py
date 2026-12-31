"""Offline cache and request validation plus opt-in checks with the pinned CPU weights."""

import base64
import hashlib
import io
import math
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from db3.ai import Embeddings, ModelStore, InvalidInput
from db3.ai.models import Artifact


class CacheTests(unittest.TestCase):
	"""Verify the download boundary without any internet access."""

	def test_cache_and_corruption(self):
		"""Only replace a damaged file after a complete download passes the digest check."""
		file = Artifact("test", 4, hashlib.sha256(b"test").hexdigest())
		with tempfile.TemporaryDirectory() as folder:
			path = Path(folder, "file")
			path.write_bytes(b"old!")
			for payload in (b"t", b"longer", b"fake"):
				with patch("urllib.request.urlopen", return_value=io.BytesIO(payload)), self.assertRaises(ValueError):
					file.prepare(path)
				self.assertEqual(path.read_bytes(), b"old!")
				self.assertEqual(list(path.parent.iterdir()), [path])
			with patch("urllib.request.urlopen", return_value=io.BytesIO(b"test")):
				file.prepare(path)
			with patch("urllib.request.urlopen", side_effect=AssertionError):
				file.prepare(path)
			self.assertTrue(file.verified(path))

	def test_missing_files_offline(self):
		"""Refuse missing data without implicit network use or inference dependencies."""
		with tempfile.TemporaryDirectory() as folder, patch("urllib.request.urlopen", side_effect=AssertionError):
			with self.assertRaisesRegex(RuntimeError, "prepare"):
				Embeddings(ModelStore(Path(folder))).load()

	def test_request(self):
		"""Reject incompatible requests before opening files."""
		model = Embeddings()
		for bad in ({"model": "wrong"}, {"input": []}, {"input": ["hi"]*9}, {"unknown": True},
				{"dimensions": 1536}, {"encoding_format": "int"}, {"input": None}):
			with self.assertRaises(InvalidInput):
				model.create({"model": model.name, "input": "text", **bad})


@unittest.skipUnless(os.getenv("DB3_TEST_EMBEDDINGS") == "1", "requires prepared local weights")
class ModelTests(unittest.TestCase):
	"""Use real inference with no external AI provider."""

	def test_batch_and_reload(self):
		"""Check dimensions, batch order, unit norm, usage, encoding and model lifecycle."""
		model = Embeddings()
		text = "loft conversion"
		with patch("urllib.request.urlopen", side_effect=AssertionError):
			model.store.prepare()
			response = model.create({"model": model.name, "input": [text, "heating"]})
			self.assertEqual(response["usage"]["total_tokens"], 7)
			self.assertEqual([d["index"] for d in response["data"]], [0, 1])
			vector = response["data"][0]["embedding"]
			self.assertEqual(len(vector), 384)
			self.assertAlmostEqual(math.hypot(*vector), 1, places=5)
			model.unload()
			encoded = model.create({"model": model.name, "input": text, "encoding_format": "base64"})
			self.assertEqual(base64.b64decode(encoded["data"][0]["embedding"]), struct.pack("<384f", *vector))
			model.unload()

	def test_no_silent_truncation(self):
		"""Handle 254 content tokens while rejecting longer text and malformed inputs."""
		model = Embeddings()
		usage = model.create({"model": model.name, "input": "loft "*254})["usage"]
		self.assertEqual(usage["prompt_tokens"], 256)
		for invalid in ("loft "*255, " ", "\ud800", "a"*8193, [1], ["a", None]):
			with self.assertRaises(InvalidInput):
				model.create({"model": model.name, "input": invalid})


class IdleTests(unittest.IsolatedAsyncioTestCase):
	"""Validate idle cleanup without relying on OS-specific RSS behaviour."""

	async def test_deadline(self):
		"""Only the last armed deadline should fire and shutdown must cancel pending work."""
		import asyncio
		from unittest.mock import Mock
		from db3.ai.api import EmbeddingAPI

		model = Mock()
		with self.assertRaises(ValueError):
			EmbeddingAPI(model, "")
		api = EmbeddingAPI(model, "x"*32, idle_seconds=1)
		fired = asyncio.Event()
		model.unload.side_effect = fired.set
		api._arm()
		first = api._timer
		api._arm()
		self.assertTrue(first.cancelled())
		await asyncio.wait_for(fired.wait(), 3)
		model.unload.assert_called_once()
		api._arm()
		last = api._timer
		api._disarm()
		self.assertTrue(last.cancelled())
