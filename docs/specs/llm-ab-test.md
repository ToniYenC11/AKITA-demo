# Spec: llm-ab-test

```
COMPONENT:     llm-ab-test
OWNER_AGENT:   coding-aiml
ROOT:          evaluation/ab_llm.py, evaluation/ab_runs/
STAGE:         AWAITING-REVIEW
IMPLEMENTS:    R-GEN-1 (a, b, c) as a comparison between two generators
DEPENDS_ON:    index, hybrid-retriever, rerank, answer-chain (akita/query.py, akita/context.py, akita/generation.py)
DECISIONS:     D-19, D-22, D-23, D-26, C-6
```

The test answers one question: does `qwen3.5:9b` give better grounded, cited answers than `qwen3:8b` on the AKITA golden set?
Only the generator changes.
Both models get the same frozen passages, the same prompt, and the same request options.
The captain runs the generation step on an ASTI V100 32 GB and brings the run folder back.

## Behaviour

The tool is one script with three subcommands: `freeze`, `generate`, and `score`.

### Inputs

1. The golden set is `evaluation/golden.yaml`.
   An entry with `kind: unanswerable` is a question whose answer is not in the corpus.
   An entry with any other `kind`, or with no `kind`, is answerable.
2. The test needs at least 10 answerable and at least 5 unanswerable questions (A-9, A-10, A-11).
   The current file has 2 questions, so the captain must add questions first.
3. `golden_sha256` is the SHA-256 of the bytes of `evaluation/golden.yaml`.
4. D-26 must be in the code first: `NOT_FOUND_TEXT` is the fixed refusal sentence, and `SYSTEM_PROMPT` contains `NOT_FOUND_TEXT`.

### `freeze`: retrieve once

5. For each golden question, `freeze` runs the production retrieval path with `QueryConfig()` defaults:
   `embed_query`, `search_dense`, `search_sparse`, `reciprocal_rank_fusion`, `rerank`, then `assemble_context`.
   It does not apply `min_rerank_score`, so unanswerable questions still reach the model.
6. It writes one line per question to `contexts.jsonl` in a new run folder (see Output).
   Each line holds every `RetrievedContext` field and the `QueryConfig` values.
7. A question with no context gets `"contexts": []`.
   `generate` does not call a model for it.
   Both models get the same `NOT_FOUND_TEXT` answer, so the question cannot change the result.
8. Run `freeze` on the deploy server (RTX 3060), where the index is.
   The embedder and the reranker then run as in production (bf16 on an Ampere GPU).
   Do not run `freeze` on a V100: Volta (compute capability 7.0) has no bf16 tensor cores, so `akita/embedding.py` and `akita/reranking.py`, which ask for bf16 on CUDA, would run slower and with different numbers from production [Likely].
   Copy the run folder to ASTI after `freeze`.

### `generate`: answer with each model

9. `generate` reads `contexts.jsonl` and runs every question with each model in `--models`, in the order given.
   The default is `qwen3:8b,qwen3.5:9b`.
   It needs only Ollama, not PostgreSQL or the embedder.
10. The messages are the production messages from `akita/generation.py`:
    the system message is `SYSTEM_PROMPT`, and the user message is `_format_passages(contexts) + "\n\nQuestion: " + question`.
    Import these names. Do not copy the prompt text, because a copy drifts.
11. The request is `POST {OLLAMA_URL}/api/chat` with this body:
    `{"model": m, "messages": [...], "stream": true, "think": false, "keep_alive": "30m", "options": {"num_ctx": <config num_ctx>, "temperature": TEMPERATURE, "seed": 1234, "num_predict": 1024}}`.
    `TEMPERATURE` is imported from `akita/generation.py`.
    `num_predict` 1024 is a safety cap for both models.
    It is not a production value.
12. Before the measured run of a model, send one warm-up request with the longest prompt in `contexts.jsonl` and discard it.
    This loads the model, so the load time is not counted as TTFT.
13. After the warm-up, call `GET {OLLAMA_URL}/api/ps`.
    Record `size` and `size_vram` for the model.
    Ollama allocates the KV cache for `num_ctx` when the model loads, so this value is the model's peak VRAM for the run.
    `/api/ps` counts only this server's model. On a shared GPU, `nvidia-smi` totals include the processes of other users, so do not use them.
