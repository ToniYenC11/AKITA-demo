# Build order

Written 2026-09-27.
Updated 2026-10-13 for the deploy hardware decision (D-18).
This replaces the phases and the timeline of `data/learning_guide.md` where they conflict.
The learning guide's method stays: build badly first, then read; two gates per slice; evaluation before reranking; never cut ingestion or evaluation.

## Units and estimates

One session = one 5-hour usage window, about 3 hours of decision-quality work.
Capacity is about 0.5 sessions per day.
Source of both numbers: the captain's profile in tech-lead memory, from earlier projects. The captain must confirm them for AKITA.
Every estimate below is the raw guess multiplied by 2. The multiplier is 2, always.

## Gates per slice (from the learning guide, kept)

- Code gate: `/review <files>` and fix every Critical finding.
- Knowledge gate: `/learning_test <topic>` at 80% or higher.
- Measure gate (new): any slice that changes retrieval appends a line to `docs/plan/experiments.jsonl`.

## MVP slices (v1)

| Slice | Objective | Done when | Sessions (raw x 2) | De-risks | Blocks |
|---|---|---|---|---|---|
| SL-0 Walking skeleton | PDF to answer to an outsider, dense only | Session 1: GET /health through a Cloudflare quick tunnel opens on a phone on mobile data. End: the walking-skeleton DONE_WHEN in 06-architecture.md (outsider, own device, answer cites one of 5 papers). QA rows S-1 to S-11, A-1 to A-4 pass on 5 PDFs. | 2.5 x 2 = 5 | AS-1 Docling on 7 GB, AS-4 engine client, AS-7 metadata, D-17 streaming through the tunnel | everything |
| SL-1 Lexical branch and RRF | The one-statement hybrid retriever | S-12 to S-17 pass; A-7 passes; the ts_debug check (S-13) is recorded | 1.5 x 2 = 3 | AS-3 english parser on real identifiers | SL-2 |
| SL-2 Golden set and baseline | The number GraphRAG must beat | A-12, A-13 pass; four baseline lines in experiments.jsonl; A-5, A-6 evaluated | 2 x 2 = 4 | AS-2 golden set is writable | SL-3, G-0, all of stage 2 |
| G-0 Extraction and citation probe (throwaway) | Decide whether stage 2 is worth building, and on which hardware | A written result: precision and recall of extraction on 20 hand-labelled chunks for each model tried; the count of in-corpus citation pairs and Semantic Scholar coverage for the 50 papers. No production code. | 1 x 2 = 2 | AS-10, AS-11, AS-13; feeds Q-4, Q-9, Q-11 | stage 2 promotion |
| SL-3 Reranker | Better top 5, proven by the baseline | S-18 and A-8 pass; rerank p50 and p95 recorded | 1 x 2 = 2 | AS-5 CPU rerank latency | SL-4 |
| SL-4 Cited answers and the query API | The MVP as a product | S-19 to S-24 pass; A-9 to A-11 judged; A-14 and A-15 pass with a named outsider | 1.5 x 2 = 3 | R-GEN-1, R-API-1 | MVP ship |
| SL-5 Deploy on Tier 1 (D-18) | Serve from the deploy PC (RTX 3060 12 GB, Ryzen 5 5600, 32 GB RAM) | A-14 and A-15 re-run on the deploy PC; eval re-run gives the same retrieval numbers; rerank p50 and p95 recorded on the deploy CPU; the box survives one reboot with services in order Postgres → engine → API | 2 x 2 = 4 | AS-12 hardware, AS-5 on the deploy CPU | none (blocked on Q-5 and on the built PC) |

SL-0 builds thin versions of later components: hybrid-retriever with the dense CTE only, answer-chain without rerank, and query-api with /health and /query.
SL-1 and SL-4 then complete those specs.

