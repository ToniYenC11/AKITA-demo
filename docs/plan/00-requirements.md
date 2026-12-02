# Requirements

Written 2026-09-27 by tech-lead, from the captain's direction change of the same day.
This document replaces the requirements implied in `data/pure-roaming-gem.md` and `data/learning_guide.md`.
Every requirement has an acceptance criterion.
The acceptance criteria come before the architecture, so they are the independent check on the specs.

## Problem statement

AKITA answers a researcher's question from a local corpus of arXiv papers, and it names the papers that support the answer.
The MVP is a search-and-answer tool with citations: hybrid dense and lexical retrieval, a reranker, and a local LLM.
The final product adds a knowledge graph (GraphRAG) so that AKITA can relate papers through shared methods, authors, and citations, and can recommend related papers.
The pitch says "recommendation system on an HPC cluster"; the MVP is smaller and duller than that: it is a cited Q&A over about 50 papers on one machine.
That gap is where the scope creep lives, so the graph stage must beat a measured MVP baseline before it counts as progress.

Unstated parts:

- Users are probably students and researchers at the captain's institution. The number at launch is unknown (Q-7).
- The quality bar is "a cited claim that a person can check". An uncited or unsupported answer is a failure, not a partial success.
- The maintenance burden is re-ingestion. Each change to chunking, the embedder, or the extraction schema forces a full re-ingest.

## Users

| User | What they are trying to do | How many at launch |
|---|---|---|
| Researcher or student (implied) | Find which papers in the corpus answer a question, and read the supporting passage | Unknown. Default 1-3 (Q-7) |
| The captain | Build and learn RAG, then GraphRAG, and demonstrate it | 1 |
| Adviser or panel (implied) | Judge the demo | Unknown (Q-8) |

## Requirements

IDs are permanent.
Never renumber them.
v1 is the MVP (hybrid RAG).
v2 is the final product stage (GraphRAG).

### R-ING-1 — Ingest the corpus

```
PRIORITY:     v1
REQUIREMENT:  Every PDF in data/pdf/ becomes searchable chunks that carry their paper's arXiv metadata, and a repeat run adds nothing.
ACCEPTANCE:   (a) After one ingest run over N PDFs, the number of distinct doc_id values in the chunks table equals N minus the PDFs named in the run's failure log (D-27: doc_id is the PDF hash).
              (b) A second ingest run over the same PDFs changes the chunks row count by 0.
              (c) Every chunk row has a non-empty text and a heading_path (the heading_path can be empty only for text before the first heading). The paper title arrives with paper-metadata (planned, not built).
              (d) No chunk is longer than 512 tokens as counted by the Qwen/Qwen3-Embedding-0.6B tokenizer.
              (e) A person prints 5 random chunks, and each one is readable without its neighbours.
QA_ROWS:      A-1, A-2, A-3, A-4
SOURCE:       Captain (README pipeline), learning_guide Phase 2 gate
```

### R-RET-1 — Hybrid retrieval

```
PRIORITY:     v1
REQUIREMENT:  For a question, AKITA returns candidate passages found by meaning and by exact terms, fused into one ranked list.
ACCEPTANCE:   (a) On the golden set, Recall@30 of the fused list is at least the higher of dense-only Recall@30 and lexical-only Recall@30, minus 0.02.
              (b) For each exact-term golden question (arXiv ID, method name, dataset name), the eval report states whether the lexical branch alone put the target chunk in its top 50.
              (c) A long natural-language question for which the lexical branch returns zero rows still returns a non-empty fused list.
              (d) After the reranker, nDCG@5 on the golden set is higher than nDCG@5 of the fused list before the reranker, and Recall@30 is unchanged.
QA_ROWS:      A-5, A-6, A-7, A-8
SOURCE:       Captain decision D-4 (Postgres full-text + pgvector + RRF), learning_guide Phases 3 and 5
```

### R-GEN-1 — Cited answer or refusal

```
PRIORITY:     v1
REQUIREMENT:  AKITA answers from the retrieved passages only, cites the papers it used, and refuses when the passages do not hold the answer.
ACCEPTANCE:   (a) For 10 answerable golden questions, every answer contains at least one citation label, and every label maps to a passage that was in the prompt.
              (b) A person opens each cited passage for those 10 answers and judges that it supports the cited claim in at least 8 of 10 answers.
              (c) For 5 questions whose answer is not in the corpus, AKITA returns the fixed refusal text in at least 4 of 5.
              (d) Each answer ends with a list of the cited papers (arXiv ID and title).
QA_ROWS:      A-9, A-10, A-11
SOURCE:       learning_guide Phase 6 gate; product goal "academic recommendation"
```

