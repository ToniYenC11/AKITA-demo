# AKITA — RAG Pipeline Plan

Written in Simplified Technical English (ASD-STE100 style).
Library facts verified against Context7 docs for vLLM, Qdrant, and FastEmbed.

## Context

`budget-gpu-rag-deployment-guide.md` describes how to build a local RAG system on an RTX 3060 (12 GB) and a Ryzen 5 5600.
The repository `AKITA` is empty. It holds three placeholder files and has no commits.

The guide is a **hardware and infrastructure** document. It is not a **retrieval strategy** document.
It also contains errors that stop the build, and it omits the parts that decide answer quality.

This plan corrects the guide, defines the retrieval strategy, and lists every package with a reason.

**No code is written yet. Nothing in the repository has changed.**

### Decisions made by the user

| Slot | Guide said | Decision | vRAM |
| :--- | :--- | :--- | :--- |
| Language model | `TheBloke/Llama-3-8B-Instruct-AWQ` (does not exist) | `hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4` | 5.4 GB |
| Embedding model | `all-MiniLM-L6-v2` | `BAAI/bge-small-en-v1.5` | 0.13 GB |
| Reranker | *(none)* | `BAAI/bge-reranker-base` | 1.04 GB |

### Assumptions still open

I chose these defaults. Tell me to change any one.

| # | Assumption | Effect if wrong |
| :-- | :-- | :-- |
| A1 | This WSL box is for development only. It has no GPU. The RTX 3060 is a separate deploy target. | Low. The design runs on CPU and on GPU without code changes. |
| A2 | The corpus is mixed technical documents. It holds PDF, DOCX, and HTML files. | Medium. It changes the parser and the chunk size. |
| A3 | Load is 1-3 users now. It can grow to a class of 10-30 later. | Medium. It decides Ollama against vLLM. The plan keeps both open. |
| A4 | The code is plain Python with thin libraries. It is not LangChain or LlamaIndex. | **High. It changes the whole file layout.** |

### Verified environment facts

- `nvidia-smi` is absent on this machine.
- `/usr/lib/wsl/lib` holds no `libcuda.so`.
- WSL2 reports 12 threads and 7 GB of RAM.
- Python is 3.12.3. `uv` is 0.11.7.

So no GPU work can run here. Development must run on CPU first.

---

## Part 1 — Corrections to the guide

### Blocking errors

**E1. The model repository does not exist.**
TheBloke published his last model on 31 January 2024. Meta released Llama 3 in April 2024.
`TheBloke/Llama-3-8B-Instruct-AWQ` cannot exist. The download fails.
Resolved: use `hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4`.

**E2. vLLM does not support EXL2.**
The guide says to use "AWQ or EXL2".
The vLLM docs list AWQ, GPTQ, FP8, and Marlin for Ampere. They do not list EXL2.
EXL2 needs ExLlamaV2 or TabbyAPI. Do not mix the two.

**E3. `--gpu-memory-utilization` is a fraction of TOTAL card memory.**
It is not a fraction of free memory.
The guide also loads the embedder on the same card.
If the embedder loads first, vLLM still claims its full share of 12 GB. The card then runs out of memory.
See "Startup order" below. This is now a hard requirement, not a suggestion.

**E4. Llama 3.1 defaults to a 128k context window.**
You must pass `--max-model-len 8192`. If you do not, vLLM tries to size the KV cache for 131,072 tokens and fails to start.

**E5. The model is licence-gated.**
Llama 3.1 uses the Llama Community Licence, not Apache-2.0.
You must accept the licence on Hugging Face and run `huggingface-cli login` before the first download.

### Weak reasoning

**W1. The PCIe 4.0 argument is not relevant.**
RAG moves a few kilobytes of embeddings between CPU and GPU per query.
32 GB/s of bus bandwidth changes nothing.
The real limit is the GPU memory bandwidth of the RTX 3060, which is 360 GB/s.

**W2. The token rate is optimistic.**
An 8B model at 4-bit reads about 5.4 GB of weights per token.
360 GB/s divided by 5.4 GB gives a ceiling near 65 tokens per second.
Expect 25-40 tokens per second in practice.

**W3. The semantic cache design is unsafe.**
A small embedding model scores "Can I do X?" and "Can I **not** do X?" as very similar.
A loose threshold will serve the wrong answer with confidence.
**Do not build it in v1.** Use vLLM `--enable-prefix-caching` instead. It is free, safe, and it caches the shared system prompt.

