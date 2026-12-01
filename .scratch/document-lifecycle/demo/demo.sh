#!/usr/bin/env bash
# Panel demo: real attacks on the running stack. See DEMO.md for the run order.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BACKEND="$HERE/../../../backend"
STATE="$HERE/demo.state"
API="${API:-http://localhost:8001}"
EMAIL="${DEMO_EMAIL:-lawyer@lexchain.com}"
PASSWORD="${DEMO_PASSWORD:-Lawyer123!}"
SLOTS=(metadata pdf snapshot lifecycle)

set -a; . "$BACKEND/.env"; set +a

BOLD=$'\e[1m'; DIM=$'\e[2m'; RED=$'\e[31m'; GREEN=$'\e[32m'; YELLOW=$'\e[33m'; RESET=$'\e[0m'

say()   { printf '%s\n' "$1"; }
title() { printf '\n%s%s%s\n' "$BOLD" "$1" "$RESET"; }
die()   { printf '%s%s%s\n' "$RED" "$1" "$RESET" >&2; exit 1; }

sql() { docker exec lexchain-db-1 psql -U "$DB_USER" -d "$DB_NAME" -At -v ON_ERROR_STOP=1 -c "$1"; }

# Prints the statement first: the panel should see a real write to the database.
attack_sql() {
  printf '%s%s$ psql%s  %s\n' "$RED" "$BOLD" "$RESET" "$1"
  sql "$1"
}

in_worker() { docker exec -i -w /app -e PYTHONPATH=/app lexchain-celery-backups python - "$@"; }

# Reused for 30 minutes: sign-in is rate limited.
TOKEN_FILE="${XDG_RUNTIME_DIR:-/tmp}/lexchain-demo-token"

token() {
  if [[ -z "$(find "$TOKEN_FILE" -mmin -30 2>/dev/null)" ]]; then
    (umask 077; curl -fsS "$API/auth/signin" -H 'content-type: application/json' \
      -d "$(jq -nc --arg e "$EMAIL" --arg p "$PASSWORD" '{email:$e,password:$p}')" \
      | jq -r .access_token > "$TOKEN_FILE")
  fi
  cat "$TOKEN_FILE"
}

api() { # METHOD PATH [curl args]
  local method=$1 path=$2; shift 2
  curl -sS -m 300 -X "$method" -H "authorization: Bearer $TOKEN" "$@" "$API$path"
}

slot() {
  [[ -f "$STATE" ]] || die "No demo documents yet. Run: ./demo.sh setup"
  local id; id=$(grep -E "^$1=" "$STATE" | cut -d= -f2 || true)
  [[ -n "$id" ]] || die "No document for '$1'. Run: ./demo.sh setup"
  printf '%s' "$id"
}

# A one-page PDF. The text differs per document, so no two share a hash.
make_pdf() {
  python3 - "$1" "$2" <<'PY'
import sys
text, path = sys.argv[1], sys.argv[2]
lines = [text, "Republic of the Philippines", "This deed is made for demonstration only.",
         "The seller transfers the property to the buyer for the agreed price.",
         "Signed before witnesses on the date written above."]
ops = ["BT /F1 14 Tf 72 720 Td 22 TL"] + [f"({l}) Tj T*" for l in lines] + ["ET"]
stream = "\n".join(ops).encode()
objects = [
    b"<< /Type /Catalog /Pages 2 0 R >>",
    b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
    b"/Resources << /Font << /F1 5 0 R >> >> >>",
    b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
    b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
]
out = bytearray(b"%PDF-1.4\n")
offsets = []
for i, body in enumerate(objects, 1):
    offsets.append(len(out))
    out += b"%d 0 obj\n%s\nendobj\n" % (i, body)
xref = len(out)
out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
for offset in offsets:
    out += b"%010d 00000 n \n" % offset
out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
open(path, "wb").write(out)
PY
}

upload() { # NAME
  local name=$1 pdf; pdf=$(mktemp --suffix=.pdf)
  make_pdf "Deed of Sale: $name, $(date -u +%FT%TZ)" "$pdf"
  local encoded; encoded=$(jq -rn --arg n "$name" '$n|@uri')
  api POST "/documents/upload?file_name=$encoded&book_id=$BOOK&confirm_new_record=true" \
    -F "file=@$pdf;type=application/pdf" | jq -r '.document_id // .id // error("upload refused: \(.)")'
  rm -f "$pdf"
}

