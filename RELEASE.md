# Python developer preview 0.1.0a1

This is the first Python alpha of db3 Framework. It targets Redis job interoperability with the TypeScript, Go and Rust 0.2.0 packages and local CPU embeddings. The seven-area application parity suite remains open.

## Included

- A dependency-free core and separate Redis, embeddings and server extras.
- An asynchronous Redis worker for standalone JSON jobs with retries, renewable leases, retained results and bounded slots.
- An optional local MiniLM model, loopback HTTP API, SQLite search demo and enquiry classifier.
- `db3-ai init` for extracting the examples, cross-language senders and guide from the wheel. Existing directories are never overwritten.

Use the [install guide](docs/PACKAGE.md). Python 3.11+ is required. The recommended preview platform is Python 3.12 on Apple silicon. Run the included benchmark on the intended machine. The model is a separate download and has its own licence. Keep the HTTP server private. The reference implementation does not serve chat or general LLM inference.

## Rebuild and verify

Use a fresh checkout with Python 3.12, uv, Node 24 and a local redis-server binary. The release checks below do not publish.

```bash
uv build --no-sources --out-dir dist
uvx twine check --strict dist/*.whl dist/*.tar.gz
python3.12 contracts/check_release.py dist
```

Build the wheel from the source distribution. Use the [contract instructions](contracts/README.md) to run the worker, inference and four-language checks twice, once from source and once in an empty environment with the wheel's `redis,embeddings,server` extras. Test `db3-ai init` and the benchmark outside the source checkout. Check the [shared registry](contracts/README.md#released-contract-baseline) against the pinned framework revision. Run the same CLI checks in a clean install from the source archive.

After verification, record the commit and SHA-256 of both distribution files. Keep the verified files together. Public publication, creation of release tags, PyPI credentials and website deployment are separate actions.
