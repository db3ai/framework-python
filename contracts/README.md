# Compatibility checks

Use Python 3.11+ with the Redis extra installed, Redis 7 available as `redis-server` (or set `REDIS_SERVER` to the executable) and a POSIX shell. Run commands from the Python repository root. The fixture starts a private loopback server with persistence off, sets a random test prefix and shuts it down when the child exits. It never connects to the application's Redis instance.

## Worker tests

```bash
export PYTHON="$(command -v python)"
PYTHONPATH="$PWD/src" "$PYTHON" contracts/fixture.py "$PYTHON" -m unittest discover -s tests -v
```

For an installed check, build the wheel, install it into an empty environment and leave `PYTHONPATH` unset. Confirm that the import points to site-packages.

```bash
python -m pip wheel --no-deps --wheel-dir dist .
python -m venv .venv
export PYTHON="$PWD/.venv/bin/python"
unset PYTHONPATH
"$PYTHON" -m pip install 'dist/db3_framework-0.1.0a1-py3-none-any.whl[redis]'
"$PYTHON" -c 'import db3; print(db3.__file__)'
"$PYTHON" contracts/fixture.py "$PYTHON" -m unittest discover -s tests -v
```

## Released contract baseline

Use Node 24 and set `DB3_TS` to an absolute path to a trusted TypeScript checkout at `framework-v0.2.0` (commit `f5cc7ea`). The sync script imports the checkout's queue module and checks the seven Lua transitions, the eight section labels in order and the IDs and SHA-256 digests of the seven scenario files.

```bash
node contracts/sync.mjs "$DB3_TS"
```

To advance the baseline, review the upstream changes, update the guide and adapters, then run the command with `--write`. Review the generated JSON diff, rerun without the flag and run both source and wheel tests. Never edit the copied Lua by hand. The inventory detects changes and makes no claim about which scenarios Python passes.

## Four-language queue matrix

The following setup builds test binaries in a new temporary directory using the public 0.2.0 packages. These test tools are separate from Python runtime dependencies. Use Go and Rust toolchains compatible with the respective releases.

```bash
export DB3_PEER_PROJECT="$(mktemp -d)"
export DB3_GO_PEER="$DB3_PEER_PROJECT/go-peer"
export DB3_GO_SENDER="$DB3_PEER_PROJECT/go-sender"
export DB3_RUST_PEER="$DB3_PEER_PROJECT/target/debug/rust-peer"
export DB3_RUST_SENDER="$DB3_PEER_PROJECT/target/debug/rust-sender"
cp "$DB3_TS/contracts/redis-workers/main.go" "$DB3_PEER_PROJECT/peer.go"
cp "$DB3_TS/contracts/redis-workers/main.rs" "$DB3_PEER_PROJECT/peer.rs"
cp examples/dispatch.go examples/dispatch.rs "$DB3_PEER_PROJECT/"
(
	set -e
	cd "$DB3_PEER_PROJECT"
	npm init -y
	npm install --ignore-scripts @db3.ai/app@0.2.0 knex mysql2
	go mod init example.org/worker-check
	go get github.com/db3ai/framework-go/queue/redis@v0.2.0
	go build -o "$DB3_GO_PEER" peer.go
	go build -o "$DB3_GO_SENDER" dispatch.go
	cat > Cargo.toml <<'TOML'
[package]
name = "queue-check"
version = "0.0.0"
edition = "2024"
publish = false
[[bin]]
name = "rust-peer"
path = "peer.rs"
[[bin]]
name = "rust-sender"
path = "dispatch.rs"
[dependencies]
db3-app = { git = "https://github.com/db3ai/framework-rust.git", tag = "v0.2.0", default-features = false, features = ["redis-queue"] }
serde_json = "1"
tokio = { version = "1", features = ["rt", "macros"] }
TOML
	cargo build --target-dir "$DB3_PEER_PROJECT/target" --bins
)
PYTHONPATH="$PWD/src" sh contracts/verify.sh
unset PYTHONPATH
sh contracts/verify.sh
```

The harness submits a JSON object from each edition to every consumer, verifies the retained receipt through TypeScript, races four consumers and checks unique claims. It also submits four classification jobs to the Python example and verifies their labels. The test requires no MySQL service or AI provider.

The full Notes application scenarios, chained jobs and rolling upgrades need separate evidence before they can count toward application parity.

## Self-hosted AI checks

From a checkout with the wheel installed using the `embeddings,server,redis` extras, run the following. Preparation is the only model download. The test fixture owns its Redis and HTTP processes. The standalone test needs no hosted credentials.

```bash
export PYTHON="$(command -v python)"
db3-ai prepare
export DB3_TEST_EMBEDDINGS=1
"$PYTHON" contracts/fixture.py "$PYTHON" -m unittest discover -s tests -v
python examples/ai_server/benchmark.py --threads 2
```

Set `DB3_PEER_PROJECT` as above for the TypeScript client test. With all peer variables set, run `sh contracts/verify.sh` again with this flag to include AI checks alongside the four-language matrix. Without the flag, model-dependent cases are skipped. The cache integrity and idle timer checks always run. Review the CPU profile and wheel fingerprint with any recorded results.
