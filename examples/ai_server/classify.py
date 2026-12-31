"""Route an example enquiry by comparing it with a few labelled examples."""

import argparse
import os

from search import Client

EXAMPLES = {
	"sales": "Can I book a demo and get a price quote for a new subscription?",
	"support": "I cannot sign in to my account. My password reset link is broken.",
	"billing": "Please send a copy of my invoice and the receipt for my last payment.",
}


def classify(client: Client, text: str) -> str:
	"""Abstain on weak or ambiguous matches. The cutoffs are illustrative."""
	payload = {"model": client.model, "input": [text, *EXAMPLES.values()]}
	query, *labels = [row["embedding"] for row in client.request("POST", "embeddings", payload)["data"]]
	matches = sorted(((sum(x*y for x, y in zip(query, vector, strict=True)), name)
		for name, vector in zip(EXAMPLES, labels, strict=True)), reverse=True)
	score, label = matches[0]
	return label if score >= 0.4 and score - matches[1][0] >= 0.1 else "review"


def main() -> None:
	"""Use the same HTTP service and weights as the semantic search example."""
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("text")
	parser.add_argument("--port", type=int, default=8011)
	args = parser.parse_args()
	print(classify(Client(args.port, os.environ["DB3_AI_KEY"]), args.text))


if __name__ == "__main__":
	main()