### Corrected vRAM budget

Model: Llama 3.1 8B AWQ INT4. Context: 8192 tokens.

| Component | Technology | vRAM |
| :--- | :--- | :--- |
| LLM weights | Llama 3.1 8B AWQ INT4 | 5.4 GB |
| KV cache | vLLM PagedAttention, 24,576 tokens total | 3.0 GB |
| Activations and CUDA graphs | vLLM | 0.8 GB |
| **vLLM subtotal** | `--gpu-memory-utilization 0.76` | **9.2 GB** |
| Embedder | `BAAI/bge-small-en-v1.5`, ONNX | 0.13 GB |
| Reranker | `BAAI/bge-reranker-base`, ONNX fp32 | 1.04 GB |
| Driver and context overhead | headless Linux | 0.30 GB |
| **Total** | | **10.67 GB / 12.0 GB** |
| **Free headroom** | | **1.33 GB** |

KV cache maths: Llama 3.1 8B uses grouped-query attention with 8 KV heads, 128 head dimensions, and 32 layers.
One token costs 2 x 32 x 8 x 128 x 2 bytes = 0.125 MiB.
A 3.0 GiB budget holds 24,576 tokens. That is 3 concurrent sequences at the full 8192 length.

This budget is **tighter than the guide's** because it includes a reranker. Headroom is 1.33 GB.
If that is too tight, use the int8 ONNX build of `bge-reranker-base`. It costs about 0.3 GB and loses little accuracy.

### Startup order (hard requirement)

Because of E3, the services must start in this order:

1. **Qdrant** — CPU and system RAM only.
2. **vLLM** — claims its 9.2 GB while the card is otherwise empty.
3. **AKITA API** — loads the embedder and the reranker into the 2.8 GB that is left.

Express this in systemd with `After=` and `Requires=` on the API unit.
The guide asks for systemd units but does not state this dependency. It is the part most likely to cause an intermittent boot-time OOM.

---

## Part 2 — The RAG strategy

### Choice: hybrid retrieval with a reranker

Do **not** build plain dense-vector RAG. Dense-only retrieval fails on exact terms, part numbers, error codes, and proper names.

```
Documents
  1. Parse    → Docling → Markdown, tables kept intact
  2. Chunk    → ~512 tokens, 64 overlap, heading path in metadata
  3. Embed    → dense (bge-small-en-v1.5) + sparse (BM25) → two vectors per chunk
  4. Store    → Qdrant, named vectors, one collection

Query
  5. Retrieve → Qdrant server-side RRF fusion → top 50 candidates
  6. Rerank   → bge-reranker-base → top 5 chunks
  7. Generate → Llama 3.1 8B, OpenAI-compatible, streamed, with citations
```

### Why each stage

**Stage 1 — Parse.**
Docling keeps table structure and heading hierarchy. A plain text extractor destroys both.
Tables are where most technical answers live.

**Stage 3 and 5 — Hybrid, not dense.**
Dense vectors find meaning. BM25 finds exact strings.
Qdrant stores both as named vectors on one point.
Qdrant then fuses the two result lists with Reciprocal Rank Fusion on the server. The application does no fusion maths.

**Stage 6 — Rerank.**
The retriever is fast and imprecise. It returns 50 candidates.
The cross-encoder is slow and precise. It reads the query and each chunk together, then scores them.
`bge-reranker-base` scores 50 chunks in about 150 ms on the RTX 3060.

**Stage 7 — OpenAI-compatible endpoint.**
Ollama and vLLM expose the same API.
The application code never changes when the engine changes. This resolves assumption A3 at deploy time, not at design time.

### Engine choice

| Users | Engine | Reason |
| :--- | :--- | :--- |
| 1-3 | **Ollama** | Simple to operate. It hot-swaps models. vLLM batching gives no benefit at this load. |
| 10-30 | **vLLM** | Continuous batching is the reason vLLM exists. This is the case the guide targets. |

Start with Ollama on the development box. Move to vLLM when a class needs it.

### Chunking parameters

- Target size: 512 tokens.
- Overlap: 64 tokens.
- Keep the full heading path in the chunk metadata. Prepend it to the chunk text before embedding.
- Never split a table across two chunks.

### What v1 does not include

