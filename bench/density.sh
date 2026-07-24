#!/usr/bin/env bash
# Stasis density baseline: launch N real black-box agents (claude -p) pointed at
# the mock slow-LLM, sample total RSS while they all block on the "thinking"
# window. This is the UNFROZEN "before" number — every waiting agent pins RAM.
# The "after" (Stasis-frozen) run reuses the same launcher on a KVM host once the
# snapshot engine exists.
set -u
N="${1:-100}"
DELAY="${LLM_DELAY:-600}"
MOCK_PORT="${MOCK_PORT:-9922}"
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="${HERE}/results"
mkdir -p "$OUT"

echo "[density] starting mock-llm (delay=${DELAY}s)"
LLM_DELAY="$DELAY" MOCK_PORT="$MOCK_PORT" python3 "$HERE/mock_llm.py" >"$OUT/mock.log" 2>&1 &
MOCK_PID=$!
sleep 1

echo "[density] launching $N agents against mock"
PIDS=()
for i in $(seq 1 "$N"); do
  ANTHROPIC_BASE_URL="http://127.0.0.1:${MOCK_PORT}" \
    claude -p "reply STASIS-OK" </dev/null >/dev/null 2>&1 &
  PIDS+=($!)
done

echo "[density] agents launched; sampling total RSS for 30s"
python3 "$HERE/rss_sample.py" "${PIDS[@]}" | tee "$OUT/density_${N}.txt"

echo "[density] cleanup"
kill "${PIDS[@]}" "$MOCK_PID" 2>/dev/null
# straggler sweep: claude spawns node grandchildren that can orphan and pin RAM
# (~1.1 GB each). Kill anything still pointed at our mock port, then confirm.
pkill -f "127.0.0.1:${MOCK_PORT}" 2>/dev/null
pkill -f "MOCK_PORT=${MOCK_PORT}.*mock_llm" 2>/dev/null
wait 2>/dev/null
sleep 1
STRAY=$(pgrep -f "127.0.0.1:${MOCK_PORT}|mock_llm.py" | wc -l | tr -d ' ')
echo "[density] done -> $OUT/density_${N}.txt (stray procs remaining: $STRAY)"
[ "$STRAY" -gt 0 ] && echo "[density] WARNING: $STRAY stray procs — run: pkill -f 127.0.0.1:${MOCK_PORT}"