### R-EVAL-1 — Retrieval baseline

```
PRIORITY:     v1
REQUIREMENT:  AKITA measures retrieval quality on a fixed golden set and records each result with its date and code version.
ACCEPTANCE:   (a) The golden set holds at least 30 questions written by the captain from the real corpus, and at least 10 of them are exact-term questions (arXiv IDs, method names, dataset names, acronyms).
              (b) One command prints Recall@30, MRR@10, and nDCG@5 for four configurations: dense-only, lexical-only, hybrid, and hybrid plus reranker.
              (c) The same command appends one JSON line per configuration to docs/plan/experiments.jsonl with the date, the git commit, and the golden-set file hash.
              (d) Two runs on the same commit and data give identical numbers.
QA_ROWS:      A-12, A-13
SOURCE:       learning_guide Phase 4 ("never cut"); captain: GraphRAG must beat this baseline
```

### R-API-1 — Someone else can use it

```
PRIORITY:     v1
REQUIREMENT:  A person other than the captain asks a question from their own device and receives the answer as a stream.
ACCEPTANCE:   (a) A named person, on their own device, sends a question and sees the answer text arrive in several parts, not in one block.
              (b) GET /health reports the status of the database and of the LLM engine by name.
              (c) With the database stopped, GET /health names the database as the failed dependency, and POST /query returns an error that names the database, not a bare 500.
QA_ROWS:      A-14, A-15
SOURCE:       Operating rule "ship to an outsider early"; learning_guide Phase 6 and Phase 8 gates
```

### R-GRAPH-1 — Knowledge graph of the corpus

```
PRIORITY:     v2
REQUIREMENT:  AKITA holds a graph of papers, authors, citations, and extracted concepts (methods, tasks, datasets, metrics), linked to the chunks that mention them.
ACCEPTANCE:   (a) Every paper has its author and category edges from arXiv metadata.
              (b) Citation edges exist for every paper that Semantic Scholar resolves, and the ingest report names each paper it could not resolve.
              (c) On a hand-labelled sample of 20 chunks, extracted concept precision is at least 0.80 and recall is at least 0.60.
              (d) Re-running graph extraction on unchanged chunks adds 0 rows.
QA_ROWS:      A-16, A-17, A-18
SOURCE:       Captain direction (GraphRAG final product)
PROMOTION:    R-EVAL-1 baseline is recorded AND the extraction probe (slice G-0) reaches precision 0.80 on its sample with a model that runs on hardware the captain has.
```

### R-GRAPH-2 — Graph-augmented retrieval beats the baseline

```
PRIORITY:     v2
REQUIREMENT:  Adding a graph branch to retrieval improves answers to relational questions without hurting the others.
ACCEPTANCE:   (a) On the relational subset of the golden set (at least 10 questions that need two or more papers or a shared method), nDCG@5 of hybrid-plus-graph is at least 0.05 higher than the recorded MVP baseline.
              (b) On the rest of the golden set, nDCG@5 does not drop by more than 0.02.
QA_ROWS:      A-19
SOURCE:       Captain: "the MVP golden set and metrics become the baseline that GraphRAG must beat"
PROMOTION:    R-GRAPH-1 accepted.
```

### R-REC-1 — Recommend related papers

```
PRIORITY:     v2
REQUIREMENT:  For a paper in the corpus, AKITA lists related corpus papers and states the shared method, author, or citation that relates them.
ACCEPTANCE:   For 10 seed papers chosen by the captain, a person judges at least 3 of the top 5 recommendations relevant in at least 7 of the 10 lists, and every recommendation shows its reason.
QA_ROWS:      A-20
SOURCE:       README product goal "Academic Recommendation System"
PROMOTION:    R-GRAPH-1 accepted.
```

### R-GRAPH-3 — Corpus-level questions (global search)

```
PRIORITY:     v2
REQUIREMENT:  AKITA answers questions about the whole corpus (for example "what are the main themes") from community summaries.
ACCEPTANCE:   For 5 corpus-level golden questions, a person judges at least 4 answers correct and complete against a theme list the captain wrote before the run.
QA_ROWS:      A-21
SOURCE:       GraphRAG "global search" (Microsoft GraphRAG concept)
PROMOTION:    At least 5 corpus-level golden questions fail under R-GRAPH-2, AND the corpus is larger than 200 papers.
```