- No semantic cache. See W3.
- No agentic or multi-hop retrieval. Measure the simple pipeline first.
- No query rewriting. Add it only if evaluation shows that recall is the failure.

### Evaluation

Build a golden set of 30-50 question and answer pairs from the real corpus.
Measure retrieval first, before you look at generation quality.

- Metrics: Recall@50, nDCG@5, MRR.
- Library: `ranx`. It is small and fast.

Rule: change one thing, then measure. Do not tune the chunk size and the reranker in the same step.

---

## Part 3 — Packages

### Design rule: two separate environments

**Do not install vLLM in the application virtual environment.**
vLLM pins exact `torch` and CUDA versions. It will break every other dependency.
Run vLLM in Docker, or in its own virtual environment.

### A. Application environment (`pyproject.toml`)

This group has **no `torch`**. It runs on this 7 GB WSL box and on the RTX 3060 box without change.

| Package | Reason |
| :--- | :--- |
| `fastapi>=0.115` | HTTP API |
| `uvicorn[standard]>=0.34` | ASGI server |
| `pydantic>=2.10` | request and response models |
| `pydantic-settings>=2.7` | config from environment variables |
| `openai>=1.60` | OpenAI-compatible client for Ollama and vLLM |
| `httpx>=0.28` | async HTTP, used by `openai` |
| `tenacity>=9.0` | retry on transient engine errors |
| `qdrant-client>=1.13` | vector store client, hybrid query API |
| `fastembed>=0.5` | dense + BM25 sparse + cross-encoder rerank, all ONNX |
| `structlog>=24.4` | structured logs |

`fastembed` replaces `sentence-transformers`.
It uses ONNX Runtime, so it needs no `torch`.
It supplies all three retrieval models — `bge-small-en-v1.5`, `Qdrant/bm25`, and `bge-reranker-base` — from one package.
This is the main reason the serving environment stays small enough for a 7 GB dev box.

**Optional groups:**

| Group | Packages | Reason |
| :--- | :--- | :--- |
| `ingest` | `docling>=2.15`, `docling-core>=2.15`, `transformers>=4.48` | Parser and chunker. `docling` **does** pull `torch`, so it is isolated here. Ingestion is an offline batch job. The API server never imports it. |
| `gpu` | `fastembed-gpu>=0.5` | Same API, `CUDAExecutionProvider` backend. RTX 3060 box only. |
| `eval` | `ranx>=0.3` | nDCG, MRR, recall |
| `dev` | `pytest`, `pytest-asyncio`, `respx`, `ruff`, `mypy` | `respx` mocks the LLM endpoint in tests |

Install commands:

- Development on this box: `uv sync --extra ingest --extra eval --group dev`
- Serving on the 3060 box: `uv sync --extra gpu`

### B. Inference engine (RTX 3060 box only)

Pick one. Do not install both.

**Option 1 — Ollama (1-3 users).** A system binary, not a Python package.

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull llama3.1:8b-instruct-q4_K_M
```

**Option 2 — vLLM (10-30 users).** Use the official Docker image.

```bash
docker run --gpus all -p 8000:8000 \
  -v ~/.cache/huggingface:/root/.cache/huggingface \
  vllm/vllm-openai:latest \
  --model hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4 \
  --quantization awq_marlin \
  --max-model-len 8192 \
  --gpu-memory-utilization 0.76 \
  --enable-prefix-caching
