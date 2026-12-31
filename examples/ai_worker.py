"""Classify enquiries with a tiny local model trained once per worker process."""

import argparse
import asyncio
import math
import os
import re
import signal
from collections import Counter

from db3 import Job, RedisQueue, RejectJob, Worker

TRAINING = {
	"sales": [
		"Can we book a demo and get a quote for the team?",
		"I want to buy a plan. What does pricing look like?",
		"Please send pricing and a proposal for new licences.",
	],
	"support": [
		"I cannot log in. The password reset link is broken.",
		"Help, my account crashes with an error on login.",
		"Fix an error with a broken upload on my account.",
	],
}


def tokens(text: str) -> list[str]:
	"""Extract case-insensitive words for the example's small English vocabulary."""
	return re.findall(r"[a-z]{3,}", text.lower())


class Classifier:
	"""Multinomial naive Bayes with add-one smoothing and equal class priors."""

	def __init__(self, samples: dict[str, list[str]]):
		"""Fit per-class token probabilities once and reuse them across jobs."""
		counts = {k: Counter(tokens(" ".join(v))) for k, v in samples.items()}
		vocabulary = set().union(*counts.values())
		self.weights = {
			category: {word: math.log((freq[word] + 1) / (freq.total() + len(vocabulary)))
				for word in vocabulary}
			for category, freq in counts.items()
		}

	def predict(self, text: str) -> str:
		"""Return a label or send unrecognised and tied messages to manual review."""
		words = tokens(text)
		scores = {k: sum(w.get(word, 0) for word in words) for k, w in self.weights.items()}
		best = max(scores.values())
		winners = [name for name, score in scores.items() if score == best]
		return winners[0] if len(winners) == 1 else "review"

	async def classify(self, job: Job) -> dict[str, str]:
		"""Only accept short text. Keep the original enquiry out of the returned result."""
		text = job.data.get("text")
		if not isinstance(text, str) or not text.strip() or len(text) > 8192:
			raise RejectJob()
		return {"label": await asyncio.to_thread(self.predict, text)}


async def main() -> None:
	"""Serve the dedicated AI queue, run one attempt or submit a demonstration job."""
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--slots", default=1, type=int)
	mode = parser.add_mutually_exclusive_group()
	mode.add_argument("--once", action="store_true")
	mode.add_argument("--send", metavar="TEXT")
	mode.add_argument("--result", metavar="ID")
	args = parser.parse_args()
	queue = RedisQueue(os.environ["QUEUE_REDIS_URL"], prefix=os.environ["QUEUE_REDIS_PREFIX"], queue="ai")
	async with queue:
		if args.send is not None:
			print(await queue.dispatch("ai.classify", {"text": args.send}))
			return
		if args.result is not None:
			record = await queue.inspect(args.result)
			print(record["result"] if record and record["status"] == "succeeded" else "No retained result")
			return
		model = Classifier(TRAINING)
		worker = Worker(queue, {"ai.classify": model.classify}, slots=args.slots, result_ttl=300)
		if args.once:
			print(await worker.work_once())
			return
		stop = asyncio.Event()
		loop = asyncio.get_running_loop()
		for sig in (signal.SIGINT, signal.SIGTERM):
			loop.add_signal_handler(sig, stop.set)
		await worker.serve(stop)


if __name__ == "__main__":
	asyncio.run(main())
