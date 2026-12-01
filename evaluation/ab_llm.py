"""A/B test of two generators on frozen contexts."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import math
import os
import random
import socket
import statistics
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import httpx
import yaml
from dotenv import load_dotenv

from akita.context import RetrievedContext
from akita.generation import (
    NOT_FOUND_TEXT,
    SYSTEM_PROMPT,
    TEMPERATURE,
    THINK_BLOCK,
    _format_passages,
    parse_citations,
)

logger = logging.getLogger("ab_llm")

ROOT = Path(__file__).resolve().parent.parent
GOLDEN_PATH = ROOT / "evaluation" / "golden.yaml"
RUNS_DIR = ROOT / "evaluation" / "ab_runs"
EXPERIMENTS_PATH = ROOT / "docs" / "plan" / "experiments.jsonl"

DEFAULT_MODELS = ("qwen3:8b", "qwen3.5:9b")
SEED = 1234
NUM_PREDICT = 1024
REQUEST_TIMEOUT = 180.0
MIN_ANSWERABLE = 10
MIN_UNANSWERABLE = 5
MAX_ERROR_SHARE = 0.10
GIB = 1024**3
SERVER_ENV_VARS = (
    "OLLAMA_HOST",
    "OLLAMA_MODELS",
    "CUDA_VISIBLE_DEVICES",
    "OLLAMA_NUM_PARALLEL",
    "OLLAMA_FLASH_ATTENTION",
    "OLLAMA_KV_CACHE_TYPE",
    "OLLAMA_MAX_LOADED_MODELS",
    "OLLAMA_KEEP_ALIVE",
)


class UsageError(Exception):
    """Bad input or state; exits with code 2."""


class FatalError(Exception):
    """Missing service or setting; exits with code 1."""


def is_unanswerable(case: dict) -> bool:
    """True when the golden case has no answer."""
    return case.get("kind") == "unanswerable"


def load_golden(path: Path = GOLDEN_PATH) -> tuple[list[dict], str]:
    """Load golden cases and check the counts."""
    raw = path.read_bytes()
    cases = yaml.safe_load(raw) or []
    unanswerable = sum(is_unanswerable(c) for c in cases)
    answerable = len(cases) - unanswerable
    if answerable < MIN_ANSWERABLE or unanswerable < MIN_UNANSWERABLE:
        raise UsageError(
            f"golden set has {answerable} answerable and {unanswerable} unanswerable "
            f"questions; need at least {MIN_ANSWERABLE} and {MIN_UNANSWERABLE}"
        )
    return cases, hashlib.sha256(raw).hexdigest()


def check_refusal_prompt(prompt: str | None = None) -> None:
    """Require D-26: the prompt holds NOT_FOUND_TEXT."""
    prompt = SYSTEM_PROMPT if prompt is None else prompt
    if NOT_FOUND_TEXT not in prompt:
        raise UsageError(
            "SYSTEM_PROMPT does not contain NOT_FOUND_TEXT; apply D-26 in "
            "akita/generation.py first"
        )


def git_info() -> tuple[str | None, bool]:
    """Return the HEAD sha and the dirty flag."""
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return None, True
    return sha, bool(status.strip())


def read_jsonl(path: Path) -> list[dict]:
    """Read one JSON object per line."""
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    """Write rows atomically, one JSON per line."""
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    tmp.replace(path)



def freeze(out: Path, golden_path: Path = GOLDEN_PATH) -> Path:
    """Retrieve once per question; write contexts.jsonl."""
    import psycopg

    from akita.config import get_dsn
    from akita.context import assemble_context
    from akita.embedding import EMBEDDING_MODEL_ID, embed_query
    from akita.fusion import reciprocal_rank_fusion
    from akita.query import QueryConfig
    from akita.reranking import RERANKER_MODEL_ID, rerank
    from akita.retrieval import prepare_connection, search_dense, search_sparse

    cases, golden_sha = load_golden(golden_path)
    check_refusal_prompt()
    config = QueryConfig()
    sha, dirty = git_info()
    rows = []
    try:
        with psycopg.connect(get_dsn()) as conn:
            prepare_connection(conn)
            for case in cases:
                question = case["question"]
                dense = search_dense(
                    conn, embed_query(question), limit=config.retrieve_k, ef_search=config.ef_search
                )
                sparse = search_sparse(conn, question, limit=config.retrieve_k)
                fused = reciprocal_rank_fusion([dense, sparse], limit=config.fuse_k, k=config.rrf_k)
                reranked = rerank(question, fused, limit=config.context_k)
                contexts = assemble_context(conn, reranked, config) if reranked else []
                rows.append({
                    "qid": case["id"],
                    "question": question,
                    "kind": "unanswerable" if is_unanswerable(case) else "answerable",
                    "contexts": [asdict(c) for c in contexts],
                    "config": asdict(config),
                    "embedder": EMBEDDING_MODEL_ID,
                    "reranker": RERANKER_MODEL_ID,
                    "git_sha": sha,
                    "dirty": dirty,
                    "golden_sha256": golden_sha,
                    "host": socket.gethostname(),
                })
                logger.info("froze %s | contexts=%d", case["id"], len(contexts))
    except Exception as exc:
        raise FatalError(f"freeze failed, no contexts.jsonl written: {exc}") from exc

    out.mkdir(parents=True, exist_ok=True)
    write_jsonl(out / "contexts.jsonl", rows)
    return out



def to_contexts(items: list[dict]) -> list[RetrievedContext]:
    """Rebuild RetrievedContext objects from JSON."""
    return [RetrievedContext(**{**c, "heading_path": tuple(c["heading_path"])}) for c in items]


def build_messages(question: str, contexts: list[RetrievedContext]) -> list[dict]:
    """Production system and user messages."""
    prompt = f"{_format_passages(contexts)}\n\nQuestion: {question}"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]


def assess(raw_text: str, thinking: str, passage_count: int) -> dict:
    """Derive text, leak, refusal, and citation fields."""
    text = THINK_BLOCK.sub("", raw_text).strip()
    valid, invalid = parse_citations(text, passage_count)
    return {
        "text": text,
        "thinking_chars": len(thinking),
        "think_leak": bool(thinking) or "<think>" in raw_text or "</think>" in raw_text,
        "exact_refusal": text == NOT_FOUND_TEXT,
        "valid_citations": list(valid),
        "invalid_citations": list(invalid),
    }


class Ollama:
    """Thin Ollama client for one model run."""

    def __init__(self, url: str, client: httpx.Client | None = None, clock=time.monotonic):
        self.url = url.rstrip("/")
        self.client = client or httpx.Client(timeout=REQUEST_TIMEOUT)
        self.clock = clock
        self.send_think = True

    def version(self) -> str:
        """Server version; FatalError if unreachable."""
        try:
            response = self.client.get(f"{self.url}/api/version")
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise FatalError(f"Ollama unreachable at {self.url}: {exc}") from exc
        return response.json().get("version", "unknown")

    def body(self, model: str, messages: list[dict], num_ctx: int) -> dict:
        """The /api/chat request body."""
        body = {
            "model": model,
            "messages": messages,
            "stream": True,
            "keep_alive": "30m",
            "options": {
                "num_ctx": num_ctx,
                "temperature": TEMPERATURE,
                "seed": SEED,
                "num_predict": NUM_PREDICT,
            },
        }
        if self.send_think:
            body["think"] = False
        return body

    def chat(self, model: str, messages: list[dict], num_ctx: int) -> dict:
        """Stream one answer and time it."""
        try:
            return self._chat_once(model, messages, num_ctx)
        except _ThinkRejected:
            logger.warning("%s rejected the think field; retrying without it", model)
            self.send_think = False
            return self._chat_once(model, messages, num_ctx)

    def _chat_once(self, model: str, messages: list[dict], num_ctx: int) -> dict:
        """One streamed request; errors go in the row."""
        content, thinking, final = [], [], {}
        ttft = None
        error = None
        start = self.clock()
        try:
            with self.client.stream(
                "POST", f"{self.url}/api/chat", json=self.body(model, messages, num_ctx)
            ) as response:
                if response.status_code == 404:
                    raise FatalError(f"model {model} not found; run: ollama pull {model}")
                if response.status_code == 400:
                    detail = response.read().decode(errors="replace")
                    if "think" in detail and self.send_think:
                        raise _ThinkRejected
                    error = f"http_400: {detail[:200]}"
                elif response.status_code >= 400:
                    error = f"http_{response.status_code}"
                else:
                    for line in response.iter_lines():
                        if not line.strip():
                            continue
                        event = json.loads(line)
                        message = event.get("message") or {}
                        if message.get("thinking"):
                            thinking.append(message["thinking"])
                        if message.get("content"):
                            if ttft is None:
                                ttft = self.clock() - start
                            content.append(message["content"])
                        if event.get("done"):
                            final = event
                            break
                        if self.clock() - start > REQUEST_TIMEOUT:
                            error = "timeout"
                            break
                    if not final and error is None:
                        error = "stream_broken"
        except httpx.TimeoutException:
            error = "timeout"
        except (httpx.TransportError, json.JSONDecodeError):
            error = "stream_broken"
        total = self.clock() - start
        if error:
            logger.warning("%s | %s", model, error)
        return {
            "raw_text": "".join(content),
            "thinking": "".join(thinking),
            "ttft_s": ttft,
            "total_s": total if final else None,
            "final": final,
            "error": error,
        }

    def ps(self, model: str) -> dict:
        """The /api/ps entry for a loaded model."""
        response = self.client.get(f"{self.url}/api/ps")
        response.raise_for_status()
        for entry in response.json().get("models", []):
            if model in (entry.get("name"), entry.get("model")):
                return entry
        return {}

    def unload(self, model: str) -> None:
        """Ask Ollama to unload the model now."""
        try:
            self.client.post(f"{self.url}/api/generate", json={"model": model, "keep_alive": 0})
        except httpx.HTTPError as exc:
            logger.warning("unload of %s failed: %s", model, exc)


class _ThinkRejected(Exception):
    """Server returned 400 about the think field."""


def answer_row(model: str, digest: str | None, item: dict, client: Ollama) -> dict:
    """Generate and assess one (model, question)."""
    contexts = to_contexts(item["contexts"])
    row = {"model": model, "model_digest": digest, "qid": item["qid"], "kind": item["kind"],
           "n_contexts": len(contexts)}
    if not contexts:
        result = {"raw_text": NOT_FOUND_TEXT, "thinking": "", "ttft_s": None,
                  "total_s": None, "final": {}, "error": None}
    else:
        result = client.chat(model, build_messages(item["question"], contexts),
                             item["config"]["num_ctx"])
    final = result["final"]
    row["raw_text"] = result["raw_text"]
    row.update(assess(result["raw_text"], result["thinking"], len(contexts)))
    row.update({
        "truncated": final.get("done_reason") == "length",
        "ttft_s": result["ttft_s"],
        "total_s": result["total_s"],
        **{k: final.get(k) for k in ("prompt_eval_count", "prompt_eval_duration",
                                     "eval_count", "eval_duration", "load_duration",
                                     "done_reason")},
        "decode_tps": _rate(final.get("eval_count"), final.get("eval_duration")),
        "prefill_tps": _rate(final.get("prompt_eval_count"), final.get("prompt_eval_duration")),
        "error": result["error"],
    })
    return row


def _rate(count: int | None, duration_ns: int | None) -> float | None:
    """Tokens per second from Ollama counters."""
    if not count or not duration_ns:
        return None
    return count / (duration_ns / 1e9)


def gpu_name() -> str | None:
    """GPU name and memory from nvidia-smi."""
    cmd = ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"]
    device = os.environ.get("CUDA_VISIBLE_DEVICES")
    if device:
        cmd += ["-i", device.split(",")[0]]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip().splitlines()[0] if out.stdout.strip() else None


def run_model(model: str, items: list[dict], client: Ollama) -> tuple[list[dict], dict]:
    """Warm up, measure every question, unload."""
    client.send_think = True
    called = [i for i in items if i["contexts"]]
    if called:
        prompts = [(build_messages(i["question"], to_contexts(i["contexts"])), i) for i in called]
        messages, longest = max(prompts, key=lambda p: len(p[0][1]["content"]))
        warm = client.chat(model, messages, longest["config"]["num_ctx"])
        if warm["error"]:
            logger.warning("%s warm-up failed: %s", model, warm["error"])
    loaded = client.ps(model)
    digest = loaded.get("digest")
    rows = []
    for item in items:
        rows.append(answer_row(model, digest, item, client))
        logger.info("%s | %s | %s", model, item["qid"], rows[-1]["error"] or "ok")
    client.unload(model)
    errors = sum(1 for r in rows if r["error"])
    info = {
        "digest": digest,
        "size": loaded.get("size"),
        "size_vram": loaded.get("size_vram"),
        "think_param": "sent" if client.send_think else "omitted",
        "gpu": gpu_name(),
        "error_share": errors / len(rows) if rows else 0.0,
        "invalid": bool(rows) and errors / len(rows) > MAX_ERROR_SHARE,
    }
    if info["invalid"]:
        logger.error("%s: %d of %d rows have errors; run is invalid", model, errors, len(rows))
    return rows, info


def write_judge_sheet(run: Path, items: list[dict], rows: list[dict], models: list[str]) -> None:
    """Write the blind judge.csv and key.json."""
    rng = random.Random(SEED)
    labels = ["X", "Y"]
    shuffled = models[:]
    rng.shuffle(shuffled)
    key = dict(zip(labels, shuffled))
    label_of = {m: label for label, m in key.items()}
    by_qid = {i["qid"]: i for i in items}
    sheet = [r for r in rows if r["kind"] == "answerable" and not r["exact_refusal"] and not r["error"]]
    rng.shuffle(sheet)
    with (run / "judge.csv").open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["row_id", "qid", "system", "question", "answer", "cited_passages",
                         "supported", "note"])
        for n, r in enumerate(sheet, start=1):
            contexts = by_qid[r["qid"]]["contexts"]
            cited = "\n\n".join(f"[{i}] {contexts[i - 1]['text']}" for i in r["valid_citations"])
            writer.writerow([n, r["qid"], label_of[r["model"]], by_qid[r["qid"]]["question"],
                             r["text"], cited, "", ""])
    (run / "key.json").write_text(json.dumps(key, indent=2) + "\n")


def generate(run: Path, models: list[str], client: Ollama | None = None,
             golden_path: Path = GOLDEN_PATH) -> None:
    """Answer every frozen question with each model."""
    check_refusal_prompt()
    items = read_jsonl(run / "contexts.jsonl")
    _, golden_sha = load_golden(golden_path)
    if items and items[0]["golden_sha256"] != golden_sha:
        raise UsageError("golden.yaml changed after freeze; run freeze again")
    answers_path = run / "answers.jsonl"
    if answers_path.exists():
        done = {r["model"] for r in read_jsonl(answers_path)}
        clash = done & set(models)
        raise UsageError(f"{answers_path} already holds answers for {sorted(clash) or 'a run'}; use a new run folder")
    if client is None:
        url = os.environ.get("OLLAMA_URL")
        if not url:
            raise FatalError("OLLAMA_URL is not set")
        client = Ollama(url)

    sha, dirty = git_info()
    run_info = {
        "ollama_version": client.version(),
        "order": models,
        "models": {},
        "gpu": gpu_name(),
        "server_env": {k: os.environ.get(k) for k in SERVER_ENV_VARS},
        "server_log_checks": None,
        "git_sha": sha,
        "dirty": dirty,
        "started": datetime.now(timezone.utc).isoformat(),
    }
    all_rows: list[dict] = []
    for model in models:
        rows, info = run_model(model, items, client)
        all_rows.extend(rows)
        run_info["models"][model] = info
        write_jsonl(answers_path, all_rows)
    run_info["finished"] = datetime.now(timezone.utc).isoformat()
    (run / "run.json").write_text(json.dumps(run_info, indent=2) + "\n")
    write_judge_sheet(run, items, all_rows, models)



def p95(values: list[float]) -> float | None:
    """Nearest-rank 95th percentile."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1]