```

Four changes from the guide's script: the repository is real, `awq_marlin` uses the faster Ampere kernel, `--max-model-len` is mandatory (E4), and the utilisation value leaves room for the embedder and the reranker.

### C. Vector database

Run Qdrant in Docker. Do not use FAISS.
FAISS has no metadata filter and no built-in persistence. Qdrant has both, plus server-side hybrid fusion.

```bash
docker run -p 6333:6333 -v ./qdrant_storage:/qdrant/storage qdrant/qdrant
```

For a first test only, `QdrantClient(path="./qdrant_local")` runs in-process with no Docker.

### D. System packages (RTX 3060 box only)

| Package | Version | Reason |
| :--- | :--- | :--- |
| NVIDIA proprietary driver | >= 550 | Needed for CUDA 12.4 and above |
| Docker Engine | latest | Runs vLLM and Qdrant |
| NVIDIA Container Toolkit | latest | Gives Docker access to the GPU |

The guide is correct that Nouveau will not work.

### E. Models to download

| Role | Model | Size | Licence |
| :--- | :--- | :--- | :--- |
| LLM | `hugging-quants/Meta-Llama-3.1-8B-Instruct-AWQ-INT4` | 5.4 GB | Llama 3.1 Community — **gated, accept it first** |
| Dense embedder | `BAAI/bge-small-en-v1.5` | 0.13 GB | MIT |
| Sparse retriever | `Qdrant/bm25` | tiny | Apache-2.0 |
| Reranker | `BAAI/bge-reranker-base` | 1.04 GB | MIT |

---

## Files to create

| Path | Purpose |
| :--- | :--- |
| `pyproject.toml` | Replace the empty dependency list with the groups above |
| `src/akita/config.py` | `pydantic-settings` config: endpoint URL, model names, Qdrant URL, top-k values |
| `src/akita/ingest/parse.py` | Docling parse to a structured document |
| `src/akita/ingest/chunk.py` | HybridChunker. Attach the heading path to metadata |
| `src/akita/ingest/index.py` | Embed dense and sparse. Upsert to Qdrant. Idempotent on a content hash |
| `src/akita/retrieve/hybrid.py` | `query_points` with two `Prefetch` objects and `FusionQuery(RRF)` |
| `src/akita/retrieve/rerank.py` | `TextCrossEncoder`. Take 50 in, return 5 out |
| `src/akita/generate/answer.py` | Prompt build with citations. Stream from the OpenAI-compatible client |
| `src/akita/api.py` | FastAPI app. `/query` streams. `/health` checks Qdrant and the LLM endpoint |
| `deploy/akita.service`, `deploy/vllm.service` | systemd units with the startup order from Part 1 |
| `eval/golden_set.jsonl` | 30-50 question and expected-chunk pairs |
| `eval/run_eval.py` | `ranx` metrics over the golden set |
| `main.py` | CLI entry point for ingest and for serve |

`app.py` holds only `import pandas as pd`. Ask before deleting it.

---

## Verification

Run each step and confirm the output before you go to the next one.

1. **Dependencies resolve.**
   `uv sync --extra ingest --extra eval --group dev`
   Confirm that `torch` is absent from the core group: `uv tree --package akita`.

2. **Parse and chunk work on CPU.**
   Ingest 5 real documents. Print 3 chunks.
   Check by eye that no table is split and that the heading path is present.

3. **Hybrid retrieval returns both kinds of hit.**
   Query an exact term, for example a part number. Confirm that the BM25 branch ranks it first.
   Query a paraphrase. Confirm that the dense branch ranks it first.
   Both must appear in the fused list.

4. **Reranking changes the order.**
   Log the top 5 before and after the cross-encoder.
   If the order never changes, the reranker is not wired in.

5. **Generation works end to end on CPU.**
   Run `ollama pull llama3.2:3b` on this box. Point the client at `http://localhost:11434/v1`.
   Confirm that the API streams tokens and that the answer cites chunk IDs.
   (Use the 3B model here. The 7 GB WSL box cannot hold the 8B model.)

6. **Retrieval quality has a number.**
   `python eval/run_eval.py`
   Record Recall@50, nDCG@5, and MRR. This is the baseline for every later change.

7. **GPU deploy (3060 box).**
   `nvidia-smi` must show the card.
   Start the services in the order Qdrant, vLLM, API.
   Watch `nvidia-smi` and confirm that total use stays below 11.0 GB.
   Reboot once and confirm that the systemd ordering holds.
   Re-run step 6. The numbers must match the CPU run, because retrieval does not depend on the LLM.

8. **Lint and types are clean.**
   `ruff check . && mypy src/`

## Sources

- [vLLM supported hardware for quantization](https://docs.vllm.ai/en/stable/features/quantization)
- [Qdrant hybrid search with RRF fusion](https://github.com/qdrant/qdrant-client)
- [FastEmbed GPU support and cross-encoder rerank](https://github.com/qdrant/fastembed)
- [TheBloke model list, last updated January 2024](https://huggingface.co/TheBloke)
- [Best local LLMs by VRAM tier, 2026](https://www.promptquorum.com/local-llms)
- [Best embedding models for RAG, 2026](https://www.premai.io/blog/best-embedding-models-for-rag-2026-ranked-by-mteb-score-cost-and-self-hosting/)
