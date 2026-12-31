"""Ensure the starter works without network access or optional dependencies."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from db3.ai.starter import initialise


class StarterTests(unittest.TestCase):
	"""Exercise the same exported guide and client files in a checkout and in a wheel."""

	def test_starter(self):
		"""Include the complete example, language senders and instructions without weights."""
		with tempfile.TemporaryDirectory() as temp, patch("urllib.request.urlopen", side_effect=AssertionError):
			path = Path(temp) / "demo"
			initialise(path)
			files = {p.relative_to(path).as_posix() for p in path.rglob("*") if p.is_file()}
			self.assertEqual(len(files), 13)
			for name in ("examples/ai_worker.py", "examples/dispatch.mts", "examples/dispatch.go",
					"examples/dispatch.rs", "examples/ai_server/pages.json", "examples/ai_server/search.py",
					"examples/ai_server/README.md", "docs/EDITION.md", "README.md"):
				self.assertIn(name, files)

	def test_no_overwrite(self):
		"""A repeated init must preserve edits to the generated project."""
		with tempfile.TemporaryDirectory() as temp:
			path = Path(temp) / "demo"
			initialise(path)
			guide = path / "README.md"
			guide.write_text("custom")
			with self.assertRaisesRegex(ValueError, "new directory"):
				initialise(path)
			self.assertEqual(guide.read_text(), "custom")
