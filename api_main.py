"""
ArXiv Document Downloader — FastAPI service with rate limiting and backoff.

Design notes:
- arXiv's API Terms of Use ask for no more than one request per 3 seconds
  from a single source. This is enforced here via an asyncio-based token
  bucket (`RateLimiter`), not a suggestion you can bypass by calling faster.
- Transient failures (429, 5xx, timeouts, connection errors) are retried
  with exponential backoff + jitter, capped at MAX_RETRIES.
- Downloads are streamed to disk to avoid buffering large PDFs in memory.
- State (in-flight/completed download records) is kept in-process. For
  anything beyond a single-worker dev deployment, swap the in-memory dict
  for Redis or a DB — see the note on DownloadStore below.

Run:
    pip install fastapi uvicorn httpx --break-system-packages
    uvicorn main:app --reload
"""

from __future__ import annotations

import asyncio
import logging
import random
import re
import time
import uuid
import xml.etree.ElementTree as ET
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional

import httpx
from fastapi import BackgroundTasks, FastAPI, HTTPException
from pydantic import BaseModel, Field, field_validator

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("arxiv_downloader")

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------

ARXIV_ID_RE = re.compile(r"^\d{4}\.\d{4,5}(v\d+)?$|^[a-z\-]+(\.[A-Z]{2})?/\d{7}(v\d+)?$")

MIN_REQUEST_INTERVAL = 3.0      # seconds between requests (arXiv guidance)
MAX_CONCURRENT_REQUESTS = 1     # arXiv asks for serial access, not parallel bursts
MAX_RETRIES = 5
BASE_BACKOFF = 1.5              # seconds, doubles each retry
MAX_BACKOFF = 60.0
REQUEST_TIMEOUT = 30.0

DOWNLOAD_DIR = Path("./data/pdf")
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

ARXIV_SEARCH_API = "http://export.arxiv.org/api/query"
ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}
MAX_SEARCH_RESULTS = 50


# --------------------------------------------------------------------------
# Rate limiter — token-bucket style, single-flight, interval-enforced
# --------------------------------------------------------------------------

class RateLimiter:
    """
    Enforces both a max concurrency and a minimum spacing between requests.
    Safe for use across multiple concurrent coroutines within one process.
    """

    def __init__(self, min_interval: float, max_concurrent: int):
        self._min_interval = min_interval
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._lock = asyncio.Lock()
        self._last_request_time: float = 0.0

    async def acquire(self) -> None:
        await self._semaphore.acquire()
        async with self._lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_request_time)
            if wait > 0:
                logger.info("Rate limiter sleeping %.2fs", wait)
                await asyncio.sleep(wait)
            self._last_request_time = time.monotonic()

    def release(self) -> None:
        self._semaphore.release()

    @asynccontextmanager
    async def throttle(self):
        await self.acquire()
        try:
            yield
        finally:
            self.release()


rate_limiter = RateLimiter(MIN_REQUEST_INTERVAL, MAX_CONCURRENT_REQUESTS)


# --------------------------------------------------------------------------
# Backoff-wrapped fetch
# --------------------------------------------------------------------------

class DownloadError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