def read_judgements(run: Path) -> tuple[dict[str, str], dict[str, bool]]:
    """Load key.json and judge.csv; validate both."""
    key_path = run / "key.json"
    if not key_path.exists():
        raise UsageError("key.json is missing")
    key = json.loads(key_path.read_text())
    if set(key) != {"X", "Y"} or len(set(key.values())) != 2:
        raise UsageError("key.json must map X and Y to two models")
    with (run / "judge.csv").open(newline="") as fh:
        sheet = list(csv.DictReader(fh))
    empty = [r["row_id"] for r in sheet if not r["supported"].strip()]
    if empty:
        raise UsageError(f"judge.csv rows with empty supported: {', '.join(empty)}")
    bad = [r["row_id"] for r in sheet if r["supported"].strip().lower() not in ("y", "n")]
    if bad:
        raise UsageError(f"judge.csv rows with supported not y or n: {', '.join(bad)}")
    supported = {f"{key[r['system']]}|{r['qid']}": r["supported"].strip().lower() == "y"
                 for r in sheet}
    return key, supported


def metrics(rows: list[dict], supported: dict[str, bool], size_vram: int | None) -> dict:
    """Per-model metrics from answers and judgements."""
    answerable = [r for r in rows if r["kind"] == "answerable"]
    unanswerable = [r for r in rows if r["kind"] == "unanswerable"]
    called = [r for r in rows if r["n_contexts"] and not r["error"]]
    ttft = [r["ttft_s"] for r in called if r["ttft_s"] is not None]
    total = [r["total_s"] for r in called if r["total_s"] is not None]
    decode = [r["decode_tps"] for r in called if r["decode_tps"]]
    prefill = [r["prefill_tps"] for r in called if r["prefill_tps"]]
    return {
        "n_answerable": len(answerable),
        "n_unanswerable": len(unanswerable),
        "answers_with_valid_citation": sum(1 for r in answerable if r["valid_citations"]),
        "invalid_citations": sum(len(r["invalid_citations"]) for r in rows),
        "supported": sum(1 for r in answerable
                         if not r["exact_refusal"] and supported.get(f"{r['model']}|{r['qid']}")),
        "exact_refusals": sum(1 for r in unanswerable if r["exact_refusal"]),
        "false_refusals": sum(1 for r in answerable if r["exact_refusal"]),
        "think_leaks": sum(1 for r in rows if r["think_leak"]),
        "truncated": sum(1 for r in rows if r["truncated"]),
        "errors": sum(1 for r in rows if r["error"]),
        "ttft_p50": statistics.median(ttft) if ttft else None,
        "ttft_p95": p95(ttft),
        "total_p95": p95(total),
        "decode_tps_median": statistics.median(decode) if decode else None,
        "prefill_tps_median": statistics.median(prefill) if prefill else None,
        "size_vram_gib": size_vram / GIB if size_vram is not None else None,
    }