## Non-goals

| Not building | Why not | Promotion trigger |
|---|---|---|
| User accounts, login, per-user history | Launch users are under 10. Accounts add personal data for no measured need. | More than 10 regular users ask for saved history. |
| Semantic answer cache | A small embedder scores "Can I do X?" and "Can I not do X?" as near-identical, so a cache serves wrong answers (old plan W3). | Never in v1. Reconsider only with a measured repeat-query rate above 30%. |
| LLM-written Cypher or SQL (text-to-query) | An 8B-class model writes wrong queries, and a generated query is an injection surface. AKITA uses fixed parameterised queries only. | A golden question class that no fixed query can answer. |
| Qdrant, Neo4j, or any second datastore | One Postgres holds vectors, full text, and the graph tables (D-3, D-9). | D-9 REVISIT_IF fires. |
| Fine-tuning the embedder or the LLM | Needs thousands of labelled pairs. Chunking and retrieval gains are larger and free. | Golden set above 500 labelled pairs and a retrieval plateau across three changes. |
| Figures, equations as images, multimodal RAG | A second pipeline. Text first. | Golden questions that need a figure fail in more than 20% of cases. |
| Agentic or multi-step query planning (LangGraph agents) | Measure single-shot retrieval first. | R-GRAPH-2 accepted and multi-hop questions still fail. |
| Serving the query API on the HPC cluster | HPC clusters usually run batch jobs, not long-lived services (Q-4). | The HPC admin confirms a persistent service is allowed. |
| Public redistribution of PDF files or full text | arXiv licences vary per paper. | Q-15 answered by the institution. |
| A web front end beyond the API | The API plus a minimal client proves the product. | After R-API-1, a named user asks for one. |

## Constraints and invariants

| ID | Constraint | Kind | Consequence if broken |
|---|---|---|---|
| C-1 | arXiv access stays at 1 request per 3 s and serial, for downloads and metadata alike. | interface | arXiv blocks the IP. |
| C-2 | The captain writes all code. Agents plan and review only. | platform | The learning goal of the project fails. |
| C-3 | One database: PostgreSQL with pgvector. Vectors, full text, and graph tables live in it. | platform | Two stores drift, and ingest loses one transaction boundary. |
| C-4 | The deploy PC is Tier 1 (D-18), but development stays on the dev box. Every v1 component must run on the CPU-only dev box (Tier 0) with only config changes to move up a tier. | platform | The build blocks on access to the deploy PC. |
| C-5 | User text reaches SQL only as a bound parameter. | security | SQL injection. |
| C-6 | Evaluation is mandatory. No retrieval change counts as an improvement without an experiments.jsonl line. | performance | Tuning in circles on opinion. |
| C-7 | Stage 2 adds tables, columns, and one RRF branch. It never rewrites a v1 table or the v1 retriever interface. | interface | The MVP baseline stops being comparable. |
| C-8 | Model licences apply. Llama 3.1 uses the Llama 3.1 Community Licence. Qwen3 models use Apache-2.0. | regulatory | Licence breach at deploy. |
| C-9 | Philippines Data Privacy Act (RA 10173) applies to any personal data. | regulatory | See "Data collected". |

## Data collected

The cheapest compliance strategy is to not collect personal data.
AKITA stores no user identity.

| Data | Why it is needed | Lawful basis | Retention | Deletion path |
|---|---|---|---|---|
| Author names and affiliations from arXiv metadata | Citations, and author edges in stage 2 | Publicly available scholarly metadata. Flag for the adviser: RA 10173 still counts names as personal information. Not legal advice. | While the paper is in the corpus | Remove the paper; ON DELETE CASCADE removes its rows |
| Question text in local logs | Debugging and building the golden set | No identity is attached. Rejected alternative: log nothing (cost: no way to debug a bad answer). | 30 days, then delete | Delete the log file |
| IP address, user ID, cookies | Not needed | Not collected | none | none |

## Open questions

Hardware questions come first, as the captain asked.
Each question has a default assumption, so the plan does not stall.
"Effect if wrong" says what changes when the answer differs from the default.
Q-1 and Q-2 were resolved on 2026-10-13 (D-18).