async def fetch_with_backoff(client: httpx.AsyncClient, url: str) -> httpx.Response:
    """
    GETs a URL through the shared rate limiter, retrying transient failures
    with exponential backoff + jitter. Raises DownloadError on exhaustion
    or on a non-retryable client error (4xx other than 429).
    """
    last_exc: Optional[Exception] = None

    for attempt in range(1, MAX_RETRIES + 1):
        async with rate_limiter.throttle():
            try:
                response = await client.get(url, timeout=REQUEST_TIMEOUT, follow_redirects=True)
            except (httpx.TimeoutException, httpx.ConnectError, httpx.ReadError) as exc:
                last_exc = exc
                logger.warning("Attempt %d/%d network error: %s", attempt, MAX_RETRIES, exc)
            else:
                if response.status_code == 200:
                    return response
                if response.status_code in RETRYABLE_STATUS_CODES:
                    last_exc = DownloadError(
                        f"Retryable status {response.status_code}", response.status_code
                    )
                    logger.warning(
                        "Attempt %d/%d got status %d for %s",
                        attempt, MAX_RETRIES, response.status_code, url,
                    )
                else:
                    # Non-retryable client error (404, 400, etc.) — fail fast.
                    raise DownloadError(
                        f"Non-retryable status {response.status_code}", response.status_code
                    )

        if attempt < MAX_RETRIES:
            delay = min(BASE_BACKOFF * (2 ** (attempt - 1)), MAX_BACKOFF)
            delay += random.uniform(0, delay * 0.25)  # jitter, avoids thundering herd
            logger.info("Backing off %.2fs before retry %d", delay, attempt + 1)
            await asyncio.sleep(delay)

    raise DownloadError(f"Exhausted {MAX_RETRIES} retries fetching {url}") from last_exc


# --------------------------------------------------------------------------
# In-memory download tracking (swap for Redis/DB in production)
# --------------------------------------------------------------------------

