# AKITA — Learning Guide

How to build this RAG pipeline from nothing, and what to study at each step.

Written in Simplified Technical English.
Companion to `budget-gpu-rag-deployment-guide.md` and the architecture plan.

---

## How to use this guide

### The depth rule

You will want to study each tool completely before you use it.
Do not do this. It is the fastest way to stall.

Follow this order instead:

1. Build the part badly. Spend 30 minutes. Accept that it is wrong.
2. Find the specific way it fails. Write that failure down.
3. Read the reference to fix that failure.
4. Fix it.

The reading lands because you have a broken thing to repair.
The same reading before you build slides off, because nothing holds it.

**Study a part in depth only after you have already made it work badly.**

### Two gates per phase

Each phase ends with two gates. Pass both before you continue.

- **Code gate.** Run `/review <the files you wrote>`. Fix every Critical finding.
- **Knowledge gate.** Run `/learning_test <topic>`. Score 80% or higher.

The knowledge gate matters more than it looks.
Working code proves the code works. It does not prove you understand it.
You will change this pipeline many times. You cannot change what you do not understand.

### The unit of time

This guide counts **sessions**. One session is about 5 hours of real work.

The calendar estimates assume 4 sessions per week.
Multiply by 1.5 if you also hold a full-time job.
The estimates already include the time you will lose to environment problems.
They are not optimistic.

---

## The map

A RAG pipeline has two paths. Learn them as two separate things.

```
INGESTION (offline, runs rarely, slow is acceptable)
  document → parse → chunk → embed → store

QUERY (online, runs constantly, must be fast)
  question → embed → retrieve → rerank → prompt → generate → answer
```

Most tutorials teach these as one pipeline. That hides the important fact.
Ingestion decides your ceiling. Query decides your latency.
A bad chunk cannot be repaired at query time. No reranker saves it.

**Retrieval quality sets the limit on answer quality.**
An 8B model with the right 3 chunks beats a 70B model with the wrong 10.
Spend your effort on retrieval. This guide allocates time that way.

---

## Phase 0 — Foundations

**Goal:** State what RAG solves and what it does not solve.

**Time:** 2 sessions.

### Study in depth

- Why a language model needs retrieval at all. Parametric knowledge against non-parametric knowledge.
- What a vector embedding is. Why similar meaning gives a small distance.
- Why cosine similarity, and not Euclidean distance, for text.
- What RAG cannot fix: a wrong source document, a question with no answer in the corpus.

### Build

Nothing yet. This is the one phase with no code.

Write one page instead. Answer these three questions in your own words:

1. What question will a student ask AKITA that a plain LLM answers wrongly?
2. Which document holds the right answer?
3. How would a librarian find it?

Question 3 is the design. Every later phase automates a librarian.

### References