SL-0 to SL-4 plus G-0 = 19 sessions.
At 0.5 sessions per day from 2026-09-28, that is 38 days: 2026-11-05.
Default ship date (Q-8): **2026-11-08**, an MVP demo to the adviser through the tunnel, on the dev box.
The 3 days after 2026-11-05 are the only buffer; the cut ladder below absorbs any larger overrun.
SL-5 stays outside the ship date.
The hardware is decided (D-18), but the MVP demo runs on the dev box and Q-5 is open.

## Stage 2 slices (GraphRAG, v2)

Each starts only after its promotion trigger in 00-requirements.md.

| Slice | Objective | Done when | Sessions (raw x 2) | De-risks |
|---|---|---|---|---|
| G-1 Deterministic graph | Authors, categories, citations from APIs, no LLM | A-16 and A-17 pass | 1.5 x 2 = 3 | AS-13 |
| G-2 Extraction | Entities and relations per chunk on the extraction model | A-18 passes; the run is idempotent | 2 x 2 = 4 | AS-11 at full scale |
| G-3 Graph branch | Third CTE in the RRF | A-19: relational nDCG@5 at least baseline + 0.05, others not below baseline - 0.02 | 2 x 2 = 4 | the whole stage |
| G-4 Recommend | Paper-to-paper recommendations with reasons | A-20 | 1 x 2 = 2 | R-REC-1 |
| G-5 Global search | Communities and map-reduce answers | A-21 | 3 x 2 = 6 | R-GRAPH-3 (trigger only) |

G-1 to G-4 = 13 sessions, about 26 days after the MVP.

## Run one slice through the whole pipeline first

SL-0 is that slice: spec → the captain's code → `/review` → QA rows → merged.
After SL-0, tech-lead re-plans SL-1 to SL-4 with what SL-0 taught (actual sessions against 5, Docling time and memory, streaming through the tunnel).

## Cut ladder (decided now)

Trigger: the project runs 50% over plan, measured as sessions spent against sessions planned at the end of any slice.
Cut in this order.
Stop cutting when the plan fits the ship date again.

1. Cut the HTTP streaming polish in SL-4: return the whole answer in one response. Keep citations and refusal. Cost: A-14 (a) fails; the demo waits a few seconds for text.
2. Cut G-0 from the MVP timeline and run it after the demo. Cost: stage 2 starts without its go/no-go data; the extraction hardware answer (Q-4, Q-11) loses its best input.
3. Cut SL-3 (the reranker). Keep hybrid retrieval. Cost: nDCG@5 stays at the fused baseline; the old guide estimated about 18% more retrieval failures.

Never cut: SL-0, SL-2 (evaluation), the refusal path, the golden set's exact-term questions.
Stage 2 cut order when its own plan runs 50% over: G-5 first, then G-4, then the relations part of G-2 (keep entities and mentions).

## Kill and pause criteria (decided now)

- Pause stage 2 (not the project) if G-0 finds extraction precision under 0.80 on every model the captain can run, and Q-11 is no. Ship the MVP plus a metadata-only graph instead.
- Pause stage 2 if the corpus stays mixed (Q-9) and G-0 finds fewer than 20 in-corpus citation pairs.
- Re-plan the MVP (tech-lead, one attempt) if SL-0 takes more than 10 sessions.
- Stop tuning retrieval when three consecutive measured changes each move nDCG@5 by less than 0.01. Move to the next slice.

## Knowledge gates per slice

| Slice | `/learning_test` topic |
|---|---|
| SL-0 | Docling parsing and chunking; pgvector HNSW and cosine distance |
| SL-1 | PostgreSQL full-text search (tsvector, tsquery, ts_rank) and reciprocal rank fusion |
| SL-2 | Retrieval evaluation metrics (Recall@k, MRR, nDCG) |
| SL-3 | Bi-encoders against cross-encoders |
| SL-4 | Grounded generation with citations through Ollama /api/chat (Qwen3, think off, refusal text) |
| SL-5 | LLM serving on Ollama: quantisation (Q4_K_M), KV cache type (q8_0, f16), num_ctx, server settings |
| G-2 | Knowledge-graph extraction with structured output |
| G-3 | GraphRAG local search |