def gates(inc: dict, ch: dict) -> dict[str, bool]:
    """Evaluate gates G1-G6 for the challenger."""
    n, u = ch["n_answerable"], ch["n_unanswerable"]
    speed_known = None not in (inc["ttft_p95"], ch["ttft_p95"],
                               inc["decode_tps_median"], ch["decode_tps_median"])
    vram_known = None not in (inc["size_vram_gib"], ch["size_vram_gib"])
    return {
        "G1_thinking": ch["think_leaks"] == 0,
        "G2_refusal": (ch["exact_refusals"] >= math.ceil(0.8 * u)
                       and ch["exact_refusals"] >= inc["exact_refusals"]
                       and ch["false_refusals"] <= inc["false_refusals"]),
        "G3_citations": (ch["invalid_citations"] <= inc["invalid_citations"]
                         and ch["answers_with_valid_citation"] >= inc["answers_with_valid_citation"]),
        "G4_groundedness": (ch["supported"] >= math.ceil(0.8 * n)
                            and ch["supported"] >= inc["supported"] + max(2, math.ceil(0.1 * n))),
        "G5_vram": vram_known and ch["size_vram_gib"] - inc["size_vram_gib"] <= 1.0,
        "G6_speed": speed_known
                    and ch["ttft_p95"] <= 1.25 * inc["ttft_p95"]
                    and ch["decode_tps_median"] >= 0.8 * inc["decode_tps_median"],
    }