| Topic | Reference |
| :--- | :--- |
| The original idea | [Lewis et al. 2020, *Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks*](https://arxiv.org/abs/2005.11401) |
| Embeddings, from the ground up | [Cohere LLM University — Text Embeddings](https://cohere.com/llmu) |
| Vector search concepts | [Weaviate Academy — Vector Search fundamentals](https://weaviate.io/developers/academy) |

Read the 2020 paper for section 1 and section 2 only.
The method it describes is dated. The problem statement is not.

### Exit gate

`/learning_test RAG fundamentals and embeddings`

---

## Phase 1 — The walking skeleton

**Goal:** Get one bad answer from your own corpus, end to end.

**Time:** 3 sessions.

This phase builds the worst RAG system that still works.
No hybrid search. No reranker. No evaluation.
Fixed-size chunks of 500 characters. Dense retrieval only. Top 3 chunks.

Build it badly on purpose. It becomes your baseline.
You cannot measure an improvement without a worse thing to compare against.

### Build

```
src/akita/config.py       pydantic-settings, one config object
src/akita/ingest/index.py load 5 text files, chunk by character count, embed, store
src/akita/retrieve/dense.py   embed the question, return top 3
src/akita/generate/answer.py  stuff 3 chunks into a prompt, call Ollama
main.py                   a CLI that takes a question and prints an answer
```

Use plain `.txt` files. Do not touch PDFs yet.
Use `QdrantClient(path="./qdrant_local")`. Do not run Docker yet.
Use `ollama pull llama3.2:3b`. Your development box cannot hold an 8B model.

### Study in depth

- How `fastembed` loads an ONNX model and returns vectors.
- What a Qdrant collection is. What a point is. What a payload is.
- Why the LLM call needs the chunks inside the prompt, not in a separate field.

### References

| Topic | Reference |
| :--- | :--- |
| Qdrant collections and points | [Qdrant — Quickstart and Concepts](https://qdrant.tech/documentation/) |
| FastEmbed usage | [FastEmbed README and examples](https://github.com/qdrant/fastembed) |
| The OpenAI-compatible API | [Ollama — OpenAI compatibility](https://docs.ollama.com/openai) |

### Exit gate

- Ask a question. Get a wrong or thin answer. **This is success.**
- Write down exactly why the answer was bad. That list drives Phases 2 to 5.
- `/review src/akita/`
- `/learning_test vector databases and embedding pipelines`

---

## Phase 2 — Ingestion, done properly

**Goal:** Turn real documents into chunks that carry their own meaning.

**Time:** 3 sessions.

This phase raises your ceiling more than any other.
Most RAG systems fail here and blame the model.

### Study in depth

**Parsing.** A PDF has no paragraphs. It has positioned glyphs.
A naive extractor turns a table into a column of numbers with no headers.
The answer to "what is the maximum pressure" lives in that table.

**Chunking.** This is the part to study hardest. Learn these four strategies:

| Strategy | How it splits | When it works |
| :--- | :--- | :--- |
| Fixed size | Every N characters | Never, for real documents |
| Recursive | On paragraph, then sentence, then word | A safe default |
| Structure-aware | On headings and table boundaries | Technical documents. **Use this.** |
| Semantic | Where the meaning shifts | Costly. Rarely worth it. |

**The context problem.** A chunk that reads "It must not exceed 40 PSI" is useless alone.
Which thing? The chunk lost its heading.
The fix is to prepend the heading path to the chunk before you embed it.

Anthropic measured this. Adding context to each chunk cut retrieval failures by **35%**.
Read that write-up. It is the highest-value single reference in this guide.

### Build

```
src/akita/ingest/parse.py   Docling → structured document
src/akita/ingest/chunk.py   HybridChunker, 512 tokens, 64 overlap, heading path in metadata
src/akita/ingest/index.py   rewrite: idempotent on a content hash
```

Make ingestion idempotent now, not later.
Run it twice. The chunk count must not double.
You will re-ingest a hundred times while you tune. Duplicates will poison every measurement.

### References

| Topic | Reference |
| :--- | :--- |
| **Chunk context (read this first)** | [Anthropic — Introducing Contextual Retrieval](https://www.anthropic.com/news/contextual-retrieval) |
| Document parsing | [Docling documentation](https://docling-project.github.io/docling/) |
| Chunking strategies compared | [Pinecone — Chunking Strategies for LLM Applications](https://www.pinecone.io/learn/chunking-strategies/) |

### Exit gate

- Print 5 chunks. Every one must make sense with no other chunk beside it.
- Confirm that no table is split in half.
- Run ingestion twice. Confirm the chunk count stays the same.
- `/review src/akita/ingest/`
- `/learning_test document chunking strategies and parsing`

---

## Phase 3 — Retrieval

**Goal:** Find the right chunk when the question uses different words, and when it uses exact ones.

**Time:** 4 sessions.

### Study in depth

**Why dense retrieval alone fails.**
Embeddings match meaning. They do not match strings.
Ask for error code `E-4021`. A dense retriever returns chunks about errors in general.
It has no reason to prefer the chunk that holds that exact code.

**BM25.** Learn the formula and what each term does.

- Term frequency: a word that appears often in a chunk matters more.
- Inverse document frequency: a word that appears in every chunk matters less.
- Length normalisation: a long chunk does not win merely by holding more words.

Do not skip the formula. BM25 is 30 years old and still beats many neural retrievers on exact terms.

**Reciprocal Rank Fusion.** You now have two ranked lists with scores that do not compare.
A cosine score of 0.82 and a BM25 score of 14.3 mean nothing together.

RRF solves this by **throwing the scores away** and using only rank position.

```
score(doc) = sum over each list of  1 / (k + rank_in_that_list)     with k = 60
```

That is the whole algorithm. One line.
Cormack showed in 2009 that it beats more complex fusion methods.
Understand why: rank is comparable across systems, and raw score is not.

### Build

```
src/akita/ingest/index.py     add: sparse BM25 vector beside the dense vector
src/akita/retrieve/hybrid.py  query_points with two Prefetch objects + FusionQuery(RRF)
```

Qdrant fuses on the server. You write no fusion maths.
But implement RRF by hand once, on paper, for 2 lists of 5 documents.
Then delete it. You must understand what the server does for you.

### References

| Topic | Reference |
| :--- | :--- |
| BM25 explained properly | [Elastic — Practical BM25](https://www.elastic.co/blog/practical-bm25-part-2-the-bm25-algorithm-and-its-variables) |
| The RRF paper | [Cormack et al. 2009, SIGIR](https://dl.acm.org/doi/10.1145/1571941.1572114) |
| Hybrid search in Qdrant | [Qdrant — Hybrid Queries](https://qdrant.tech/documentation/concepts/hybrid-queries/) |

### Exit gate

Two queries must both work:

1. An exact term, such as a code or a part number. BM25 must find it.
2. A paraphrase that shares no words with the document. Dense must find it.

Both must appear in the fused result.
If one fails, your two vectors are not both populated. Check the upsert.

- `/review src/akita/retrieve/`
- `/learning_test BM25 hybrid search and reciprocal rank fusion`

---

## Phase 4 — Evaluation

**Goal:** Replace your opinion with a number.

**Time:** 3 sessions.

**This phase comes before reranking. Do not reorder it.**

Almost every tutorial adds a reranker, then declares the system better.
That is a guess. You cannot know the reranker helped without a number from before it.

You are about to spend many sessions tuning.
Without a baseline, you will tune in circles and trust whichever change you made last.

### Study in depth

**The golden set.** 30 to 50 real questions. For each one, name the chunk that answers it.
Write them from the real corpus. Do not invent questions that fit your chunks.

**The metrics.** Learn what each one hides.

| Metric | Question it answers | Blind spot |
| :--- | :--- | :--- |
| Recall@50 | Did the right chunk survive retrieval? | Ignores rank completely |
| MRR | How high was the first right chunk? | Ignores every chunk after the first |
| nDCG@5 | Are the top 5 in a good order? | Needs graded relevance, not binary |

Recall@50 is your gate. If the chunk is not in the 50, no reranker can save it.
MRR and nDCG measure the ordering that the reranker will change.

### Build

```
eval/golden_set.jsonl   30-50 question and chunk-id pairs
eval/run_eval.py        ranx metrics over the golden set
```

Record the three numbers. Write them in a file with the date.
This is your baseline. Every later change gets measured against it.

### The discipline

Change one thing. Measure. Write down the result.
Do not change the chunk size and the reranker together.
When two changes move a number, you learn nothing about either.

### References

| Topic | Reference |
| :--- | :--- |
| Building the golden set | [Retrieval Evaluation for RAG — Metrics Guide](https://www.dataaihub.co/learn/retrieval-evaluation) |
| nDCG worked through | [Towards Data Science — DCG@k and nDCG@k](https://towardsdatascience.com/how-to-evaluate-retrieval-quality-in-rag-pipelines-part-3-dcgk-and-ndcgk/) |
| The metrics library | [ranx documentation](https://amenra.github.io/ranx/) |

### Exit gate

- `python eval/run_eval.py` prints three numbers.
- You can state what each number means without looking it up.
- `/learning_test retrieval evaluation metrics`

---

## Phase 5 — Reranking

**Goal:** Improve the order of the top results, and prove it with the number from Phase 4.

**Time:** 2 sessions.

This phase is short because you already built the hard parts.

### Study in depth

**Bi-encoder against cross-encoder.** This is the whole idea.

| | Bi-encoder (your embedder) | Cross-encoder (your reranker) |
| :--- | :--- | :--- |
| Reads | Question and chunk separately | Question and chunk together |
| Speed | Very fast. Vectors are precomputed. | Slow. One pass per pair. |
| Accuracy | Lower | Higher |
| Scales to | Millions of chunks | About 50 chunks |

The bi-encoder never sees the question and the chunk at the same time.
It compares two summaries made in isolation.
The cross-encoder reads both together, so it can notice that the chunk answers *this* question.

That is why the pattern is retrieve 50, then rerank to 5.
A cheap wide net, then an expensive precise filter.

Anthropic measured the same stack you are building.
Contextual embeddings plus BM25 cut failures by 49%. Adding a reranker took it to 67%.

### Build

```
src/akita/retrieve/rerank.py   TextCrossEncoder, 50 in, 5 out
```

### Exit gate

- Re-run `eval/run_eval.py`. Compare nDCG@5 against your Phase 4 baseline.
- **If nDCG@5 did not improve, the reranker is not wired in.** Find the bug. Do not proceed.
- Recall@50 must not change. The reranker reorders. It does not retrieve.
- `/review src/akita/retrieve/rerank.py`

---

## Phase 6 — Generation and citations

**Goal:** Produce an answer that names its sources and refuses when it cannot answer.

**Time:** 3 sessions.

### Study in depth

**The prompt is code.** Keep it in a file. Put it under version control. Change it deliberately.

**Grounding.** The instruction that matters most is the refusal.
Tell the model to answer "The documents do not contain this" when the chunks do not hold the answer.
A RAG system that invents answers is worse than no system, because it is confident.

**Citations.** Give each chunk an ID in the prompt. Require the model to cite the ID.
A citation you can check is the only defence against a plausible wrong answer.

**Streaming.** Server-sent events. The first token should arrive in under a second.
Total time matters less than time to first token.

**Context order.** Models attend most to the start and the end of a long prompt.
Put your best chunk first. This is a real, measured effect.

### Build

```
src/akita/generate/answer.py   prompt build, citations, streaming
src/akita/api.py               FastAPI, /query streams, /health checks both services
```

### References

| Topic | Reference |
| :--- | :--- |
| Prompt design for grounded answers | [Anthropic — Prompt engineering overview](https://docs.claude.com/en/docs/build-with-claude/prompt-engineering/overview) |
| Streaming from FastAPI | [FastAPI — Custom responses and streaming](https://fastapi.tiangolo.com/advanced/custom-response/) |
| Position effects in long context | [Liu et al., *Lost in the Middle*](https://arxiv.org/abs/2307.03172) |

### Exit gate

- Ask a question the corpus cannot answer. The system must refuse.
- Every answer names chunk IDs. Open one and confirm it supports the claim.
- Tokens stream. They do not arrive in one block.
- `/review src/akita/generate/ src/akita/api.py`

---

## Phase 7 — Serving on the GPU

**Goal:** Move from the development box to the RTX 3060, and survive a reboot.

**Time:** 4 sessions.

This phase is systems work, not RAG work.
You said you want to learn deployment. This is that phase.

### Study in depth

**Quantisation.** What AWQ does, and why 4-bit weights still give usable quality.
Why vLLM supports AWQ and GPTQ but not EXL2.

**PagedAttention.** vLLM's central idea.
It manages the KV cache in fixed blocks, the way an operating system manages virtual memory pages.
Without it, a long conversation fragments the cache and crashes a 12 GB card.

**The memory trap.** `--gpu-memory-utilization` is a fraction of **total** card memory.
It is not a fraction of free memory.
So vLLM must start before the embedder and the reranker load. Order is not optional.

**systemd ordering.** `After=` sets start order. `Requires=` sets the dependency.
Get this wrong and the failure appears only on reboot, not when you test by hand.

### Build

```
deploy/vllm.service    starts after docker, before the API
deploy/akita.service   After=vllm.service  Requires=vllm.service
```

### References

| Topic | Reference |
| :--- | :--- |
| vLLM engine arguments | [vLLM — Engine arguments](https://docs.vllm.ai/en/stable/configuration/engine_args.html) |
| Quantisation support by GPU | [vLLM — Supported hardware](https://docs.vllm.ai/en/stable/features/quantization) |
| PagedAttention, the paper | [Kwon et al., *Efficient Memory Management for LLM Serving*](https://arxiv.org/abs/2309.06180) |
| systemd unit ordering | [systemd.unit manual](https://www.freedesktop.org/software/systemd/man/systemd.unit.html) |

### Exit gate

- `nvidia-smi` shows total use below 11.0 GB while the system serves a query.
- **Reboot the machine.** All three services come up in order with no help.
- Re-run `eval/run_eval.py`. The numbers match the CPU run. Retrieval does not depend on the LLM.
- `/learning_test vLLM quantization and GPU memory management`

---

## Phase 8 — Operations

**Goal:** Know that the system broke before a student tells you.

**Time:** 3 sessions.

### Study in depth

- Structured logging. Log the question, the retrieved chunk IDs, and the latency of each stage.
- Which stage is slow? You cannot know without per-stage timing.
- Re-indexing. What happens to a running query when a document changes?

### Build

- `structlog` on every stage boundary.
- A `/health` endpoint that checks Qdrant and the LLM endpoint, and reports which one failed.
- A re-index script that writes to a new collection, then switches an alias.

### Exit gate

- Stop Qdrant. `/health` reports Qdrant as the failure, not a generic 500.
- Read one log line and state which stage was slowest.

---

## Timeline

| Phase | Topic | Sessions |
| :--- | :--- | ---: |
| 0 | Foundations | 2 |
| 1 | Walking skeleton | 3 |
| 2 | Ingestion | 3 |
| 3 | Retrieval | 4 |
| 4 | Evaluation | 3 |
| 5 | Reranking | 2 |
| 6 | Generation and citations | 3 |
| 7 | Serving on the GPU | 4 |
| 8 | Operations | 3 |
| | **Total** | **27** |

27 sessions is about **135 hours**.
At 4 sessions per week, that is **7 weeks**.
At 2 sessions per week, that is **14 weeks**.

You have a working system that answers questions after Phase 1, in **week 2**.
Everything after that makes the answers correct.

### If you must go faster

Cut in this order. Stop when you reach your time budget.

1. Cut Phase 8. Run it by hand instead. Cost: you find failures late.
2. Cut Phase 5. Keep hybrid retrieval without the reranker. Cost: about 18% more retrieval failures.
3. Cut Phase 7. Stay on Ollama on the CPU. Cost: slow answers, but correct ones.

**Never cut Phase 2 or Phase 4.**
Cut Phase 2 and your ceiling drops, and no later phase raises it.
Cut Phase 4 and you cannot tell whether any change helped.

---

## What not to study yet

These topics will find you. They are interesting. They are not your bottleneck.

| Topic | Why to skip it now |
| :--- | :--- |
| GraphRAG | Solves multi-hop questions. You do not have those yet. |
| Agentic RAG | Adds a planning loop. Fix single-shot retrieval first. |
| Fine-tuning an embedder | Needs thousands of labelled pairs. Chunking gains are larger and free. |
| LangChain, LlamaIndex | You chose plain Python to see the mechanism. A framework hides it. |
| Semantic caching | The naive version serves wrong answers. Use vLLM prefix caching instead. |
| Multimodal RAG | A second whole pipeline. Finish the text one. |

Revisit this list after Phase 8. Some of it will then be your real bottleneck.

---

## Reference library

### Read first

1. [Anthropic — Introducing Contextual Retrieval](https://www.anthropic.com/news/contextual-retrieval) — the highest value per minute here.
2. [Elastic — Practical BM25](https://www.elastic.co/blog/practical-bm25-part-2-the-bm25-algorithm-and-its-variables)
3. [Pinecone — Chunking Strategies](https://www.pinecone.io/learn/chunking-strategies/)

### Papers worth the effort

| Paper | Read it for |
| :--- | :--- |
| [Lewis et al. 2020 — RAG](https://arxiv.org/abs/2005.11401) | The problem statement |
| [Cormack et al. 2009 — RRF](https://dl.acm.org/doi/10.1145/1571941.1572114) | Why rank beats score |
| [Kwon et al. 2023 — PagedAttention](https://arxiv.org/abs/2309.06180) | Why vLLM exists |
| [Liu et al. 2023 — Lost in the Middle](https://arxiv.org/abs/2307.03172) | Why chunk order matters |

### Documentation you will reopen constantly

- [Qdrant](https://qdrant.tech/documentation/) — hybrid queries, capacity planning
- [vLLM](https://docs.vllm.ai/en/stable/) — engine arguments, quantisation
- [FastEmbed](https://github.com/qdrant/fastembed) — supported models list
- [Docling](https://docling-project.github.io/docling/) — parsing and chunking

Fetch these through Context7 rather than a browser. It returns the current version.

### Structured courses

Use one only if a phase blocks you. Do not run a course beside this guide.

- [Boot.dev — Learn Retrieval Augmented Generation](https://boot.dev) — builds every component in Python, no framework. Closest match to this guide.
- [DeepLearning.AI short courses](https://www.deeplearning.ai/short-courses/) — 1 to 2 hours each, good for one narrow topic.
- [Weaviate Academy](https://weaviate.io/developers/academy) — vector search theory.

---

## The three traps

**Trap 1 — You study before you build.**
You read the whole Qdrant documentation before you insert one vector.
The reading does not stay, because nothing holds it in place.
*Antidote:* 30 minutes of bad code first. Always.

**Trap 2 — You tune without measuring.**
You change the chunk size. The answer looks better. You keep the change.
You changed nothing real, and now you trust a false result.
*Antidote:* Phase 4 before Phase 5. No exceptions.

**Trap 3 — You rebuild instead of continuing.**
Phase 3 makes Phase 1 code look wrong. You want to start again cleanly.
Starting again feels like progress and produces none.
*Antidote:* Refactor the one module that blocks you. Leave the rest ugly. Ugly and measured beats clean and unknown.

---

## Where you are now

You have finished nothing. That is the correct position.

Your next action is Phase 0.
Write one page that answers the three questions in that phase.
Do not open an editor. Do not install a package.

The page decides what the whole system retrieves.
Every phase after it is machinery that serves that page.