wait_status() { # ID WANTED...
  local id=$1 got; shift
  for _ in $(seq 1 150); do
    got=$(sql "select coalesce(status,'') from documents where id='$id'")
    for wanted in "$@"; do [[ "$got" == "$wanted" ]] && { printf '%s' "$got"; return; }; done
    [[ "$got" == FAILED ]] && die "Processing failed for $id. Is MinerU up?"
    sleep 4
  done
  die "Timed out on $id, stuck at $got"
}

mineru_up() {
  docker exec lexchain-celery-documents python -c \
    "import urllib.request as u; u.urlopen('http://172.18.0.1:8888/docs', timeout=6)" >/dev/null 2>&1
}

cmd_setup() {
  [[ ! -f "$STATE" ]] || die "Demo documents already exist. Delete demo.state to make new ones."
  mineru_up || die "MinerU isn't reachable, so OCR would fail. Start the VM and its tunnel first."
  TOKEN=$(token)
  BOOK=$(sql "select b.id from books b join users u on u.id=b.user_id where u.email='$EMAIL' order by b.created_at limit 1")
  [[ -n "$BOOK" ]] || die "No book. Run the seed first."
  local id name s
  if [[ -f "$STATE.tmp" ]]; then
    title "Resuming the last setup"
    while IFS='=' read -r s id; do
      if [[ "$(sql "select status from documents where id='$id'")" == FAILED ]]; then
        api POST "/documents/$id/retry-processing" -o /dev/null
      fi
    done < "$STATE.tmp"
  else
    title "Uploading demo documents"
    : > "$STATE.tmp"
    for s in "${SLOTS[@]}"; do
      name="Demo Deed ${s^}"
      id=$(upload "$name"); echo "$s=$id" >> "$STATE.tmp"; say "  $name  $id"
    done
    id=$(upload "Demo Draft"); echo "draft=$id" >> "$STATE.tmp"; say "  Demo Draft  $id"
  fi

  title "Waiting for OCR, then approving and finalizing"
  while IFS='=' read -r -u 3 s id; do
    if [[ "$(wait_status "$id" AWAITING_REVIEW COMPLETED)" == AWAITING_REVIEW ]]; then
      api POST "/documents/$id/extraction/approve" -o /dev/null
    fi
    wait_status "$id" COMPLETED >/dev/null
    if [[ "$(sql "select lifecycle from documents where id='$id'")" == FINALIZED ]]; then
      say "  ${GREEN}finalized${RESET}  $s"
    elif [[ "$s" == draft ]]; then
      say "  ${GREEN}ready${RESET}      $s (stays unfinalized)"
    else
      api POST "/documents/$id/finalize" -o /dev/null
      say "  ${GREEN}finalized${RESET}  $s"
    fi
  done 3< "$STATE.tmp"
  mv "$STATE.tmp" "$STATE"
  cmd_status
}

cmd_status() {
  TOKEN=$(token)
  title "Demo documents"
  local s id verdict line
  for s in "${SLOTS[@]}"; do
    id=$(slot "$s")
    verdict=$(api GET "/documents/$id/verify?report=false" | jq -r '"\(.status // "ERROR") metadata=\(.metadata_status // "-") needs_restore=\(.needs_restore)"')
    case "$verdict" in
      "AUTHENTIC metadata=MATCH needs_restore=false") line="$GREEN$verdict$RESET" ;;
      *) line="$RED$verdict$RESET" ;;
    esac
    printf '  %-10s %s  %s\n' "$s" "${id:0:8}" "$line"
  done
  id=$(slot draft)
  if [[ "$(sql "select count(*) from documents where id='$id'")" == 1 ]]; then
    printf '  %-10s %s  %s%s%s\n' draft "${id:0:8}" "$GREEN" "present, unfinalized" "$RESET"
  else
    printf '  %-10s %s  %s%s%s\n' draft "${id:0:8}" "$RED" "DELETED" "$RESET"
  fi
}

cmd_metadata() {
  title "Attack: rename a finalized document in the database"
  attack_sql "update documents set file_name='HACKED NAME' where id='$(slot metadata)';"
}

cmd_snapshot() {
  title "Attack: edit the frozen record of a finalized document"
  attack_sql "update document_snapshots set file_sha256=repeat('0',64) where document_id='$(slot snapshot)';"
}

cmd_lifecycle() {
  title "Attack: move a finalized document back to an editable stage"
  attack_sql "update documents set lifecycle='SIGNED' where id='$(slot lifecycle)';"
}

