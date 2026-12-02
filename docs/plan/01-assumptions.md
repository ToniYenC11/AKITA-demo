# Assumption register

Ranked by P(wrong) x cost(wrong).
P and cost use a 1-5 scale.
Kinds: existential (if wrong, the project or stage is pointless), architectural (if wrong, a rewrite), cosmetic (an afternoon).
Each assumption names the cheapest test and the slice that runs it.
The build order in 04-build-order.md follows this ranking where it differs from layer order.

| Rank | ID | Assumption | Kind | P | Cost | Score | Cheapest test | Slice |
|---|---|---|---|---|---|---|---|---|
| 1 | AS-10 | The final corpus is topically coherent enough that papers share methods, authors, and citations. The current 50 PDFs come from unrelated queries. | existential (stage 2) | 4 | 5 | 20 | Count in-corpus citation pairs for the current 50 papers with 50 Semantic Scholar lookups; ask Q-9. | G-0 |
| 2 | AS-11 | A model the captain can run extracts Method/Task/Dataset/Metric entities with precision at least 0.80. | existential (stage 2) | 4 | 5 | 20 | Hand-label 20 chunks; run one prompt with qwen3:8b (already on the dev box) and with the largest model on reachable hardware; compute precision. | G-0 |
| 3 | AS-1 | Docling parses the arXiv PDFs into readable chunks on the 7 GB dev box in acceptable time. | architectural | 3 | 4 | 12 | Ingest 5 PDFs; record wall time and peak RSS; print 5 chunks. | SL-0 |
| 4 | AS-2 | The captain can write 30 golden questions, 10 of them exact-term, from the real corpus. | existential (evaluation) | 2 | 5 | 10 | Write 10 questions in one hour before any retrieval code exists. | SL-2 |
| 5 | AS-3 | The 'english' parser and websearch_to_tsquery match the corpus's identifiers. Partly measured: "GPT-4" splits into "gpt" and "-4", "Llama-3.1-8B" into four tokens (D-4). | architectural (two-way) | 3 | 3 | 9 | ts_debug on 20 identifiers taken from the corpus (QA row S-13). | SL-1 |
| 6 | AS-4 | Ollama returns a streamed reply from its native /api/chat endpoint for the Qwen3 models on every tier (D-22, D-28). | architectural | 2 | 3 | 6 | Stream one reply from Ollama on the dev box in SL-0. | SL-0 |
| 7 | AS-5 | A CPU reranker on 30 passages keeps the answer latency acceptable (p95 rerank under 2 s). | architectural (two-way) | 3 | 2 | 6 | Time 20 reranks in SL-3 on the dev box, and again in SL-5 on the Ryzen 5 5600 (D-18). | SL-3, SL-5 |
| 8 | AS-6 | Launch users are 1-3 at a time, so Ollama is enough. | architectural (two-way) | 2 | 2 | 4 | Q-7. | SL-5 |
| 9 | AS-13 | Semantic Scholar resolves at least 70% of the corpus by arXiv ID. | architectural (stage 2) | 2 | 2 | 4 | Same 50 lookups as AS-10. | G-0 |
| 10 | AS-12 | The deploy hardware is at least a 12 GB NVIDIA GPU with 16 GB RAM. Confirmed on 2026-10-13: RTX 3060 12 GB with 32 GB RAM (D-18). P went from 3 to 1; the remaining doubt is that the PC is built as listed. | architectural | 1 | 4 | 4 | Run `nvidia-smi` and `free -g` on the deploy PC. | SL-5 |
| 11 | AS-7 | arXiv metadata by id_list returns authors, abstract, and dates for every downloaded ID. | cosmetic | 1 | 2 | 2 | One id_list request for the 50 current IDs. | SL-0 |
| 12 | AS-8 | The captain accepts plain tables as the graph store (D-9). | architectural (stage 2) | 2 | 1 | 2 | Q-14. | before G-1 |

## Consequences for order

- AS-10 and AS-11 decide whether stage 2 is worth building. The G-0 probe costs about one session and uses no production code. It runs right after SL-2 (the baseline), not after the whole MVP. It also feeds the extraction hardware answer (Q-4, Q-11), because it shows which model size extraction needs. The serving hardware is decided (D-18).
- AS-1 and AS-4 go into the walking skeleton, because every later slice depends on them.
- AS-2 comes before the reranker. Evaluation before tuning is the old learning guide's rule and it stays.
