#!/usr/bin/env bash
#
# scripts/e2e.sh — end-to-end verification of the whole stack.
#
# Boots the compose stack (if needed), drives a real generation flow over HTTP, and asserts the
# system's guarantees against live services: health, generation through the queue, multi-tenant
# SSR serving the generated content, the signed-webhook loop, and permanent-error -> DLQ -> replay.
#
# It talks to the services through the `pipeline` container (Python) and checks datastores through
# `mongosh`/`psql`, so the ONLY host dependency is Docker — no curl/jq needed. Every assertion is
# scoped to a unique per-run tenant prefix, so leftover data from earlier runs can't skew results.
#
#   ./scripts/e2e.sh                 # build if needed, run, tear down
#   E2E_KEEP_UP=1 ./scripts/e2e.sh   # leave the stack running afterwards (for poking around)
#   E2E_BUILD=0   ./scripts/e2e.sh   # skip the image build (stack already built)
#   E2E_TENANTS=12 ./scripts/e2e.sh  # more tenants
#
# Note: this run uses MOCK_FAIL_RATE=0 for determinism. The transient-retry/backoff behaviour is a
# separate manual demo — set MOCK_FAIL_RATE in .env, recreate `pipeline`, and watch /queue/stats
# and /dlq (see README).

set -uo pipefail
cd "$(dirname "$0")/.." || exit 2

DC="docker compose"
N="${E2E_TENANTS:-6}"
BUILD="${E2E_BUILD:-1}"
KEEP_UP="${E2E_KEEP_UP:-0}"
RUN_ID="e2e-$(date +%s)"

PASS=0
FAIL=0
OUT="$(mktemp)"

ok()  { echo "  ✓ $1"; PASS=$((PASS + 1)); }
bad() { echo "  ✗ $1"; FAIL=$((FAIL + 1)); }
hdr() { echo; echo "▶ $1"; }

# Assert a command succeeds; on failure, show its output indented.
expect() { local desc="$1"; shift
  if "$@" >"$OUT" 2>&1; then ok "$desc"; else bad "$desc"; sed 's/^/      /' "$OUT"; fi
}
# Assert two values are equal.
expect_eq() { # desc expected got
  if [ "$2" = "$3" ]; then ok "$1 ($3)"; else bad "$1 (expected $2, got $3)"; fi
}

teardown() {
  if [ "$KEEP_UP" = "1" ]; then
    echo; echo "E2E_KEEP_UP=1 — leaving the stack running (docker compose down to stop)."
  else
    echo; echo "Tearing down…"; $DC down -v >/dev/null 2>&1
  fi
  rm -f "$OUT"
}
trap teardown EXIT INT TERM

# ── HTTP + datastore helpers (run inside the compose network) ─────────────────
api() { # method path [json-body] — prints response body, non-2xx exits non-zero
  $DC exec -T pipeline python - "$@" <<'PY'
import sys, urllib.request
m, p = sys.argv[1], sys.argv[2]
b = sys.argv[3].encode() if len(sys.argv) > 3 and sys.argv[3] else None
req = urllib.request.Request("http://localhost:8000" + p, data=b, method=m,
                             headers={"Content-Type": "application/json"})
sys.stdout.write(urllib.request.urlopen(req, timeout=20).read().decode())
PY
}
pg()    { $DC exec -T postgres psql -U factory -tAc "$1" | tr -d '[:space:]'; }
mongo() { $DC exec -T mongo mongosh -u root -p root --quiet --eval "$1" | tr -d '[:space:]'; }

assert_health() {
  $DC exec -T pipeline python - <<'PY'
import urllib.request, json, sys
d = json.loads(urllib.request.urlopen("http://localhost:8000/healthz", timeout=10).read())
sys.exit(0 if d.get("status") == "ok" else 1)
PY
}

# Wait until `cmd` succeeds, up to `tries` × 2s.
wait_for() { local tries="$1"; shift
  for ((i = 0; i < tries; i++)); do "$@" >/dev/null 2>&1 && return 0; sleep 2; done
  return 1
}

# ── 0. bring the stack up ─────────────────────────────────────────────────────
hdr "Starting stack (RUN_ID=$RUN_ID, tenants=$N)"
[ -f .env ] || cp .env.example .env
build_flag=""; [ "$BUILD" = "1" ] && build_flag="--build"
if ! $DC up -d $build_flag >"$OUT" 2>&1; then
  echo "  ✗ docker compose up failed"; sed 's/^/      /' "$OUT"; exit 1
fi
if wait_for 45 assert_health; then ok "stack healthy (redis + postgres + mongo)"
else bad "stack did not become healthy"; api GET /healthz 2>&1 | sed 's/^/      /'; exit 1; fi

# ── 1. create tenants + enqueue generation through the pipeline ───────────────
hdr "Generating content through the pipeline"
if $DC exec -T pipeline python - "$RUN_ID" "$N" >"$OUT" 2>&1 <<'PY'; then
import sys, json, urllib.request
run, N = sys.argv[1], int(sys.argv[2])
def call(m, p, b=None):
    data = json.dumps(b).encode() if b is not None else None
    req = urllib.request.Request("http://localhost:8000" + p, data=data, method=m,
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=20).read().decode())
templates = ["standard", "landing", "article"]
verticals = [("ecommerce", ["shop", "product"]), ("local-services", ["plumbing", "service"]),
             ("education", ["course", "learn"]), ("small-business", ["studio", "local"]),
             ("generic", ["about"])]
