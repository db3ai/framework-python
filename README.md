# db3 Framework for Python

**0.1.0a1** · Developer preview for Python 3.11+. Run a Python function from a TypeScript, Go, Rust or Python application through the db3 0.2.0 Redis queue.

## Start from the release

Follow the [wheel install guide](docs/PACKAGE.md) or use the source instructions below. The `db3-ai init my-ai` command exports both examples and the matching guides to a new directory. No source checkout is required for wheel users. See the [release notes and checks](RELEASE.md).

## Self-hosted AI Server

Run local semantic search on a CPU using a quantised Hugging Face model. The [AI Server walkthrough](examples/ai_server/README.md) covers a synthetic website, a persistent SQLite index, enquiry classification, the HTTP and Redis clients, and a hardware benchmark. The server is a loopback development service. It needs no external provider account, Redis or GPU for HTTP.

```bash
python -m pip install '.[embeddings,server]'
db3-ai prepare
export DB3_AI_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
db3-ai serve --idle-seconds 300
```

The model is downloaded only by the explicit preparation command. Keep the same key in both the server and client environments. Install `.[embeddings,redis]` instead to run `db3-ai worker` for background inference.

## Redis workers

The [AI example](examples/ai_worker.py) trains a tiny classifier once per worker process. A sender submits JSON to the `ai` queue. A registered Python handler returns a label, and the sender can read it using the job ID. No model download, provider key or paid API is needed.

- [Install and run your first job](docs/EDITION.md#getting-started)
- Send from [TypeScript](examples/dispatch.mts), [Go](examples/dispatch.go), [Rust](examples/dispatch.rs) or [Python](examples/ai_worker.py)
- [Run compatibility tests and review upstream changes](contracts/README.md)

The core package has no required runtime dependencies. The Redis transport uses the optional `redis` client and needs a Redis server. Install locally with `python -m pip install '.[redis]'` in a virtual environment.

The worker supports standalone Redis jobs with bounded worker slots, retries, renewable leases, retained results and graceful shutdown. The [edition guide](docs/EDITION.md) identifies remaining framework features by section. The example classifier is for demonstrating integration only.

## Licence

MIT. Redis transitions are derived from the MIT-licensed [db3 TypeScript framework](https://github.com/db3ai/framework/tree/framework-v0.2.0).