def invalid_reasons(run_info: dict, inc_name: str, inc: dict) -> list[str]:
    """Reasons that make the whole run INVALID."""
    reasons = []
    if inc["think_leaks"]:
        reasons.append(f"incumbent {inc_name} leaks thinking")
    models = run_info["models"]
    if len({m.get("gpu") for m in models.values()}) > 1:
        reasons.append("models ran on different GPUs")
    for name, info in models.items():
        if info.get("invalid"):
            reasons.append(f"{name}: more than 10% of rows have errors")
        if info.get("size_vram") == 0:
            reasons.append(f"{name}: ran on the CPU (size_vram is 0)")
    return reasons


def score(run: Path, experiments_path: Path = EXPERIMENTS_PATH) -> str:
    """Compute metrics and gates; return the verdict."""
    rows = read_jsonl(run / "answers.jsonl")
    run_info = json.loads((run / "run.json").read_text())
    key, supported = read_judgements(run)
    inc_name, ch_name = run_info["order"]
    if set(key.values()) != {inc_name, ch_name}:
        raise UsageError("key.json does not name both models in run.json")
    per_model = {
        name: metrics([r for r in rows if r["model"] == name], supported,
                      run_info["models"][name].get("size_vram"))
        for name in (inc_name, ch_name)
    }
    result = gates(per_model[inc_name], per_model[ch_name])
    reasons = invalid_reasons(run_info, inc_name, per_model[inc_name])
    if reasons:
        verdict = "INVALID"
    else:
        verdict = "SWITCH" if all(result.values()) else "KEEP"
    summary = {"incumbent": inc_name, "challenger": ch_name, "metrics": per_model,
               "gates": result, "invalid_reasons": reasons, "verdict": verdict}
    (run / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")

    print_table(per_model, result, verdict, reasons)
    contexts = read_jsonl(run / "contexts.jsonl")
    golden_sha = contexts[0]["golden_sha256"] if contexts else None
    sha, dirty = git_info()
    with experiments_path.open("a") as fh:
        for name, m in per_model.items():
            fh.write(json.dumps({
                "date": datetime.now(timezone.utc).date().isoformat(),
                "git_sha": sha, "dirty": dirty, "golden_sha256": golden_sha,
                "config": f"llm-ab:{name}", "host": socket.gethostname(),
                "gpu": run_info["models"][name].get("gpu"),
                **{k: m[k] for k in ("n_answerable", "n_unanswerable", "supported",
                                     "exact_refusals", "false_refusals", "invalid_citations",
                                     "answers_with_valid_citation", "think_leaks", "ttft_p50",
                                     "ttft_p95", "total_p95", "decode_tps_median",
                                     "size_vram_gib")},
                "verdict": verdict, "note": f"run {run.name}",
            }) + "\n")
    return verdict


def print_table(per_model: dict, result: dict, verdict: str, reasons: list[str]) -> None:
    """Print metrics, gates, and the verdict."""
    names = list(per_model)
    print(f"{'metric':28}" + "".join(f"{n:>16}" for n in names))
    for metric in per_model[names[0]]:
        cells = []
        for n in names:
            value = per_model[n][metric]
            cells.append(f"{value:>16.3f}" if isinstance(value, float) else f"{str(value):>16}")
        print(f"{metric:28}" + "".join(cells))
    print()
    for gate, passed in result.items():
        print(f"{gate:28}{'pass' if passed else 'FAIL':>16}")
    print(f"\nverdict: {verdict}")
    for reason in reasons:
        print(f"  invalid: {reason}")
    failed = [g for g, p in result.items() if not p]
    if verdict == "KEEP" and failed:
        print(f"  failed gates: {', '.join(failed)}")



def main(argv: list[str] | None = None) -> int:
    """CLI entry: freeze, generate, or score."""
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s", stream=sys.stderr)
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_freeze = sub.add_parser("freeze")
    p_freeze.add_argument("--out", type=Path)
    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--run", type=Path, required=True)
    p_gen.add_argument("--models", default=",".join(DEFAULT_MODELS))
    p_score = sub.add_parser("score")
    p_score.add_argument("--run", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        if args.cmd == "freeze":
            run_id = f"{datetime.now():%Y%m%d-%H%M}-{socket.gethostname().split('.')[0]}"
            out = freeze(args.out or RUNS_DIR / run_id)
            print(out)
        elif args.cmd == "generate":
            models = [m.strip() for m in args.models.split(",") if m.strip()]
            if len(models) != 2:
                raise UsageError("--models needs exactly two models: incumbent,challenger")
            generate(args.run, models)
        else:
            score(args.run)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except FatalError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
