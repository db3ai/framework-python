# AI Server · self-hosted semantic search

Run a quantised sentence encoder on your CPU. This reference app uses a fictional home improvement website to show how a service such as GrowthScout could match search queries to relevant pages. All eight pages are synthetic. You can use the HTTP service without Redis or the Redis worker without an HTTP server.

## First search

If you already installed the wheel with the embeddings and server extras and ran `db3-ai init my-ai`, work inside `my-ai` and start at `db3-ai prepare`. For a source install, start from the Python framework checkout on macOS or Linux. The example targets ARM64 or x86-64 with AVX2 and Python 3.11+ with compatible wheels. The tested server ran on Apple silicon with Python 3.12. Run these commands in one shell.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install '.[embeddings,server]'
db3-ai prepare
db3-ai verify
export DB3_AI_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
db3-ai serve --threads 2 --idle-seconds 300 &
server_pid=$!
```

Once Uvicorn reports that it is running, use the same shell so the key stays local.

```bash
python examples/ai_server/search.py "What would it cost to turn my attic into a bedroom?"
python examples/ai_server/search.py "The radiators are cold and my shower has no hot water"
python examples/ai_server/classify.py "I need a receipt for my payment"
kill "$server_pid"
wait "$server_pid" || true
unset DB3_AI_KEY
```

Expect `/loft-conversions` first, then `/heating`. The first run of a new index embeds eight pages. The next run updates zero pages and embeds only the query. Classification should return `billing`. The classifier compares an enquiry to three labelled examples in one request. It sends weak or ambiguous matches to `review`. Its thresholds are illustrative and need validation against your own labelled data.

The wheel includes the CLI, inference library, guides and reference scripts. The test suite is in the source distribution. For a local wheel installation, replace `.[embeddings,server]` with the wheel path followed by `[embeddings,server]`.

## What runs locally

| Component | Installation | Purpose |
| --- | --- | --- |
| Core | `.` | No mandatory runtime packages. Prepare and verify a pinned model with the Python standard library. |
| CPU inference | `.[embeddings]` | ONNX Runtime, NumPy and Hugging Face Tokenizers. No PyTorch, GPU toolkit or hosted API key. |
| HTTP service | `.[embeddings,server]` | Adds Uvicorn with its minimal HTTP dependencies. |
| Background worker | `.[embeddings,redis]` | Adds the Redis client. Supply an isolated Redis service. |

These are direct dependencies. Package installers also resolve transitive requirements, including the Hub client through Tokenizers. Review a lockfile for the deployment platform. Keep the web application's installation separate from the inference environment.

The model store in `db3.ai.models` allowlists a tokenizer and one CPU-specific export of [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41). The model is licensed separately from the framework. Review the [model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) before use. Weights are downloaded separately and are absent from the wheel.

- `db3-ai prepare` fetches roughly 23.5 MB on first use. It checks the declared size and SHA-256 digest before installing each file atomically. No model repository Python code is loaded.
- `db3-ai verify` checks the cache offline and prints the exact model name. Set `DB3_MODEL_DIR` consistently to override `~/.cache/db3/models`. Use a private directory. On an offline machine, copy the prepared cache for that CPU profile, then run verify.
- Serving and worker startup reject altered or missing files. A service loads one model per process. The HTTP default keeps it warm. A positive `--idle-seconds` releases the session and tokenizer after inactivity. The next request reloads from disk. Native allocators may retain memory. Stopping a process releases its remaining memory.
- The model ID includes the CPU export, revision and embedding recipe version. One passage is encoded at a time, mean pooled and L2 normalised. A dot product therefore gives cosine similarity.

## HTTP contract

Bind address is fixed to `127.0.0.1`. The default port is 8011. Use `--port` consistently on the server and Python clients. Send `Authorization: Bearer <DB3_AI_KEY>` on every request. Generate a random key of at least 24 characters. Do not expose this development server directly to the internet. The key permits inference and provides no end-user authorisation.

| Request | Behaviour |
| --- | --- |
| `GET /v1/models` | Return the active model ID. |
| `POST /v1/embeddings` | Return a list of 384-dimensional vectors in input order with token usage. |

Use JSON and substitute the ID printed by `db3-ai verify` for this ARM64 example.

```json
{
	"model": "minilm-l6-v2-arm64-1110a243fdf4-v1",
	"input": ["Loft conversion prices", "Adding an attic bedroom"],
	"encoding_format": "float"
}
```

Only text inputs are supported. Supply a single string or up to eight strings. Each must be nonblank, at most 8,192 characters and at most 254 content tokens plus two special tokens. The server rejects long inputs instead of silently truncating. Split full pages into short passages before indexing. Use `float` arrays or `base64` little-endian float32. The only supported dimension is 384.

Request bodies are capped at 64 KiB. Invalid credentials return 401. Unsupported settings return 400. Concurrent inference can return 429. Bound client concurrency and retry only transient failures with backoff. There is no chat, image, Responses API or proprietary fallback in this service.

For an existing db3 TypeScript 0.2.0 app, use a dedicated client so other provider traffic keeps its current configuration.

```typescript
import { Ai } from '@db3.ai/app/ai';