| ID | Question | Default assumption | Effect if the default is wrong | Blocks | Who resolves | Resolved |
|---|---|---|---|---|---|---|
| Q-1 | Does the deploy PC have an NVIDIA GPU? Which model, and how much vRAM? | Unknown. Build on Tier 0 (CPU). Plan for Tier 1 (12 GB). | A 24 GB card allows a 14B or 32B model (see tier table). No GPU keeps a 3-4B model and slow answers. | SL-5 deploy, D-8 model choice | captain | yes, 2026-10-13: NVIDIA RTX 3060 12 GB, Tier 1 (D-18) |
| Q-2 | How much system RAM and how many CPU cores does the deploy PC have? | At least 16 GB RAM and 6 cores | Under 16 GB, Docling ingest and the CPU reranker cannot run beside the LLM; ingest must run elsewhere. | SL-5 | captain | yes, 2026-10-13: 32 GB DDR4-3200 and a Ryzen 5 5600 with 6 cores and 12 threads (D-18) |
| Q-3 | Is the deploy PC a separate machine from the HPC cluster? | Yes. The PC serves queries. The cluster runs offline batch jobs only. | If the cluster must also serve, Q-4's service question becomes blocking. | SL-5, G-2 | captain | no |
| Q-4 | On the HPC cluster: GPU type and count per node, scheduler (SLURM?), maximum job time, container support (Apptainer?), outbound internet, persistent services allowed? | SLURM, Apptainer, 1-4 GPUs of 40-80 GB per node, 24 h job limit, internet on login node only, no persistent services | Changes which extraction model is possible in stage 2 and how models reach the nodes. | G-2 | captain with HPC admin | no |
| Q-5 | Deploy OS: headless Linux, or Windows with WSL2? | Ubuntu 24.04 headless | WSL2 on the deploy box adds GPU-passthrough and service-start caveats. | SL-5 | captain | no |
| Q-6 | Must users reach AKITA from outside the institution network? | No. Campus LAN or VPN. The outsider demo uses a temporary tunnel. | Public exposure needs TLS, rate limiting, and a licence answer (Q-15). | SL-4, SL-5 | captain | no |
| Q-7 | How many people will use it at the same time at the demo? | 1-3 | 10 or more needs vLLM instead of Ollama. | SL-5 engine | captain | no |
| Q-8 | What is the ship date, and what event makes it real (defence, adviser demo, named person)? | MVP demo to the adviser on 2026-11-08 (see 04-build-order.md for the arithmetic) | An earlier date cuts from the cut ladder. A later date does not add scope. | Everything after planning | captain | no |
| Q-9 | What field and size is the target corpus? The current 50 PDFs mix unrelated topics ("Digital Signal Processing", "Transformers"). | One field, 200-1000 papers by the final stage | A mixed corpus has almost no citation edges inside it, so the graph stage adds little. This is an existential assumption for stage 2 (AS-10). | G-1, G-3 | captain | no |
| Q-10 | Which LLM runs on the dev box? Llama-3.1-8B AWQ cannot run there (no GPU, 7 GB RAM). | llama3.2:3b in Ollama for dev only; Llama-3.1-8B AWQ stays the Tier 1 model | See D-8 options. | SL-0 | captain | no |
| Q-11 | May a hosted LLM API run the offline extraction for stage 2? The input is public arXiv text. | No. Local or HPC only. | Yes makes extraction quality easy and cheap for about 1000 papers, but adds a paid dependency (BUY). | G-2 | captain | no |
| Q-12 | Will the captain request a free Semantic Scholar API key? | Yes | Without a key, citation fetch shares the anonymous pool and can be throttled. | G-1 | captain | no |
| Q-13 | Is the v1 output "cited answer plus cited-paper list" the right shape for a recommender? | Yes for v1. Paper-to-paper recommendation is R-REC-1 in v2. | If the adviser wants ranked paper lists first, R-REC-1 moves into v1 and R-GEN-1 shrinks. | SL-4 | captain with adviser | no |
| Q-14 | Accept plain relational tables in Postgres as the stage 2 graph store (D-9)? | Yes | Apache AGE or Neo4j changes G-1 to G-3 specs. | G-1 | captain | no |
| Q-15 | May the deployed system show paper text to people outside the institution? | No | Yes needs a per-paper licence check. | Q-6 | adviser or institution | no |
| Q-16 | May the captain use a scratch Postgres database for tests (created and dropped by the test run)? | Yes, database `akita_test` | No means tests share the dev database and must clean up after themselves. | SL-0 tests | captain | no |
