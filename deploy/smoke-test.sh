#!/usr/bin/env bash
# Smoke test a running deployment through the web front end:
#   BASE_URL=http://localhost:8080 API_URL=http://localhost:8000 deploy/smoke-test.sh
# Registers a user, uploads the demo clip, waits for processing, checks the transcript,
# makes a card, reviews it and exports CSV. API_URL (optional) checks /readyz directly.
set -euo pipefail

BASE_URL=${BASE_URL:-http://localhost:8080}
API="$BASE_URL/api/v1"
CLIP=${CLIP:-$(dirname "$0")/../backend/app/resources/demo/hotpot-night.mp4}
TIMEOUT_S=${TIMEOUT_S:-240}
EMAIL="smoke-$(date +%s)-$RANDOM@example.com"
PASSWORD="smoke-$(openssl rand -hex 8)"

json() { python3 -c "import json,sys; d=json.load(sys.stdin); print(eval(sys.argv[1], {}, {'d': d}))" "$1"; }
step() { printf '\n== %s\n' "$*"; }

if [[ -n "${API_URL:-}" ]]; then
  step "readiness"
  curl -fsS "$API_URL/readyz"
fi

step "web app is served"
curl -fsS "$BASE_URL/" | grep -q '<div id="root">'

step "internal endpoints are not public"
code=$(curl -s -o /dev/null -w '%{http_code}' "$API/internal/queue")
[[ "$code" == 404 ]] || { echo "expected 404, got $code"; exit 1; }

step "register"
TOKEN=$(curl -fsS "$API/auth/register" -H 'content-type: application/json' \
  -d "{\"email\":\"$EMAIL\",\"password\":\"$PASSWORD\"}" | json 'd["access_token"]')
AUTH=(-H "authorization: Bearer $TOKEN")

step "upload"
CLIP_ID=$(curl -fsS "$API/clips" "${AUTH[@]}" -F "file=@$CLIP;type=video/mp4" -F title=smoke \
  | json 'd["clip"]["id"]')
echo "clip $CLIP_ID"

step "processing"
deadline=$((SECONDS + TIMEOUT_S))
while :; do
  status=$(curl -fsS "$API/clips/$CLIP_ID" "${AUTH[@]}" | json 'd["status"] + " " + d["stage"]')
  echo "  $status"
  [[ "$status" == done* ]] && break
  [[ "$status" == failed* ]] && { curl -fsS "$API/clips/$CLIP_ID" "${AUTH[@]}"; exit 1; }
  (( SECONDS < deadline )) || { echo "timed out"; exit 1; }
  sleep 3
done

step "transcript"
TRANSCRIPT=$(curl -fsS "$API/clips/$CLIP_ID/transcript" "${AUTH[@]}")
echo "$TRANSCRIPT" | json '"\n".join(s["display_text"] for s in d["segments"])'
SEGMENT=$(echo "$TRANSCRIPT" | json 'd["segments"][0]["id"]')
TOKEN_IDX=$(echo "$TRANSCRIPT" | json '[t["idx"] for t in d["segments"][0]["tokens"] if t["is_word"]][0]')

step "media is reachable through its presigned URL"
MEDIA=$(curl -fsS "$API/clips/$CLIP_ID" "${AUTH[@]}" | json 'd["media_url"]')
curl -fsS -o /dev/null -r 0-1023 "$MEDIA"

step "card, review, export"
CARD=$(curl -fsS "$API/cards" "${AUTH[@]}" -H 'content-type: application/json' \
  -d "{\"segment_id\":\"$SEGMENT\",\"token_idx\":$TOKEN_IDX}" | json 'd["id"]')
curl -fsS "$API/reviews/due" "${AUTH[@]}" | json 'd["due_count"]'
curl -fsS "$API/reviews/$CARD" "${AUTH[@]}" -H 'content-type: application/json' -d '{"rating":"good"}' \
  | json 'd["next_due"]'
curl -fsS "$API/export/csv" "${AUTH[@]}" | head -2

step "explanation"
curl -fsS -X POST "$API/sentences/$SEGMENT/explain" "${AUTH[@]}" | json 'd["grounded"], d["model"]'

printf '\nSmoke test passed.\n'
