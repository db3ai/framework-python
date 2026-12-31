"""Checks for the offline example independent of Redis or any hosted AI service."""

import unittest

from db3 import Job, RejectJob
from examples.ai_worker import Classifier, TRAINING


class ClassifierTests(unittest.IsolatedAsyncioTestCase):
	"""Exercise the same handler used by the CLI."""

	async def test_classification(self):
		"""One fitted model handles several messages and abstains on unknown vocabulary."""
		model = Classifier(TRAINING)
		for text, label in (("Send a quote", "sales"), ("Password reset", "support"), ("🙂", "review")):
			job = Job("1", "example", "ai.classify", {"text": text}, 1)
			self.assertEqual(await model.classify(job), {"label": label})

	async def test_rejection(self):
		"""Reject unusable messages before calling a model."""
		model = Classifier(TRAINING)
		for text in (None, {}, " ", "x"*8193):
			with self.assertRaises(RejectJob):
				await model.classify(Job("1", "example", "ai.classify", {"text": text}, 1))
