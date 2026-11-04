"""
generation.py — Grounded answer generation.

Sends the assembled passages to a local model and returns its answer. Two
things matter more than the prompt wording.

num_ctx: Ollama defaults to a small context window and silently truncates
beyond it, so carefully retrieved passages fall off the end with no error.
The caller sets it explicitly, from QueryConfig.

Permission to decline: a model that cannot say "I don't know" will
confabulate from thin context instead. The instruction to decline is the
single most load-bearing line in the prompt.

The answer's citations are checked against the passages it was given. A
citation to a passage that does not exist is the clearest sign that the model
answered from somewhere other than the context.

Usage:
    from akita.generation import generate
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

from akita.config import get_generation_settings
from akita.context import RetrievedContext

logger = logging.getLogger(__name__)

TEMPERATURE = 0.1
REQUEST_TIMEOUT = 180.0

NOT_FOUND_TEXT = (
    "I could not find anything in the indexed documents that addresses this question."
)

SYSTEM_PROMPT = """You answer questions using only the numbered passages provided.

Rules:
- Use only information stated in the passages. Do not add outside knowledge.
- Cite the passage number in square brackets after each claim, like [2].
- If the passages do not contain the answer, say so plainly and stop. Do not
  guess, and do not assemble an answer from loosely related material.
- If the passages disagree, say so and cite both.
- Be concise. Do not restate the question."""

# Matches [2] and [1, 3]. Bracketed text that is not all numbers is ignored.
CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")

# Qwen3 reasons before answering unless told not to. Removed in case a server
# version ignores the request, so the reasoning never reaches the citation check.
THINK_BLOCK = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


@dataclass(frozen=True)
class Answer:
    """A generated answer with the passages it was grounded in.

    Attributes:
        text: The model's response, or the fixed not-found text.
        contexts: Passages supplied to the model, in prompt order.
        question: The question as asked.
        found: False when no passage was relevant and the model was not called.
        citations: Passage numbers cited in the text that exist, in order of
            first use. Number n refers to contexts[n - 1].
        invalid_citations: Cited numbers with no matching passage.
    """

    text: str
    contexts: tuple[RetrievedContext, ...]
    question: str
    found: bool = True
    citations: tuple[int, ...] = ()
    invalid_citations: tuple[int, ...] = ()


def not_found(question: str) -> Answer:
    """Fixed answer for a question with no relevant passages."""
    return Answer(text=NOT_FOUND_TEXT, contexts=(), question=question, found=False)


def parse_citations(text: str, passage_count: int) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Split cited passage numbers into valid and invalid.

    Args:
        text: The model's answer.
        passage_count: How many passages the prompt had.

    Returns:
        Valid and invalid numbers, each in order of first use, without repeats.
    """
    cited: list[int] = []
    for match in CITATION.finditer(text):
        for number in match.group(1).split(","):
            value = int(number)
            if value not in cited:
                cited.append(value)

    valid = tuple(n for n in cited if 1 <= n <= passage_count)
    invalid = tuple(n for n in cited if not 1 <= n <= passage_count)
    return valid, invalid


def _format_passages(contexts: list[RetrievedContext]) -> str:
    """Render passages as a numbered block for the prompt.

    Args:
        contexts: Passages in prompt order.

    Returns:
        One labelled block per passage, numbered from one.
    """
    blocks = []
    for number, context in enumerate(contexts, start=1):
        heading = " > ".join(context.heading_path) or "(no heading)"
        page = f", page {context.page_no}" if context.page_no else ""
        blocks.append(
            f"[{number}] {context.source_path}{page}, section: {heading}\n{context.text}"
        )
    return "\n\n".join(blocks)


def generate(
    question: str,
    contexts: list[RetrievedContext],
    num_ctx: int,
) -> Answer:
    """Generate an answer grounded in the supplied passages.

    Args:
        question: The user's question, unmodified.
        contexts: Passages from assemble_context, in prompt order.
        num_ctx: Context window to request. Must hold the passages, the
            prompt, and the answer, or Ollama truncates without warning.

    Returns:
        The answer, the passages it was given, and its checked citations.

    Raises:
        RuntimeError: If the generation server is not configured.
        httpx.HTTPError: If the model server is unreachable or errors.
    """
    if not contexts:
        logger.warning("No context retrieved | question=%r", question)
        return not_found(question)

    settings = get_generation_settings()
    prompt = f"{_format_passages(contexts)}\n\nQuestion: {question}"

    response = httpx.post(
        f"{settings.url}/api/chat",
        json={
            "model": settings.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
            "stream": False,
            "think": False,
            "options": {"num_ctx": num_ctx, "temperature": TEMPERATURE},
        },
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    text = THINK_BLOCK.sub("", response.json()["message"]["content"]).strip()
    citations, invalid = parse_citations(text, len(contexts))

    if invalid:
        logger.warning(
            "Answer cites passages that do not exist | invalid=%s | passages=%d",
            invalid, len(contexts),
        )
    logger.info(
        "Generated | model=%s | passages=%d | cited=%d | chars=%d",
        settings.model, len(contexts), len(citations), len(text),
    )

    return Answer(
        text=text,
        contexts=tuple(contexts),
        question=question,
        citations=citations,
        invalid_citations=invalid,
    )
