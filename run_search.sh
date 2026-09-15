#!/usr/bin/env bash
#
# run_search.sh — prompt for a search term, trigger a search/download
# batch against the arXiv downloader API, print status-check commands,
# then block and poll until every queued download in this batch has
# actually finished (completed or failed), logging each as it lands.
#
# Only one search may run at a time per LOCK_FILE. A second invocation
# started while this one is still polling refuses to run rather than
# queuing a second batch or overlapping progress output.
#
# Usage:
#   ./run_search.sh                  # prompts for host/port/query interactively
#   ./run_search.sh "my query"       # skips the query prompt
#   API_BASE=http://127.0.0.1:3021 ./run_search.sh
#
set -euo pipefail

# --------------------------------------------------------------------------
# Config — override via env vars if your server runs elsewhere
# --------------------------------------------------------------------------
API_BASE="${API_BASE:-http://127.0.0.1:3021}"
DEFAULT_MAX_RESULTS=10
LOCK_FILE="${LOCK_FILE:-/tmp/arxiv_downloader_search.lock}"
LOG_FILE="${LOG_FILE:-./data/pdf/download_log.txt}"
POLL_INTERVAL="${POLL_INTERVAL:-5}"       # seconds between status checks
POLL_TIMEOUT="${POLL_TIMEOUT:-1800}"      # give up waiting after this many seconds

mkdir -p "$(dirname "$LOG_FILE")"

log() {
    # Timestamps every line to both stdout and the log file.
    echo "$(date '+%Y-%m-%d %H:%M:%S') $*" | tee -a "$LOG_FILE"
}

# --------------------------------------------------------------------------
# Dependency checks
# --------------------------------------------------------------------------
missing=()
command -v curl  >/dev/null 2>&1 || missing+=("curl")
command -v jq    >/dev/null 2>&1 || missing+=("jq")
command -v flock >/dev/null 2>&1 || missing+=("flock (util-linux)")

if [ "${#missing[@]}" -gt 0 ]; then
    echo "Missing required tool(s): ${missing[*]}" >&2
    echo "Install with: sudo apt-get install curl jq util-linux" >&2
    exit 1
fi

# --------------------------------------------------------------------------
# Single-run lock. Non-blocking: a second invocation fails immediately
# with a clear message instead of silently queuing or hanging.
# The lock is released automatically when this script exits for any
# reason (fd 9 closes), so no explicit cleanup/trap is needed.
# --------------------------------------------------------------------------
exec 9>>"$LOCK_FILE"
if ! flock -n 9; then
    HOLDER_PID=$(tr -d '\n' < "$LOCK_FILE" 2>/dev/null)
    HOLDER_PID="${HOLDER_PID:-unknown}"
    echo "A search is already running (lock held, pid: ${HOLDER_PID})." >&2
    echo "Wait for it to finish, or check ${LOG_FILE} for its progress." >&2
    exit 1
fi
# We now hold the lock — safe to overwrite the file's content with our PID.
# (Opening with >> above deliberately avoided truncating before the flock
# check, so a losing process never wipes the winner's PID.)
: > "$LOCK_FILE"
echo "$$" > "$LOCK_FILE"

# --------------------------------------------------------------------------
# Confirm the API is reachable before asking the user anything
# --------------------------------------------------------------------------
if ! curl -fsS "${API_BASE}/health" >/dev/null 2>&1; then
    echo "Could not reach ${API_BASE}/health — is the server running?" >&2
    echo "Start it with: uv run uvicorn api_main:app --port <port> --reload" >&2
    exit 1
fi

# --------------------------------------------------------------------------
# Get the search term (arg1 if given, otherwise prompt)
# --------------------------------------------------------------------------
if [ "${1:-}" != "" ]; then
    QUERY="$1"
else
    read -r -p "Search term: " QUERY
fi

if [ -z "${QUERY// }" ]; then
    echo "Search term cannot be empty." >&2
    exit 1
fi

read -r -p "Max results [${DEFAULT_MAX_RESULTS}]: " MAX_RESULTS
MAX_RESULTS="${MAX_RESULTS:-$DEFAULT_MAX_RESULTS}"

if ! [[ "$MAX_RESULTS" =~ ^[0-9]+$ ]]; then
    echo "Max results must be a positive integer, got: '$MAX_RESULTS'" >&2
    exit 1
