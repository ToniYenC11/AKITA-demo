# Risk register

Top 5 first.
Each risk has a mitigation or an explicit acceptance.

| Rank | ID | Risk | Kind | Mitigation or acceptance |
|---|---|---|---|---|
| 1 | RK-1 | No dated, external ship event, so the local repository never leaves the laptop (the dominant failure mode of solo projects). | delivery | Default ship date 2026-11-08 (Q-8). Session 1 of SL-0 puts GET /health on a tunnel URL that a phone opens. The walking skeleton is done only when a named outsider uses it. |
| 2 | RK-2 | Graph extraction with an 8B 4-bit model is too imprecise, so the graph adds noise, not signal. | quality (stage 2) | G-0 measures precision on 20 hand-labelled chunks before any graph code. Extraction runs offline on the largest hardware (D-11). The deploy card holds 8B-class models only (D-18), so a larger extraction model needs Tier 3 or Q-11. Fallback: a metadata-only graph (authors, citations) with no LLM. |
| 3 | RK-3 | The corpus is too mixed for a graph to help (the current 50 PDFs come from unrelated queries). | product (stage 2) | Q-9. G-0 counts in-corpus citation pairs. Stage 2 promotion requires a coherent corpus. |
| 4 | RK-4 | ts_rank without IDF and AND-joined websearch_to_tsquery make the lexical branch weak on natural-language questions. | quality (accepted, D-4) | Accepted by the captain. The eval reports the zero-row fraction and exact-term hits. D-4 REVISIT_IF lists the measured next steps ('simple' tsvector, OR query, pg_search). |
| 5 | RK-5 | The deploy PC is not ready, or the extraction hardware (Q-4, Q-11) stays undecided past the MVP, so SL-5 and stage 2 extraction block. | schedule | The serving hardware is decided: RTX 3060 12 GB, Tier 1 (D-18). Every v1 slice runs on Tier 0. The MVP ships on the dev box through a tunnel. G-0 gives the captain the model-size evidence for Q-4 and Q-11. |
| 6 | RK-6 | Docling needs more than the 7 GB dev box has on some PDFs. | platform | SL-0 records peak RSS. Run ingest with Ollama and the API stopped. Fallback: ingest on the deploy PC (32 GB RAM, D-18), on the HPC cluster (batch), or with Docling OCR off. |
| 7 | RK-7 | The quick tunnel buffers or breaks chunked streaming. | demo | Tested in SL-0. Fallback: a named Cloudflare tunnel (free account) or an in-person LAN demo. |
| 8 | RK-8 | Ollama, sentence-transformers, or Qwen3 model tag upgrades change behaviour silently. | maintenance | Pin Python versions in uv.lock; pin full Ollama model tags (D-21); re-run the eval after upgrades. |
| 9 | RK-9 | Exposing the dev box through a public tunnel lets strangers load it. | security | The tunnel runs only during a demo; no data beyond public papers is reachable; no write endpoint exists on the query API. |
| 10 | RK-10 | Paper licences forbid showing full text outside the institution. | compliance | Q-15 owned by the adviser or institution. Default: no public deployment. Not legal advice. |

## Cost model

- Money: 0 for v1 software and services. All models are local. arXiv and Semantic Scholar APIs are free.
- Hardware: PHP 51,950 for the deploy PC (D-18), the sum of the 7 line prices in the captain's estimate of 2026-10-13.
- Worst case under abuse: the tunnel URL leaks during a demo; the cost is dev-box load, not money. Kill switch: stop `cloudflared` (Ctrl-C).
- Stage 2 hosted extraction (only if Q-11 is yes): price it with the provider's current price page before the decision. No number is given here because none was verified.