14. After the last question of a model, send `{"model": m, "keep_alive": 0}` to unload it before the next model starts.
15. For each answer, measure and record:
    - `ttft_s`: time from sending the request to the first stream line with non-empty `message.content`.
    - `total_s`: time from sending the request to the line with `done: true`.
    - From the final line: `prompt_eval_count`, `prompt_eval_duration`, `eval_count`, `eval_duration`, `load_duration` (nanoseconds), and `done_reason`.
    - `decode_tps` = `eval_count / (eval_duration / 1e9)`. `prefill_tps` = `prompt_eval_count / (prompt_eval_duration / 1e9)`.
    - `raw_text`: all `message.content` pieces joined.
    - `thinking_chars`: length of all `message.thinking` pieces joined.
    - `text`: `raw_text` after the production `THINK_BLOCK` removal and `.strip()`, as `generate()` does.
    - `valid_citations` and `invalid_citations` from `parse_citations(text, len(contexts))`.
    - `think_leak`: true when `thinking_chars > 0`, or `raw_text` contains `<think>` or `</think>`.
    - `truncated`: true when `done_reason` is `"length"`.
    - `exact_refusal`: true when `text == NOT_FOUND_TEXT`. No other normalisation.
16. `generate` writes one line per (model, question) to `answers.jsonl`.
17. When both models are done, `generate` writes the blind judging sheet `judge.csv` and its key `key.json`.
    - The sheet holds one row per answer to an answerable question where `exact_refusal` is false.
    - Unanswerable rows and exact refusals are scored by the exact match, so they are not on the sheet.
    - The rows are shuffled with `random.Random(1234)`.
    - Each row shows `system` as `X` or `Y`. `key.json` maps `X` and `Y` to model names. The X/Y assignment uses the same seed.
    - The sheet shows the question, the answer text, and the full text of each cited passage, with its number.

### `score`: the captain judges, then the tool decides

18. The captain fills `judge.csv` without opening `key.json`.
    For each row, set `supported` to `y` when every cited claim is supported by its cited passage, else `n`. This is the A-10 judgement.
    `note` is free text.
19. `score` reads `answers.jsonl`, `judge.csv`, and `key.json`.
    An answerable question with `exact_refusal` true counts as not supported.
    It writes `summary.json`, prints one table, and prints one of the verdicts `SWITCH`, `KEEP`, or `INVALID`, with the failed gates.
20. `score` appends one line per model to `docs/plan/experiments.jsonl`:
    `{"date", "git_sha", "dirty", "golden_sha256", "config": "llm-ab:<model>", "host", "gpu", "n_answerable", "n_unanswerable", "supported", "exact_refusals", "false_refusals", "invalid_citations", "answers_with_valid_citation", "think_leaks", "ttft_p50", "ttft_p95", "total_p95", "decode_tps_median", "size_vram_gib", "verdict", "note"}`.

### Metrics, per model

| Metric | Definition |
|---|---|
| `answers_with_valid_citation` | Answerable rows with at least one valid label (A-9) |
| `invalid_citations` | Sum of invalid labels over all rows |
| `supported` | Answerable rows judged `y` (A-10) |
| `exact_refusals` | Unanswerable rows where `exact_refusal` is true (A-11) |
| `false_refusals` | Answerable rows where `exact_refusal` is true |
| `think_leaks` | Rows where `think_leak` is true |
| `truncated` | Rows where `truncated` is true |
| `ttft_p50`, `ttft_p95`, `total_p95` | Over all rows with a model call, in seconds |
| `decode_tps_median`, `prefill_tps_median` | Over all rows with a model call |
| `size_vram_gib` | `size_vram` from step 13, in GiB |

p95 uses the nearest-rank method on the sorted values.

### Decision rule

The incumbent is `qwen3:8b`. The challenger is `qwen3.5:9b`.
N is the number of answerable questions. U is the number of unanswerable questions.
The verdict is `SWITCH` only when every gate passes. Otherwise it is `KEEP`.

