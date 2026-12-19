#!/bin/bash
# Chunked write per GPT final: adb push 128MiB -> phone /tmp -> verify SHA -> dd to unixnu.
# Full-segment SHA computed ON PHONE; only tiny text comes back over USB.
set -euo pipefail
SERIAL=1f35b0a7
ADB="/mnt/d/Desktop/adb-fastboot/adb.exe"   # Windows adb, absolute path
IMG="/mnt/d/DeepSeek Harness/K70-fresh/audit/m4-preflight/rebuilt-23G90-v1/userdata/userdata-root.img"
LOG="/mnt/d/DeepSeek Harness/K70-fresh/audit/m4-preflight/write-log"
TARGET=/dev/block/by-name/unixnu
EXPECTED=$(awk '{print $1}' "/mnt/d/DeepSeek Harness/K70-fresh/audit/m4-preflight/candidate.sha" | tr 'A-Z' 'a-z')
mkdir -p "$LOG"
test "$TARGET" = /dev/block/by-name/unixnu
test "$(stat -c %s "$IMG")" -eq 15139340288
[[ "$EXPECTED" =~ ^[0-9a-f]{64}$ ]]

REMOTE="/tmp/k70-m4-chunk-$$.bin"
"$ADB" -s "$SERIAL" shell -T "test ! -e '$REMOTE'" || { echo "remote chunk exists"; exit 1; }
LOCAL="$LOG/k70-transfer-chunk.bin"
PUSH_LOCAL=$(wslpath -w "$LOCAL")

echo "=== CHUNKED WRITE start $(date) expected=$EXPECTED ==="
touch "$LOG/chunks-completed.txt"
DONE_FILE="$LOG/chunks-completed.txt"
for ((off=0; off<14438; off+=128)); do
    # skip already-completed chunks (resume support)
    if grep -q "^$off " "$DONE_FILE"; then continue; fi
    count=$((14438-off))
    (( count > 128 )) && count=128
    dd if="$IMG" of="$LOCAL" bs=1M skip="$off" count="$count" status=none
    test "$(stat -c %s "$LOCAL")" -eq "$((count*1048576))"
    want=$(sha256sum "$LOCAL" | awk '{print $1}')
    "$ADB" -s "$SERIAL" push "$PUSH_LOCAL" "$REMOTE" > /dev/null
    got=$("$ADB" -s "$SERIAL" shell -T "sha256sum '$REMOTE'" | tr -d '\r' | awk '{print $1}')
    test "$got" = "$want" || { echo "PUSH SHA MISMATCH at $off"; exit 1; }
    "$ADB" -s "$SERIAL" shell -T \
      "dd if='$REMOTE' of='$TARGET' bs=1M seek=$off conv=notrunc,fsync" \
      > "$LOG/chunk-$off.stdout" 2> "$LOG/chunk-$off.log"
    printf '%s %s %s\n' "$off" "$count" "$want" >> "$LOG/chunks-completed.txt"
    echo "  chunk off=$off count=$count sha=${want:0:16} OK"
done
"$ADB" -s "$SERIAL" shell -T "sync; rm -f '$REMOTE'" >/dev/null 2>&1
echo "=== WRITE ALL DONE $(date) ==="

echo "=== FLUSH ==="
"$ADB" -s "$SERIAL" shell -T "blockdev --flushbufs $TARGET" > "$LOG/flush.stdout" 2> "$LOG/flush.log" || { echo "FLUSH FAILED - stop"; exit 2; }
echo "flush OK"

echo "=== ON-PHONE READBACK SHA ==="
"$ADB" -s "$SERIAL" shell -T \
  "set -o pipefail; dd if='$TARGET' bs=1M count=14438 2>/tmp/k70-readback-dd.log | sha256sum" \
  > "$LOG/readback.sha256" 2> "$LOG/readback-shell.log"
"$ADB" -s "$SERIAL" shell -T 'cat /tmp/k70-readback-dd.log; rm -f /tmp/k70-readback-dd.log' \
  > "$LOG/readback-dd.log" 2>/dev/null
ACTUAL=$(awk '{print $1}' "$LOG/readback.sha256" | tr -d '\r')
echo "readback sha=$ACTUAL expected=$EXPECTED"
grep -Fqx '14438+0 records out' "$LOG/readback-dd.log" || { echo "READ RECORDS MISMATCH"; cat "$LOG/readback-dd.log"; exit 1; }
test "$ACTUAL" = "$EXPECTED" || { echo "SHA MISMATCH"; exit 1; }
echo "=== VERIFIED: SHA MATCH $(date) ==="