fi

# --------------------------------------------------------------------------
# Fire the request
# --------------------------------------------------------------------------
echo
log "Searching for '${QUERY}' (max_results=${MAX_RESULTS})..."

BODY=$(jq -n --arg q "$QUERY" --argjson n "$MAX_RESULTS" '{query: $q, max_results: $n}')

RESPONSE=$(curl -sS -w "\n%{http_code}" -X POST "${API_BASE}/search/download" \
    -H "Content-Type: application/json" \
    -d "$BODY")

HTTP_CODE=$(echo "$RESPONSE" | tail -n1)
JSON_BODY=$(echo "$RESPONSE" | sed '$d')

if [ "$HTTP_CODE" != "202" ]; then
    echo "Request failed (HTTP ${HTTP_CODE}):" >&2
    echo "$JSON_BODY" | jq . >&2 2>/dev/null || echo "$JSON_BODY" >&2
    exit 1
fi

TASK_COUNT=$(echo "$JSON_BODY" | jq 'length')
log "Queued ${TASK_COUNT} download(s)."
echo

# --------------------------------------------------------------------------
# Print per-task status-check commands (useful from another terminal
# while this one blocks below)
# --------------------------------------------------------------------------
echo "Check individual status with:"
echo "$JSON_BODY" | jq -r '.[] | "  curl \(env.API_BASE // "'"${API_BASE}"'")/status/\(.task_id)   # \(.title // .arxiv_id)"'
echo

TASK_IDS_STR=$(echo "$JSON_BODY" | jq -r '[.[].task_id] | join(" ")')
echo "Or check all of them in one shot:"
echo "  for id in ${TASK_IDS_STR}; do curl -sS ${API_BASE}/status/\$id | jq; done"
echo

# --------------------------------------------------------------------------
# Build task_id -> title lookup, then poll until every task in this
# batch is completed or failed. This is what makes the run "finished"
# for lock-release purposes — queuing alone is not enough.
# --------------------------------------------------------------------------
declare -A TASK_TITLE
while IFS=$'\t' read -r id title; do
    TASK_TITLE["$id"]="$title"
done < <(echo "$JSON_BODY" | jq -r '.[] | [.task_id, (.title // .arxiv_id)] | @tsv')

mapfile -t PENDING < <(echo "$JSON_BODY" | jq -r '.[].task_id')

log "Waiting for ${#PENDING[@]} download(s) to finish (polling every ${POLL_INTERVAL}s)..."

COMPLETED=0
FAILED=0
ELAPSED=0

while [ "${#PENDING[@]}" -gt 0 ]; do
    if [ "$ELAPSED" -ge "$POLL_TIMEOUT" ]; then
        log "Timed out after ${POLL_TIMEOUT}s waiting on ${#PENDING[@]} download(s): ${PENDING[*]}"
        log "They may still finish server-side; check status manually with the commands above."
        break
    fi

    sleep "$POLL_INTERVAL"
    ELAPSED=$((ELAPSED + POLL_INTERVAL))

    STILL_PENDING=()
    for id in "${PENDING[@]}"; do
        STATUS=$(curl -sS "${API_BASE}/status/${id}" 2>/dev/null | jq -r '.status // "unknown"')
        case "$STATUS" in
            completed)
                log "Downloaded: ${TASK_TITLE[$id]:-$id}"
                COMPLETED=$((COMPLETED + 1))
                ;;
            failed)
                ERR=$(curl -sS "${API_BASE}/status/${id}" 2>/dev/null | jq -r '.error // "unknown error"')
                log "FAILED: ${TASK_TITLE[$id]:-$id} — ${ERR}"
                FAILED=$((FAILED + 1))
                ;;
            *)
                STILL_PENDING+=("$id")
                ;;
        esac
    done
    PENDING=("${STILL_PENDING[@]+"${STILL_PENDING[@]}"}")
done

echo
log "All downloads finished: ${COMPLETED} completed, ${FAILED} failed."
log "Run the same search again to fetch the next batch (results $((MAX_RESULTS + 1))+)."
log "Reset paging for this query with: curl -sS -X POST '${API_BASE}/search/reset?query=$(printf '%s' "$QUERY" | jq -sRr @uri)'"