| Gate | The challenger passes when |
|---|---|
| G1 thinking | `think_leaks` is 0 |
| G2 refusal | `exact_refusals` is at least ceil(0.8 x U) (A-11: 4 of 5), and at least the incumbent's `exact_refusals`; and `false_refusals` is at most the incumbent's |
| G3 citations | `invalid_citations` is at most the incumbent's value, and `answers_with_valid_citation` is at least the incumbent's value |
| G4 groundedness | `supported` is at least ceil(0.8 x N), and at least the incumbent's `supported` + max(2, ceil(0.1 x N)) |
| G5 VRAM | `size_vram_gib` minus the incumbent's `size_vram_gib` is at most 1.0 |
| G6 speed | `ttft_p95` is at most 1.25 x the incumbent's, and `decode_tps_median` is at least 0.8 x the incumbent's |

A tie keeps the incumbent, because a switch has a cost: larger weights, a newer engine path, and a re-check of the D-19 VRAM budget on the RTX 3060.
G5 keeps at least about 0.8 GiB free in the D-19 VRAM budget.
G6 is a ratio, because the V100 is not the deploy GPU.
The V100 has HBM2 at about 900 GB/s, and the RTX 3060 has 360 GB/s, so absolute tokens per second on ASTI are about 2.5 times the deploy values and do not transfer.
After a `SWITCH`, SL-5 re-measures the absolute numbers on the RTX 3060 against D-23 before the change ships.

The verdict is `INVALID` in these cases:
- The incumbent itself fails G1.
- `run.json` shows that the two models ran with different server settings (KV cache type, flash attention, or GPU).
- More than 10 percent of a model's rows have `error` set.

## Interface

```
uv run --extra gpu python evaluation/ab_llm.py freeze   [--out evaluation/ab_runs/<run_id>]
uv run --extra cpu python evaluation/ab_llm.py generate --run evaluation/ab_runs/<run_id> [--models qwen3:8b,qwen3.5:9b]
uv run --extra cpu python evaluation/ab_llm.py score    --run evaluation/ab_runs/<run_id>
```

`<run_id>` is `YYYYMMDD-HHMM-<short hostname>`.
`generate` and `score` need no GPU in the Python process, so `--extra cpu` is enough.

### Run folder

| File | Written by | Content |
|---|---|---|
| `contexts.jsonl` | freeze | One line per question: `{"qid", "question", "kind", "contexts": [{"chunk_id", "text", "doc_id", "source_path", "heading_path", "page_no", "rerank_score", "expanded"}], "config": {QueryConfig fields}, "embedder", "reranker", "git_sha", "dirty", "golden_sha256", "host"}` |
| `answers.jsonl` | generate | One line per (model, question): `{"model", "model_digest", "qid", "kind", "n_contexts", "raw_text", "text", "thinking_chars", "valid_citations", "invalid_citations", "exact_refusal", "think_leak", "truncated", "ttft_s", "total_s", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration", "load_duration", "done_reason", "decode_tps", "prefill_tps", "error"}` |
| `run.json` | generate | `{"ollama_version", "models": {name: {"digest", "size", "size_vram", "think_param"}}, "gpu", "server_env", "server_log_checks", "git_sha", "dirty", "started", "finished"}` |
| `judge.csv` | generate | Columns: `row_id, qid, system, question, answer, cited_passages, supported, note` |
| `key.json` | generate | `{"X": "<model>", "Y": "<model>"}` |
| `summary.json` | score | The metrics table per model, each gate with pass or fail, and the verdict |

`evaluation/ab_runs/` is not git-ignored.
The captain commits the run folder after the run, so the result has a git record.
`contexts.jsonl` and `judge.csv` hold paper text, so the repository must stay inside the institution (Q-15).

`run.json` `gpu` comes from `nvidia-smi --query-gpu=name,memory.total --format=csv,noheader -i <the GPU in use>`, or null when `nvidia-smi` is not available.
`server_env` holds the values that the captain set when he started `ollama serve` (see the next section). `generate` reads them from its own environment, because the captain starts both from the same shell script.

## Running on the ASTI V100 32 GB, without sudo

ASTI GPUs are shared between accounts, and the captain has no sudo.
So Ollama runs as a user process from the captain's home directory.
It must not use a system Ollama service or its port.

### Facts that set the steps

