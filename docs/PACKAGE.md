# db3 Framework for Python · 0.1.0a1

This developer preview runs standalone db3 Redis jobs and self-hosted embeddings on a CPU. Use it alongside TypeScript, Go or Rust 0.2.0. The Python edition does not yet include the full application framework.

Python 3.11+ is required. The base distribution has no required runtime dependencies. Use a fresh virtual environment. The distribution is called **db3-framework** and the import is `db3`. The separate `db3` package on PyPI is unrelated.

Already inside a directory created with `db3-ai init`? Use `examples/ai_server/README.md` for HTTP or `docs/EDITION.md` for Redis. Keep the virtual environment you installed the wheel into.

## Try the local AI Server

From the directory containing the release wheel, run the following on macOS or Linux with Python 3.12. Use a compatible ARM64 or x86-64 AVX2 computer. No GPU or hosted AI account is needed.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install './db3_framework-0.1.0a1-py3-none-any.whl[embeddings,server]'
db3-ai init my-ai
cd my-ai
db3-ai prepare
db3-ai verify
python examples/ai_server/benchmark.py --threads 2
```

The benchmark starts and stops its own local server. It uses eight synthetic pages to answer five searches and measures startup time, latency and memory. Read `examples/ai_server/README.md` to run your own queries, classify enquiries or connect a TypeScript app.

Only `db3-ai prepare` downloads model data. It verifies a pinned tokenizer and quantised MiniLM export from Hugging Face, about 23.5 MB total. The model has its own licence. The HTTP service binds to loopback and supports model discovery and text embeddings. Do not expose it directly to the internet.

## Try Redis workers

For a worker without local embeddings, install the wheel with just the Redis extra. Run the following from the release directory in an activated virtual environment.

```bash
python -m pip install './db3_framework-0.1.0a1-py3-none-any.whl[redis]'
db3-ai init my-worker
cd my-worker
```

Use `docs/EDITION.md` to dispatch, run and inspect a first job with an isolated Redis server. The generated examples include senders for all four languages. To run background embeddings, install the `embeddings,redis` extras together and follow the AI Server guide.

When working from the source distribution, replace the wheel path with `.` and retain the extras, for example `python -m pip install '.[embeddings,server]'`. The source distribution includes the tests and contract checks.

## Preview boundaries

Use dedicated queues for registered handlers and separate indexes for each embedding model. Chained jobs, chat generation, managed deployments and provider fallback are outside this release. The framework code is MIT licensed.