tasks = []
for i in range(N):
    tid = f"{run}-t{i}"; ct, kw = verticals[i % len(verticals)]
    call("POST", "/admin/tenants",
         {"id": tid, "display_name": f"E2E Tenant {i}", "domain": f"{tid}.example",
          "template": templates[i % 3]})
    tasks.append({"tenant": tid, "task": "seo-article", "slug": "home",
                  # RUN_ID in the title so the rendered page is uniquely identifiable.
                  "input": {"title": f"{tid} {ct} home page", "keywords": kw},
                  "callback_url": "http://pipeline:8000/hooks/demo"})
r = call("POST", "/tasks/bulk", {"tasks": tasks})
print(f"created {N} tenants, enqueued {r['enqueued']} tasks")
PY
  ok "$(cat "$OUT")"
else
  bad "tenant/task setup failed"; sed 's/^/      /' "$OUT"; exit 1
fi

# ── 2. workers drain the queue; all our tasks complete ───────────────────────
all_completed() { [ "$(pg "SELECT count(*) FROM tasks WHERE tenant LIKE '${RUN_ID}-t%' AND status='completed';")" = "$N" ]; }
if wait_for 40 all_completed; then ok "all $N tasks reached 'completed'"
else bad "tasks did not all complete"; api GET /queue/stats 2>&1 | sed 's/^/      /'; fi
expect_eq "no tasks failed for this run" "0" \
  "$(pg "SELECT count(*) FROM tasks WHERE tenant LIKE '${RUN_ID}-t%' AND status='failed';")"

# ── 3. content landed in the read-only store ─────────────────────────────────
hdr "Verifying content store + multi-tenant frontend"
expect_eq "one content doc per tenant in Mongo" "$N" \
  "$(mongo "db.getSiblingDB('factory').content.countDocuments({tenant:{\$regex:'^${RUN_ID}-t'}})")"

# ── 4. the frontend serves the generated content ─────────────────────────────
web_demo_lists_tenants() {
  $DC exec -T pipeline python - "$RUN_ID" <<'PY'
import sys, urllib.request
run = sys.argv[1]
html = urllib.request.urlopen("http://web:3000/demo", timeout=20).read().decode()
sys.exit(0 if run in html else 1)
PY
}
web_serves_tenant_page() {
  $DC exec -T pipeline python - "$RUN_ID" <<'PY'
import sys, urllib.request
run = sys.argv[1]
html = urllib.request.urlopen(f"http://web:3000/?tenant={run}-t0.example", timeout=20).read().decode()
# The generated content title embeds the tenant id; it must appear in the SSR'd page.
sys.exit(0 if f"{run}-t0" in html else 1)
PY
}
expect "demo index lists this run's tenants" web_demo_lists_tenants
expect "tenant home page renders generated content (one indexed read)" web_serves_tenant_page

# ── 5. signed webhook delivered + verified ───────────────────────────────────
hdr "Verifying signed webhooks + dead-letter queue"
expect_eq "signed webhook delivered for every task" "$N" \
  "$(pg "SELECT count(*) FROM webhook_deliveries d JOIN tasks t ON t.id=d.task_id WHERE t.tenant LIKE '${RUN_ID}-t%' AND d.outcome='delivered';")"

# ── 6. permanent error → DLQ → replay ────────────────────────────────────────
dlq_flow() {
  $DC exec -T pipeline python - "$RUN_ID" <<'PY'
import sys, json, time, urllib.request
run = sys.argv[1]
def call(m, p, b=None):
    data = json.dumps(b).encode() if b is not None else None
    req = urllib.request.Request("http://localhost:8000" + p, data=data, method=m,
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=20).read().decode())
# A task for a tenant that was never created is a permanent error.
tid = call("POST", "/tasks", {"tenant": f"{run}-ghost", "task": "seo-article",
                              "slug": "home", "input": {"title": "x"}})["task_id"]
rec = None
for _ in range(30):
    rec = call("GET", "/tasks/" + tid)
    if rec["status"] == "failed":
        break
    time.sleep(0.5)
assert rec and rec["status"] == "failed", f"expected failed, got {rec and rec['status']}"
assert rec["error"]["class"] == "permanent", f"expected permanent, got {rec['error']}"
dlq = call("GET", "/dlq")
assert dlq["count"] >= 1, "DLQ is empty"
rep = call("POST", f"/dlq/{dlq['entries'][0]['dlq_id']}/replay")
assert rep.get("new_message_id"), "replay did not return a new message id"
print("permanent error classified → dead-lettered → replayed")
PY
}
expect "permanent error → DLQ → replay" dlq_flow

# ── summary ──────────────────────────────────────────────────────────────────
echo
echo "──────────────────────────────────────────"
echo "  e2e: $PASS passed, $FAIL failed"
echo "──────────────────────────────────────────"
[ "$FAIL" -eq 0 ]
