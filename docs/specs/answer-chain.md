# Spec: answer-chain

```
COMPONENT:     answer-chain
OWNER_AGENT:   coding-backend (review lane; the captain writes the code)
ROOT:          src/akita/generate/answer.py, prompts/answer.md
STAGE:         AWAITING-IMPL
IMPLEMENTS:    R-GEN-1
DEPENDS_ON:    hybrid-retriever, rerank
DECISIONS:     D-1, D-6, D-7, D-8
```

## Behaviour

1. The chain is LCEL: question → `HybridRetriever` → `RunnableLambda(rerank)` → format context → `ChatPromptTemplate` → `ChatOpenAI` → `StrOutputParser`.
2. `ChatOpenAI` reads `llm.base_url`, `llm.model`, `llm.api_key` (from the environment variable named in config), `temperature=0`, and `max_tokens=512` from `config.yaml`. The same code serves Ollama and vLLM (D-7).
3. Format context: the reranked chunks become blocks labelled `[1]` to `[5]` in rerank order (best first). Each block starts with `arxiv_id`, `paper_title`, and `heading_text`, then the chunk text.
4. The prompt lives in `prompts/answer.md` under version control. It tells the model to: answer only from the blocks; cite each claim with its label, such as `[2]`; answer exactly with the refusal text when the blocks do not hold the answer.
5. The refusal text is fixed: `The papers in the AKITA corpus do not answer this question.`
6. If the retriever returns 0 chunks, the chain returns the refusal text and does not call the LLM.
7. `answer_stream(question)` yields the model's text as it arrives. After the last token it yields a separator line `\n\n---\nSources:\n`, then one line per label that appears in the answer and exists in the context: `[n] <arxiv_id> — <paper_title> (<heading_text>)`.
8. If the finished answer is not the refusal text and contains no valid label, the sources block says `No valid citation. Treat this answer as unsupported.`
9. Labels that the answer uses but the context does not hold (for example `[7]`) are listed under `Invalid citations:` and do not map to a paper.

## Interface

```
build_chain(cfg) -> Runnable            # the LCEL chain, used by eval for generation checks
answer_stream(question: str) -> AsyncIterator[str]
REFUSAL: str = "The papers in the AKITA corpus do not answer this question."
```

## Error cases

| Condition | Behaviour | Status or signal | Logged as |
|---|---|---|---|
| LLM engine unreachable before the first token | Raise `LLMUnavailable("llm")` | exception (query-api maps it to 503) | ERROR with base_url |
| LLM stream breaks after some tokens | Yield `\n[ERROR: generation stopped: llm]` and end the stream; no sources block | stream ends | ERROR |
| Database unreachable | `RetrievalUnavailable("database")` passes through | exception (503) | ERROR |
| Model returns reasoning text (for example a Qwen3 `<think>` block) | Disable thinking in the engine request for Qwen3 models (chat template setting); do not strip text in code | config | none |
| Context plus prompt exceed the model's `max_model_len` | Cannot happen by design: 5 chunks x 512 tokens + prompt stay under 4,096 tokens | none | none |

## Out of scope for this component

- Conversation history, follow-up questions, query rewriting.
- Retrying the LLM with a different prompt when it fails to cite.

## Acceptance

```
QA_ROWS:      S-19, S-20, S-21, A-9, A-10, A-11
TEST_CMD:     .venv/bin/python -m pytest tests/test_answer.py
DONE_WHEN:    S-19 to S-21 pass with a fake chat model (langchain_core fake LLM) and no network; A-9 to A-11 are judged by the captain on the real engine.
```

## Notes for the implementer

- Tests use a fake chat model that returns fixed text, so label parsing and the refusal path are tested without an engine.
- Best chunk first follows "Lost in the Middle" (old learning guide Phase 6).
- The sources list is what makes AKITA a recommender in v1: it names the papers to read.
