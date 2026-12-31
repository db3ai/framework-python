"""Measure a fresh AI Server process over HTTP using synthetic passages on macOS or Linux."""

import argparse
import json
import math
import os
import platform
import re
import resource
import secrets
import sqlite3
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from search import Client, rebuild, search

QUERIES = {
	"What would it cost to turn my attic into a bedroom?": "/loft-conversions",
	"Can someone fix a leak after last night's storm?": "/roofing",
	"How do I lower my electricity bill with renewable power?": "/solar",
	"The radiators are cold and my shower has no hot water": "/heating",
	"I need a place to park my car in front of the house": "/driveways",
}


def ready(stream) -> int:
	"""Read the server's startup event to discover its assigned port."""
	for line in stream:
		if match := re.search(r"running on http://127\.0\.0\.1:(\d+)", line):
			return int(match[1])
	raise RuntimeError("AI Server failed to start. Check extras and run db3-ai verify.")


def measure(client: Client, text: str, count: int) -> dict:
	"""Time sequential one-passage requests, including HTTP and JSON overhead."""
	samples = []
	for number in range(count):
		start = time.perf_counter()
		result = client.request("POST", "embeddings", {"input": f"{text} {number}", "model": client.model})
		samples.append(1000*(time.perf_counter()-start))
	return {"requests": count, "last_request_tokens": result["usage"]["total_tokens"],
		"median_ms": round(statistics.median(samples), 2),
		"p95_ms": round(sorted(samples)[math.ceil(count*0.95)-1], 2),
		"requests_per_second": round(1000/statistics.mean(samples), 1)}


def main() -> None:
	"""Measure readiness, warm throughput, peak child RSS and example top results."""
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--threads", type=int, default=2)
	args = parser.parse_args()
	key = secrets.token_hex(32)
	start = time.perf_counter()
	cmd = [sys.executable, "-m", "db3.ai.cli", "serve", "--port", "0", "--threads", str(args.threads)]
	with ThreadPoolExecutor(max_workers=1) as pool, subprocess.Popen(cmd, stderr=subprocess.PIPE,
			text=True, env=dict(os.environ, DB3_AI_KEY=key)) as server:
		try:
			port = pool.submit(ready, server.stderr).result(timeout=45)
			client = Client(port, key)
			report = {"python": platform.python_version(), "architecture": platform.machine(),
				"model": client.model, "threads": args.threads,
				"startup_ms": round((time.perf_counter()-start)*1000, 1)}
			pages = json.loads(Path(__file__).with_name("pages.json").read_text("utf-8"))
			with closing(sqlite3.connect(":memory:")) as db:
				rebuild(db, client, pages)
				results = {q: search(db, client, q)[0][1] for q in QUERIES}
				report["first_results"] = results
				report["correct"] = sum(path == QUERIES[q] for q, path in results.items())
			report["short"] = measure(client, next(iter(QUERIES)), 100)
			report["passage"] = measure(client, pages[0]["text"]*8, 100)
		finally:
			server.terminate()
			try:
				server.wait(timeout=6)
			except subprocess.TimeoutExpired:
				server.kill()
				server.wait()
				raise
	# This standalone script creates exactly one child process.
	peak = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
	report["server_peak_mib"] = round(peak / (1048576 if sys.platform == "darwin" else 1024), 1)
	print(json.dumps(report, indent=2))


if __name__ == "__main__":
	main()