const local = new Ai({
	baseUrl: 'http://127.0.0.1:8011/v1',
	apiKey: process.env.DB3_AI_KEY,
	rateLimiter: false,
});
const result = await local.generateEmbedding(
	'Loft conversion prices',
	process.env.DB3_AI_MODEL!,
	{ saveAiResponse: false },
);
```

Set `DB3_AI_MODEL` to the exact local ID. The runnable [client](client.mjs) discovers it automatically. Run `node /absolute/path/to/examples/ai_server/client.mjs` from a project with `@db3.ai/app@0.2.0` installed and the key exported. The standalone example disables database-backed request tracking and rate limiting. Keep appropriate authorisation, limits and usage accounting in your app.

## Background jobs

Use a fresh prefix with a test Redis server. Run from the Python checkout or skip the first install command if you already installed the wheel with the embeddings and Redis extras.

```bash
python -m pip install '.[embeddings,redis]'
db3-ai prepare
export DB3_AI_MODEL="$(db3-ai verify)"
export QUEUE_REDIS_URL=redis://127.0.0.1:6379/0
export QUEUE_REDIS_PREFIX=db3_embeddings_demo
db3-ai worker
```

Submit from another process with the same environment. The job payload and returned result follow the HTTP schema.

```typescript
const id = await app.queue.dispatch('ai.embed', {
	model: process.env.DB3_AI_MODEL,
	input: 'Loft conversion prices',
}, { queue: 'embeddings', maxTries: 2 });
```

The standalone [queue client](queue.mjs) prints a job ID with no arguments and checks its receipt when given that ID. Run it from a project containing `@db3.ai/app@0.2.0`, Knex and mysql2. To process a single queued job use `db3-ai worker --once`. Results expire after five minutes. Jobs and receipts contain the original text. Use private Redis, a dedicated queue and synthetic inputs when testing. Verify user and site permissions in the application before sending private text or returning results.

## Evaluate a website safely

[search.py](search.py) is a single-site, local example. Pass `--pages file.json --index separate.sqlite3` with a **complete snapshot** following [pages.json](pages.json). Give each passage a distinct path, e.g. `/article#part-2`. The snapshot replaces the contents of that index. Missing paths are removed. Keep a separate file per site and model experiment. SQLite stores path, model, content hash and vector. Protect the file like source data.

GrowthScout's current 1,536-dimensional OpenAI vectors cannot be mixed with these 384-dimensional vectors. Build a separate index from source passages. Use the same revision, profile and processing for every stored vector and every query. Compare top matches on a held-out set of real search tasks before considering a change. Preserve the original index for rollback. The reference app performs a linear scan suitable for small collections and does not access GrowthScout.

## Measure your own hardware

```bash
python examples/ai_server/benchmark.py --threads 1
python examples/ai_server/benchmark.py --threads 2
```

The script starts and stops its own loopback server. It measures cached startup through authenticated model discovery, five synthetic searches and 100 sequential requests each for short queries and longer passages. It reports median and p95 HTTP times and the child server's peak resident memory, excluding the client. This is a hardware check, not a production load or relevance study.
EOF
tail -6 ../installed.log; cat ../perf-installed-2.json
### Example results

An Apple M1 Pro with 16 GB RAM and Python 3.12.4 ran the installed local preview using the quantised ARM64 export. These are single runs on 31 December 2026. Both ranked the expected page first for all five synthetic queries.

| CPU threads | Startup | Peak server RSS | Short query median / p95 | 179-token passage median / p95 |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 414 ms | 133.8 MiB | 3.08 / 3.26 ms | 23.95 / 24.36 ms |
| 2 | 394 ms | 144.7 MiB | 2.92 / 3.03 ms | 15.81 / 16.79 ms |

Measure again on the intended server before reserving capacity. The numbers exclude Redis, the calling application and the search index. An HTTP server and a separate Redis worker each own their own model. Choose one transport initially on a memory-constrained host.