- Ollama supports NVIDIA compute capability 5.0 and newer with driver 550 or newer. Its GPU table lists the V100 at compute capability 7.0 (Context7 /ollama/ollama docs/gpu.mdx).
- CUDA 13.0 removed offline compilation and library support for compute capability below 7.5, which includes Volta (NVIDIA CUDA 13.0 notes; Tom's Hardware on the CUDA 12.9 announcement). Ollama still builds a `cuda_v12` runner next to `cuda_v13` (Context7 /ollama/ollama docs/development.md and llama/server/CMakeLists.txt). On a V100, Ollama must load the `cuda_v12` runner [Likely]. Check it in the server log (see the checks below).
- Ollama turns flash attention on only when the backend and the device support it (docs/faq.mdx). Flash attention on Volta is not confirmed [Guessing]. The q8_0 KV cache needs flash attention. If the log shows flash attention off, set `OLLAMA_KV_CACHE_TYPE=f16` for both models and record it. The comparison stays fair, because both models use the same settings.
- `/api/ps` reports only the models of this Ollama server, so it is the VRAM source on a shared GPU.

### Steps

1. Check the driver: `nvidia-smi` must show driver 550 or newer. If it is older, stop and ask the ASTI admin.
2. Install in user space:
   `mkdir -p $HOME/ollama && curl -fsSL https://ollama.com/download/ollama-linux-amd64.tar.zst | tar x --zstd -C $HOME/ollama`.
   The archive is `.tar.zst`, so the host needs `zstd` (check with `command -v zstd`). The official instructions extract to `/usr` with sudo (docs/linux.mdx). Extracting to `$HOME/ollama` gives `$HOME/ollama/bin/ollama` and `$HOME/ollama/lib/ollama`.
3. Pick one free GPU: `nvidia-smi --query-gpu=index,memory.used,utilization.gpu --format=csv`. Choose the index with the least memory in use.
4. Start the server from one shell script, in `tmux` or with `nohup`, with these variables:

   | Variable | Value | Why |
   |---|---|---|
   | `OLLAMA_HOST` | `127.0.0.1:<port>`, for example `127.0.0.1:$((20000 + $(id -u) % 10000))` | Not the default 11434, so it does not collide with another user's server. Other users on the same host can still reach a 127.0.0.1 port, so use a port nobody else uses |
   | `OLLAMA_MODELS` | `$HOME/ollama-models` | Models in the captain's own directory. Both models need about 12 GB of disk (5.2 GB + 6.6 GB). Check the home quota first |
   | `CUDA_VISIBLE_DEVICES` | The index from step 3 | One GPU per job. A model split over two GPUs gives numbers that do not transfer |
   | `OLLAMA_NUM_PARALLEL` | `1` | Same as the deploy server (D-22) |
   | `OLLAMA_FLASH_ATTENTION` | `1` | Same as the deploy server, where Volta supports it |
   | `OLLAMA_KV_CACHE_TYPE` | `q8_0`, or `f16` if flash attention is off | Same for both models |
   | `OLLAMA_MAX_LOADED_MODELS` | `1` | One model at a time, so the VRAM numbers do not mix |
   | `OLLAMA_KEEP_ALIVE` | `30m` | The script unloads each model itself (step 14) |

5. Pull the models with the same variables in the shell: `$HOME/ollama/bin/ollama pull qwen3:8b` and `$HOME/ollama/bin/ollama pull qwen3.5:9b`.
6. Set `OLLAMA_URL=http://127.0.0.1:<port>` in `.env`, then run `generate` and `score` from the repository (`uv sync --extra cpu` first).
7. Stop the server when the run ends, so the GPU is free for other users.

### Checks in the Ollama server log

Write these into `run.json` `server_log_checks`:
- The line that names the GPU shows compute capability 7.0 and the `cuda_v12` library. If Ollama fell back to the CPU, the run is `INVALID`.
- Flash attention is on or off.
- The KV cache type that the runner uses.

### If ASTI uses a batch scheduler (for example SLURM)

Apply this only if jobs must go through a scheduler.
- Request one GPU, for example `srun --gres=gpu:1 --time=02:00:00 --pty bash`, or the same in an `sbatch` script.
- Start `ollama serve`, run `generate`, and stop the server inside the same job. The server must not outlive the job.
- Do not set `CUDA_VISIBLE_DEVICES` by hand. The scheduler sets it for the allocated GPU.
- Keep `OLLAMA_MODELS` on a file system that the compute node can read. Pull the models once on a node with internet access, if the compute nodes have none.

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| Golden set has fewer than 10 answerable or fewer than 5 unanswerable questions | Print both counts and exit before any retrieval or model call | exit 2 | stderr |
| `SYSTEM_PROMPT` does not contain `NOT_FOUND_TEXT` (D-26 not in the code) | Exit before any model call, and name D-26 | exit 2 | stderr |
| `golden.yaml` changed after `freeze` (`golden_sha256` differs) | Refuse to generate | exit 2 | stderr |
| Run folder already holds `answers.jsonl` for a model | Refuse, and name the file; do not append to an old run | exit 2 | stderr |
| Database, embedder, or reranker unavailable during `freeze` | Exit and write no `contexts.jsonl` | exit 1 | stderr |
| `OLLAMA_URL` not set | Exit and name the variable | exit 1 | stderr |
| Ollama unreachable before the first model | Exit and write nothing | exit 1 | stderr |
| Model not pulled (HTTP 404 from Ollama) | Exit and print `ollama pull <model>` | exit 1 | stderr |
| HTTP 400 that names `think` | Retry that request once without the `think` field, record `"think_param": "omitted"` in `run.json` for that model, and continue | continue | WARNING |
| One request times out after 180 s, or the stream breaks | Record the row with `error` set (`"timeout"` or `"stream_broken"`) and the partial text, then continue | continue | WARNING |
| More than 10 percent of a model's rows have `error` set | Finish, but mark the model's run invalid in `run.json` | `score` prints `INVALID` | ERROR |
| `judge.csv` has a row with an empty `supported` | List the row ids and exit without a verdict | exit 2 | stderr |
| A `supported` value is not `y` or `n` | List the row ids and exit | exit 2 | stderr |
| `key.json` missing or does not name both models | Exit | exit 2 | stderr |
| Working tree has uncommitted changes | Run, and record `"dirty": true` | continue | none |

## Out of scope for this component

- An LLM judge. A person judges groundedness (eval.md, A-10).
- Retrieval metrics. `evaluation/run_eval.py` owns them.
- More than two models, or more than one run per question.
- Changes to `SYSTEM_PROMPT`, `QueryConfig`, or any file under `akita/`. D-26 is a precondition, not part of this component.
- Latency targets on the deploy GPU. D-23 and SL-5 own them.
- Starting or stopping the ASTI Ollama server. The captain's shell script does it.

## Acceptance

```
QA_ROWS:      None yet. The tech-lead adds rows after the captain accepts this spec (proposed: one row per gate computation in score, one for the think-leak detection, one for the exact-refusal match, one for the blind shuffle, and one manual row for the ASTI run).
TEST_CMD:     uv run --extra cpu pytest tests/test_ab_llm.py
DONE_WHEN:    The tests pass with a fake Ollama (httpx.MockTransport) and no network; and one real run folder from ASTI is committed with a summary.json verdict.
```

The tests must cover:
- TTFT and the stream parse, with a fake stream that sends `thinking` pieces first.
- `think_leak` for three cases: a `thinking` field, a lone `</think>`, and a full `<think>...</think>` block.
- `exact_refusal` for the exact sentence, the sentence with a trailing citation, and the sentence in quote marks (only the first is true).
- Every gate G1 to G6, each with one passing and one failing input, and the tie that keeps the incumbent.
- The same seed gives the same shuffle and the same X/Y key.
- Each exit-2 case in the error table.

## Notes for the implementer

- D-26 makes the refusal a fixed sentence, so A-11 is an exact match and needs no human. The human judges only `supported` on answerable rows. An answerable question that the model refuses counts against it twice: as a false refusal (G2) and as not supported (G4).
- `qwen3.5:9b` thinks by default, and its model card says it does not support the `/think` and `/nothink` soft switch. `think: false` in the request is the only control. G1 makes a leak a hard fail, because a leak adds latency and puts reasoning text into the citation check.
- Both models use the same `seed`, `temperature`, and `num_ctx`. The seed reduces variation between runs. It does not make the two models comparable token by token, and it does not need to.
- With 10 answerable questions, one answer is 10 percent. That is why G4 asks for a margin of at least 2 answers, and why a tie keeps the incumbent. 30 answerable and 10 unanswerable is a better size when the golden set has them.
- `freeze` and `generate` are separate so that ASTI needs no database, no corpus, and no bf16. It also proves that both models saw the same passages.
- 32 GB on the V100 holds either model with room to spare. VRAM is not a limit on ASTI. G5 compares the two models, not the card.
