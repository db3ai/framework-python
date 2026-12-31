#!/bin/sh
# Run source or installed Python against the TypeScript, Go and Rust Redis test peers.
set -eu
cd "$(dirname "$0")/.."
: "${PYTHON:=python3}"
: "${DB3_PEER_PROJECT:?Directory with @db3.ai/app and knex installed}"
: "${DB3_GO_PEER:?Path to the Go redis-workers test binary}"
: "${DB3_RUST_PEER:?Path to the Rust redis-workers test binary}"
: "${DB3_GO_SENDER:?Path to the compiled examples/dispatch.go}"
: "${DB3_RUST_SENDER:?Path to the compiled examples/dispatch.rs}"
export PYTHON
"$PYTHON" contracts/fixture.py "$PYTHON" -m unittest discover -s tests -v
"$PYTHON" contracts/fixture.py node contracts/interop.mjs "$DB3_PEER_PROJECT" "$DB3_GO_PEER" "$DB3_RUST_PEER" "$DB3_GO_SENDER" "$DB3_RUST_SENDER"