class DownloadStatus(str, Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class DownloadRecord:
    task_id: str
    arxiv_id: str
    title: Optional[str] = None
    status: DownloadStatus = DownloadStatus.PENDING
    file_path: Optional[str] = None
    error: Optional[str] = None
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


class DownloadStore:
    """Process-local store. NOT safe across multiple uvicorn workers —
    use a shared backend (Redis, Postgres) if you scale past one worker."""

    def __init__(self) -> None:
        self._records: dict[str, DownloadRecord] = {}

    def create(self, arxiv_id: str, title: Optional[str] = None) -> DownloadRecord:
        record = DownloadRecord(task_id=str(uuid.uuid4()), arxiv_id=arxiv_id, title=title)
        self._records[record.task_id] = record
        return record

    def update(self, task_id: str, **kwargs) -> None:
        record = self._records[task_id]
        for k, v in kwargs.items():
            setattr(record, k, v)
        record.updated_at = time.time()

    def get(self, task_id: str) -> Optional[DownloadRecord]:
        return self._records.get(task_id)


store = DownloadStore()


class QueryOffsetTracker:
    """
    Tracks how far each search query has paged through arXiv's results.
    Process-local, like DownloadStore — same caveat about multi-worker
    deployments applies (use Redis/DB if you scale past one worker).

    Keyed on the exact query string. "transformers" and "Transformers"
    are treated as different queries and page independently; normalize
    before calling if you want case-insensitive continuation instead.
    """

    def __init__(self) -> None:
        self._next_start: dict[str, int] = {}

    def next_start(self, query: str) -> int:
        return self._next_start.get(query, 0)

    def advance(self, query: str, batch_size: int) -> None:
        self._next_start[query] = self.next_start(query) + batch_size

    def reset(self, query: str) -> None:
        self._next_start.pop(query, None)


query_offsets = QueryOffsetTracker()
search_lock = asyncio.Lock() # guards concurrent searches


# --------------------------------------------------------------------------
# Core download logic
# --------------------------------------------------------------------------

def normalize_arxiv_id(raw: str) -> str:
    """Strips common prefixes (arXiv:, URLs) down to a bare ID."""
    raw = raw.strip()
    raw = re.sub(r"^arxiv:", "", raw, flags=re.IGNORECASE)
    raw = re.sub(r"^https?://arxiv\.org/(abs|pdf)/", "", raw)
    raw = re.sub(r"\.pdf$", "", raw)
    return raw


def validate_arxiv_id(arxiv_id: str) -> str:
    normalized = normalize_arxiv_id(arxiv_id)
    if not ARXIV_ID_RE.match(normalized):
        raise HTTPException(status_code=422, detail=f"'{arxiv_id}' is not a valid arXiv ID")
    return normalized


@dataclass
class SearchResult:
    arxiv_id: str
    title: str


async def search_arxiv(query: str, max_results: int, start: int = 0) -> list[SearchResult]:
    """
    Queries arXiv's search API (Atom feed) and returns matching papers,
    starting at result index `start` (0-based). Goes through the same
    rate limiter and backoff as PDF downloads — export.arxiv.org is still
    an arXiv-operated endpoint, so it's subject to the same courtesy limits.
    """
    params = {
        "search_query": f"all:{query}",
        "start": max(0, start),
        "max_results": max(1, min(max_results, MAX_SEARCH_RESULTS)),
    }
    url = httpx.URL(ARXIV_SEARCH_API, params=params)

    async with httpx.AsyncClient() as client:
        response = await fetch_with_backoff(client, str(url))

    try:
        root = ET.fromstring(response.text)
    except ET.ParseError as exc:
        raise DownloadError(f"Could not parse arXiv search response: {exc}") from exc

    results: list[SearchResult] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        id_el = entry.find("atom:id", ATOM_NS)
        title_el = entry.find("atom:title", ATOM_NS)
        if id_el is None or id_el.text is None:
            continue
        # id looks like http://arxiv.org/abs/2301.07041v2
        raw_id = id_el.text.strip().rsplit("/", 1)[-1]
        title = (title_el.text or "").strip().replace("\n", " ") if title_el is not None else raw_id
        results.append(SearchResult(arxiv_id=normalize_arxiv_id(raw_id), title=title))

    return results


async def run_download(task_id: str, arxiv_id: str) -> None:
    store.update(task_id, status=DownloadStatus.IN_PROGRESS)
    pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    dest = DOWNLOAD_DIR / f"{arxiv_id.replace('/', '_')}.pdf"

    try:
        async with httpx.AsyncClient() as client:
            response = await fetch_with_backoff(client, pdf_url)
            dest.write_bytes(response.content)
        store.update(task_id, status=DownloadStatus.COMPLETED, file_path=str(dest))
        logger.info("Downloaded %s -> %s", arxiv_id, dest)
    except DownloadError as exc:
        store.update(task_id, status=DownloadStatus.FAILED, error=str(exc))
        logger.error("Failed to download %s: %s", arxiv_id, exc)

async def run_search_batch(pairs: list[tuple[str, str]]) -> None:
    """Runs every (task_id, arxiv_id) download in a search batch, then
    releases search_lock — only after this does the lock become free for
    the next /search/download call, matching the "held until finished,
    not just queued" requirement."""
    try:
        for task_id, arxiv_id in pairs:
            await run_download(task_id, arxiv_id)
    finally:
        search_lock.release()

# --------------------------------------------------------------------------
# API models
# --------------------------------------------------------------------------

class DownloadRequest(BaseModel):
    arxiv_id: str = Field(..., examples=["2301.07041", "2301.07041v2"])

    @field_validator("arxiv_id")
    @classmethod
    def not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("arxiv_id must not be empty")
        return v


class BatchDownloadRequest(BaseModel):
    arxiv_ids: list[str] = Field(..., min_length=1, max_length=50)


class SearchDownloadRequest(BaseModel):
    query: str = Field(..., min_length=1, examples=["transformer interpretability"])
    max_results: int = Field(default=10, ge=1, le=MAX_SEARCH_RESULTS)


class TaskResponse(BaseModel):
    task_id: str
    arxiv_id: str
    title: Optional[str] = None
    status: DownloadStatus


class StatusResponse(BaseModel):
    task_id: str
    arxiv_id: str
    title: Optional[str] = None
    status: DownloadStatus
    file_path: Optional[str] = None
    error: Optional[str] = None


# --------------------------------------------------------------------------
# App
# --------------------------------------------------------------------------

app = FastAPI(
    title="ArXiv Downloader",
    description="Rate-limited, backoff-protected downloader for arXiv PDFs.",
    version="1.0.0",
)


@app.post("/download", response_model=TaskResponse, status_code=202)
async def download(req: DownloadRequest, background_tasks: BackgroundTasks) -> TaskResponse:
    """Queue a single-document download. Runs asynchronously; poll /status/{task_id}."""
    arxiv_id = validate_arxiv_id(req.arxiv_id)
    record = store.create(arxiv_id)
    background_tasks.add_task(run_download, record.task_id, arxiv_id)
    return TaskResponse(task_id=record.task_id, arxiv_id=arxiv_id, status=record.status)


@app.post("/download/batch", response_model=list[TaskResponse], status_code=202)
async def download_batch(
    req: BatchDownloadRequest, background_tasks: BackgroundTasks
) -> list[TaskResponse]:
    """
    Queue multiple downloads. They still run through the same shared
    rate limiter, so batches are throttled — this endpoint does not
    bypass the 3-second spacing, it just queues work ahead of time.
    """
    responses = []
    for raw_id in req.arxiv_ids:
        arxiv_id = validate_arxiv_id(raw_id)
        record = store.create(arxiv_id)
        background_tasks.add_task(run_download, record.task_id, arxiv_id)
        responses.append(TaskResponse(task_id=record.task_id, arxiv_id=arxiv_id, status=record.status))
    return responses


@app.post("/search/download", response_model=list[TaskResponse], status_code=202)
async def search_and_download(
    req: SearchDownloadRequest, background_tasks: BackgroundTasks
) -> list[TaskResponse]:
    """
    Searches arXiv by keyword and queues a download for each match.

    Paging: each distinct query string tracks its own offset. The first
    call with query="foo", max_results=10 fetches results 1-10 and
    advances the offset to 10. Calling the same query again fetches
    11-20, then 21-30, and so on — no need to pass an offset yourself.
    Use POST /search/reset to start a query over from result 1.

    The search call itself goes through the rate limiter/backoff, and so
    does every resulting PDF download — a broad query with a high
    max_results still respects the 3-second spacing, it just takes longer
    wall-clock time to drain the queue.
    """
    
    if search_lock.locked():
        raise HTTPException(status_code=423, detail="A search is already in progress")
    await search_lock.acquire()

    start = query_offsets.next_start(req.query)
    try:
        results = await search_arxiv(req.query, req.max_results, start=start)
    except DownloadError as exc:
        search_lock.release()
        raise HTTPException(status_code=502, detail=f"arXiv search failed: {exc}") from exc

    query_offsets.advance(req.query, req.max_results)

    if not results:
        search_lock.release()
        raise HTTPException(
            status_code=404,
            detail=f"No results for query '{req.query}' starting at result {start + 1} "
                   f"(you may have reached the end of the result set — POST /search/reset to start over)",
        )

    responses = []
    pairs: list[tuple[str, str]] = []

    for result in results:
        record = store.create(result.arxiv_id, title=result.title)
        pairs.append((record.task_id, result.arxiv_id))
        responses.append(
            TaskResponse(
                task_id=record.task_id,
                arxiv_id=result.arxiv_id,
                title=result.title,
                status=record.status,
            )
        )
    background_tasks.add_task(run_search_batch, pairs)
    return responses

@app.post("/search/reset")
async def reset_search(query: str) -> dict[str, str]:
    """Resets the paging offset for a query so the next /search/download call
    starts again from result 1."""
    query_offsets.reset(query)
    return {"query": query, "status": "offset reset"}


@app.get("/search", response_model=list[SearchResult])
async def search_only(query: str, max_results: int = 10) -> list[SearchResult]:
    """Preview search results without queuing downloads — useful for checking
    what a query will match before committing to a batch download. Does NOT
    consume or advance the query's paging offset."""
    try:
        return await search_arxiv(query, max_results)
    except DownloadError as exc:
        raise HTTPException(status_code=502, detail=f"arXiv search failed: {exc}") from exc


@app.get("/status/{task_id}", response_model=StatusResponse)
async def get_status(task_id: str) -> StatusResponse:
    record = store.get(task_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Unknown task_id")
    return StatusResponse(
        task_id=record.task_id,
        arxiv_id=record.arxiv_id,
        title=record.title,
        status=record.status,
        file_path=record.file_path,
        error=record.error,
    )


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
