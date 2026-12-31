"""Prepare a pinned local model or run an HTTP service or Redis worker."""

import argparse
import asyncio
import os
import signal
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from .. import RedisQueue, Worker
from . import Embeddings, ModelStore
from .api import EmbeddingAPI
from .starter import initialise


async def _worker(model: Embeddings, once: bool) -> None:
	"""Serve a dedicated queue with the same model contract as HTTP."""
	url = os.environ.get("QUEUE_REDIS_URL")
	prefix = os.environ.get("QUEUE_REDIS_PREFIX")
	if not url or not prefix:
		raise ValueError("Set QUEUE_REDIS_URL and QUEUE_REDIS_PREFIX")
	async with RedisQueue(url, prefix=prefix, queue="embeddings") as queue:
		worker = Worker(queue, {"ai.embed": model.handle}, result_ttl=300)
		if once:
			attempt = await worker.work_once()
			print(attempt)
			if attempt and attempt.status != "succeeded":
				raise SystemExit(1)
			return
		stop = asyncio.Event()
		for sig in (signal.SIGINT, signal.SIGTERM):
			asyncio.get_running_loop().add_signal_handler(sig, stop.set)
		await worker.serve(stop)


def main() -> None:
	"""Select a local execution mode. Only prepare may download model artifacts."""
	parser = argparse.ArgumentParser(description=__doc__)
	try:
		release = version("db3-framework")
	except PackageNotFoundError:
		release = "source checkout"
	parser.add_argument("--version", action="version", version=f"db3-ai {release}")
	command = parser.add_subparsers(dest="mode", required=True)
	starter = command.add_parser("init", help="Copy the examples and guides into a new directory")
	starter.add_argument("directory", type=Path)
	command.add_parser("prepare", help="Download and verify a pinned CPU model")
	command.add_parser("verify", help="Verify the local cache and print its model ID")
	server = command.add_parser("serve", help="Serve /v1/embeddings on 127.0.0.1")
	server.add_argument("--port", type=int, default=8011)
	server.add_argument("--idle-seconds", type=int, default=0, help="Unload weights after inactivity (0 keeps warm)")
	worker = command.add_parser("worker", help="Run ai.embed jobs on the embeddings queue")
	worker.add_argument("--once", action="store_true")
	for subparser in (worker, server):
		subparser.add_argument("--threads", type=int, default=2)
	args = parser.parse_args()
	try:
		if args.mode == "init":
			initialise(args.directory)
			print(f"Created {args.directory}. See docs/EDITION.md and examples/ai_server/README.md inside.")
			return
		store = ModelStore()
		if args.mode in ("prepare", "verify"):
			if args.mode == "prepare":
				store.prepare()
			store.verify()
			print(store.name)
			return
		model = Embeddings(store, threads=args.threads)
		try:
			if args.mode == "serve":
				import uvicorn

				api = EmbeddingAPI(model, os.environ.get("DB3_AI_KEY", ""), idle_seconds=args.idle_seconds)
				model.load()
				uvicorn.run(api, host="127.0.0.1", port=args.port, lifespan="on", ws="none",
					http="h11", access_log=False, proxy_headers=False, limit_concurrency=32)
			else:
				model.load()
				asyncio.run(_worker(model, args.once))
		finally:
			model.unload()
	except ImportError as error:
		sys.exit(f"Install the appropriate optional extra (embeddings, server or redis): {error}")
	except (ValueError, RuntimeError, OSError) as error:
		sys.exit(str(error))


if __name__ == "__main__":
	main()