cmd_pdf() {
  title "Attack: overwrite the stored PDF with a forged one"
  local id url forged; id=$(slot pdf)
  url=$(sql "select c.storage_url from signed_copies c join documents d on d.signed_copy_id=c.id where d.id='$id'")
  forged=$(mktemp --suffix=.pdf)
  make_pdf "FORGED: the price was changed to one peso" "$forged"
  printf '%s%s$ storage%s  overwrite %s\n' "$RED" "$BOLD" "$RESET" "${url##*/Documents/}"
  docker cp -q "$forged" lexchain-celery-backups:/tmp/forged.pdf
  in_worker "$url" <<'PY'
import sys
from app.core import settings
from app.infrastructure.clients.supabase_client import create_client
from app.infrastructure.clients.supabase_storage import object_path_from_url
path = object_path_from_url(sys.argv[1])
bucket = create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_ROLE_KEY).storage.from_("Documents")
bucket.update(path, open("/tmp/forged.pdf", "rb").read(), {"content-type": "application/pdf"})
PY
  docker exec lexchain-celery-backups rm -f /tmp/forged.pdf
  rm -f "$forged"
  # Storage takes a moment to serve the new bytes.
  TOKEN=$(token)
  for _ in $(seq 1 15); do
    [[ "$(api GET "/documents/$id/verify?report=false" | jq -r .status)" == TAMPERED ]] && break
    sleep 2
  done
}

cmd_delete() {
  title "Attack: delete an unfinalized document from the database"
  attack_sql "delete from documents where id='$(slot draft)';"
}

cmd_check() {
  title "Running the hourly checks now"
  local log; log=$(mktemp)
  in_worker >"$log" 2>&1 <<'PY' || { tail -5 "$log"; die "The checks failed."; }
import asyncio
import app.all_models
from app.workers.verify_backups import verify_backups
from app.workers.watch_deletions import watch_deletions

async def main():
    await verify_backups()
    await watch_deletions()

asyncio.run(main())
PY
  rm -f "$log"
  say "  ${GREEN}done${RESET}"
  TOKEN=$(token)
  title "Alerts"
  api GET "/notifications/?limit=10" | jq -r '.notifications[] | select(.type | IN("record_altered","live_file_tampered","document_deleted")) | "  \(.title): \(.body)"' 
}

cmd_reports() {
  TOKEN=$(token)
  title "Tamper Reports"
  api GET /documents/tamper-reports | jq -r '
    "  \(.total) open",
    (.reports[] | "\n  \(.file_name // .document_id)  [\(.status)]  restorable=\(.restorable)",
      (.changes[] | "    - \(.kind) \(.field): \(.genuine // "?") -> \(.current // "gone")"))'
}

cmd_restore_all() {
  TOKEN=$(token)
  title "Restore all"
  api POST /documents/tamper-reports/restore-all | jq -r '
    "  restored \(.restored|length), recovered \(.recovered|length), failed \(.failed|length)",
    (.failed[] | "  failed: \(.file_name): \(.message)")'
}

cmd_chain() {
  title "Proof on the public chain"
  local id tx
  say "  Contract: https://sepolia.basescan.org/address/$CONTRACT_ADDRESS"
  for s in "${SLOTS[@]}"; do
    id=$(slot "$s")
    tx=$(sql "select tx_hash from on_chain_records where document_id='$id' limit 1")
    say "  $s: https://sepolia.basescan.org/tx/0x${tx#0x}"
  done
}

# Back to a clean start, so a take can be redone.
cmd_reset() {
  cmd_check >/dev/null
  cmd_restore_all
  sql "delete from notifications where type in ('RECORD_ALTERED','LIVE_FILE_TAMPERED','DOCUMENT_DELETED')" >/dev/null
  cmd_status
}

usage() {
  cat <<E
Usage: ./demo.sh <command>

  setup        make the demo documents (once)
  status       show each document's verdict
  metadata     rename a finalized document
  pdf          overwrite a stored PDF
  snapshot     edit a frozen record
  lifecycle    change a stage
  delete       delete the draft
  check        run the hourly checks now, and show the alerts
  reports      show Tamper Reports
  restore-all  tap Restore all
  chain        print the BaseScan links
  reset        put everything back for another take
E
}

case "${1:-}" in
  setup|status|metadata|pdf|snapshot|lifecycle|delete|check|reports|chain|reset) "cmd_$1" ;;
  restore-all) cmd_restore_all ;;
  *) usage ;;
esac
