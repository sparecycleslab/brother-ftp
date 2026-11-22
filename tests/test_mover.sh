#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Spare Cycles Lab <sparecycleslab@gmail.com>
# Author: Spare Cycles Lab <sparecycleslab@gmail.com>
# Unprivileged test of libexec/mover with sample files. Usage: sh tests/test_mover.sh
# Test names are plain ASCII, and the samples are built with printf formats on purpose:
# shellcheck disable=SC2010,SC2012,SC2015,SC2016,SC2059
set -eu
here=$(cd "$(dirname "$0")/.." && pwd)
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
mkdir -p "$t/inbox" "$t/dest" "$t/rej"
printf '%%PDF-1.4\nhello\n%%%%EOF\n' > "$t/inbox/Scan_000001.pdf"
printf '%%PDF-1.4\nold\n%%%%EOF\n'   > "$t/dest/Scan_000002.pdf"
printf '%%PDF-1.4\nnew\n%%%%EOF\n'   > "$t/inbox/Scan_000002.pdf"
printf '\377\330\377JFIF....\377\331' > "$t/inbox/photo_000003.JPG"
printf '#!/bin/sh\necho pwned\n' > "$t/inbox/evil.pdf"
printf 'x' > "$t/inbox/we ird;name.pdf"
printf 'MZ' > "$t/inbox/tool.exe"
printf '%%PDF-1.4\npartial' > "$t/inbox/partial_000004.pdf"
ln -s /etc/passwd "$t/inbox/link.pdf"
for f in "$t"/inbox/*; do [ -L "$f" ] || touch -d '-2 min' "$f"; done
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_WAIT_SECS=60 MAX_RUNTIME_SECS=30 \
    sh "$here/libexec/mover"
fail() { echo "FAIL: $*"; exit 1; }
[ -z "$(ls -A "$t/inbox")" ] || fail "inbox not empty: $(ls -A "$t/inbox")"
for f in Scan_000001.pdf Scan_000002.pdf Scan_000002-1.pdf photo_000003.JPG; do
    [ -f "$t/dest/$f" ] || fail "missing $f"
done
grep -q old "$t/dest/Scan_000002.pdf" || fail "existing file was overwritten"
[ "$(stat -c %a "$t/dest/Scan_000001.pdf")" = 600 ] || fail "mode not 0600"
[ "$(ls "$t/rej" | wc -l)" -eq 5 ] || fail "expected 5 rejects, got $(ls "$t/rej")"
ls "$t/dest" | grep -qv -e '^Scan_' -e '^photo_' && fail "unexpected file in dest"

# WATCH=1 (mover_trigger = "poll"): keeps running and picks up files that arrive later.
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=1 POLL_SECS=1 WATCH=1 \
    sh "$here/libexec/mover" > "$t/watch.log" 2>&1 &
pid=$!
sleep 2
kill -0 "$pid" 2>/dev/null || fail "watch mode exited on an empty inbox"
printf '%%PDF-1.4\nlate\n%%%%EOF\n' > "$t/inbox/late_000005.pdf"
i=0; while [ ! -f "$t/dest/late_000005.pdf" ] && [ "$i" -lt 15 ]; do sleep 1; i=$((i + 1)); done
kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true
[ -f "$t/dest/late_000005.pdf" ] || fail "watch mode did not deliver a late file"

# Destination full: a failed copy must never publish a partial file or drop the inbox copy.
rm -rf "$t/inbox"/* "$t/dest"/*
mkdir -p "$t/bin"
printf '#!/bin/sh\nhead -c 10 "$2"; echo "cat: write error: No space left on device" >&2; exit 1\n' > "$t/bin/cat"
chmod +x "$t/bin/cat"
printf '%%PDF-1.4\nthe complete scan\n%%%%EOF\n' > "$t/inbox/full_000006.pdf"; touch -d '-2 min' "$t/inbox/full_000006.pdf"
PATH=$t/bin:$PATH INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=1 \
    sh "$here/libexec/mover" > "$t/full.log" 2>&1 || fail "mover exited with an error on a full destination"
[ -f "$t/inbox/full_000006.pdf" ] || fail "inbox copy deleted although the copy failed"
[ -z "$(ls -A "$t/dest")" ] || fail "partial file published: $(ls -A "$t/dest")"
grep -q "keeping it in the inbox" "$t/full.log" || fail "copy failure not logged"
rm -rf "${t:?}/bin"

# Validate-then-copy race: the inbox file is swapped for non-scan bytes right
# before it is copied. The copy is what gets validated, so it must be rejected.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/*
mkdir -p "$t/bin"
cat > "$t/bin/cat" <<EOF2
#!/bin/sh
printf 'MZ\220\000 not a pdf' > "$t/inbox/swap_000015.pdf"
exec /usr/bin/cat "\$@"
EOF2
chmod +x "$t/bin/cat"
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/swap_000015.pdf"; touch -d '-2 min' "$t/inbox/swap_000015.pdf"
PATH=$t/bin:$PATH INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=1 \
    sh "$here/libexec/mover" > "$t/swap.log" 2>&1 || fail "mover failed on swapped file"
rm -rf "${t:?}/bin"
[ ! -e "$t/dest/swap_000015.pdf" ] || fail "content swapped after the check was delivered"
grep -q "REJECTED 'swap_000015.pdf': not a PDF" "$t/swap.log" || fail "swapped file not rejected"
[ -z "$(ls -A "$t/dest")" ] || fail "temp file left in dest: $(ls -A "$t/dest")"

# Inbox file cannot be removed after publishing: must not end up delivered
# twice (dup-1.pdf) on the next runs; exactly one copy once removal works.
if [ "$(id -u)" -ne 0 ]; then
    rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/*
    printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/dup_000016.pdf"; touch -d '-2 min' "$t/inbox/dup_000016.pdf"
    chmod 555 "$t/inbox"
    for i in 1 2; do
        INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=0 \
            sh "$here/libexec/mover" > "$t/dup.log" 2>&1 || { chmod 755 "$t/inbox"; fail "mover failed (read-only inbox)"; }
    done
    chmod 755 "$t/inbox"
    [ -z "$(ls -A "$t/dest")" ] || fail "delivered although the inbox file could not be removed: $(ls -A "$t/dest")"
    grep -q "cannot remove dup_000016.pdf from the inbox" "$t/dup.log" || fail "no error logged for undeletable inbox file"
    INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=0 \
        sh "$here/libexec/mover" > "$t/dup.log" 2>&1 || fail "mover failed after inbox became writable"
    [ "$(ls -A "$t/dest")" = "dup_000016.pdf" ] || fail "expected exactly one delivered copy, got: $(ls -A "$t/dest")"
    [ ! -e "$t/inbox/dup_000016.pdf" ] || fail "inbox file not removed"
fi

# XPS needs the ZIP end record; TIFF needs its IFD chain and strips inside the file.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/*
printf 'PK\003\004 partial zip' > "$t/inbox/scan_000007.xps"
# minimal ZIP: 8-byte "local" part, 8-byte central directory at offset 8, end record
eocd='PK\005\006\000\000\000\000\001\000\001\000\010\000\000\000\010\000\000\000'
printf "PK\\003\\004dataPK\\001\\002cdir$eocd\\000\\000" > "$t/inbox/scan_000008.xps"
printf "PK\\003\\004dataPK\\001\\002cdir$eocd\\003\\000abc" > "$t/inbox/scan_000017.xps"
# truncated: an end-record lookalike inside the data, more data after it
printf "PK\\003\\004dataPK\\001\\002cdir$eocd\\000\\000 and more compressed data" > "$t/inbox/scan_000018.xps"
# minimal TIFFs: IFD at 8 with StripOffsets=38, StripByteCounts=4, strip "data"
tle='II*\000\010\000\000\000\002\000\021\001\004\000\001\000\000\000\046\000\000\000\027\001\004\000\001\000\000\000\004\000\000\000\000\000\000\000'
tbe='MM\000*\000\000\000\010\000\002\001\021\000\004\000\000\000\001\000\000\000\046\001\027\000\004\000\000\000\001\000\000\000\004\000\000\000\000'
printf "${tle}da" > "$t/inbox/scan_000009.tif"          # truncated inside the strip
printf "${tle}data" > "$t/inbox/scan_000010.tif"        # complete, little-endian
printf "${tbe}data" > "$t/inbox/scan_000019.tiff"       # complete, big-endian
printf 'II*\000\200\000\000\000 IFD not uploaded yet' > "$t/inbox/scan_000020.tif"
printf "${tle}da" > "$t/inbox/scan_000021.tif"          # truncated and too old: reject
touch -d '-2 min' "$t/inbox/scan_000007.xps" "$t/inbox/scan_000008.xps" "$t/inbox/scan_000009.tif" \
    "$t/inbox/scan_000017.xps" "$t/inbox/scan_000018.xps"
touch -d '-2 min' "$t/inbox/scan_000010.tif" "$t/inbox/scan_000019.tiff" "$t/inbox/scan_000020.tif"
touch -d '-20 min' "$t/inbox/scan_000021.tif"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_WAIT_SECS=600 MAX_RUNTIME_SECS=1 \
    sh "$here/libexec/mover" > "$t/tiff.log"
[ -f "$t/dest/scan_000008.xps" ] || fail "complete XPS not delivered"
[ -f "$t/inbox/scan_000007.xps" ] || fail "XPS without end record was not held back"
[ -f "$t/dest/scan_000017.xps" ] || fail "complete XPS with ZIP comment not delivered"
[ -f "$t/inbox/scan_000018.xps" ] || fail "truncated XPS with an end-record lookalike inside was delivered"
[ -f "$t/inbox/scan_000009.tif" ] || fail "truncated TIFF (strip past the end) was delivered"
[ -f "$t/inbox/scan_000020.tif" ] || fail "TIFF whose IFD is not uploaded yet was delivered"
[ -f "$t/dest/scan_000010.tif" ] || fail "complete little-endian TIFF not delivered"
[ -f "$t/dest/scan_000019.tiff" ] || fail "complete big-endian TIFF not delivered"
[ ! -e "$t/dest/scan_000021.tif" ] && grep -q "REJECTED 'scan_000021.tif': truncated or malformed TIFF" "$t/tiff.log" \
    || fail "old truncated TIFF not rejected"

# Rejected folder is capped: oldest rejects go first, an oversized reject is not kept.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/*
head -c 300000 /dev/zero > "$t/rej/old-1"; touch -d '-2 day' "$t/rej/old-1"
head -c 300000 /dev/zero > "$t/rej/old-2"; touch -d '-1 day' "$t/rej/old-2"
head -c 300000 /dev/zero > "$t/inbox/junk_000011.exe"
head -c 900000 /dev/zero > "$t/inbox/huge_000012.exe"
touch -d '-2 min' "$t/inbox"/*
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 REJECT_MAX_KB=700 MAX_RUNTIME_SECS=1 \
    sh "$here/libexec/mover" > "$t/rej.log"
[ -z "$(ls -A "$t/inbox")" ] || fail "rejects left in the inbox"
[ ! -e "$t/rej/old-1" ] || fail "oldest reject not pruned"
[ -e "$t/rej/old-2" ] || fail "pruned more than needed"
[ "$(du -sk "$t/rej" | cut -f1)" -le 700 ] || fail "rejected folder over its cap"
grep -q "huge_000012.exe.*deleted" "$t/rej.log" || fail "oversized reject not deleted+logged"

# Hidden entries count towards the cap and are pruned too; the entry count is capped.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/* "$t/rej"/.[!.]*
head -c 600000 /dev/zero > "$t/rej/.hidden"; touch -d '-3 day' "$t/rej/.hidden"
head -c 300000 /dev/zero > "$t/inbox/junk_000022.exe"; touch -d '-2 min' "$t/inbox/junk_000022.exe"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 REJECT_MAX_KB=700 MAX_RUNTIME_SECS=1 \
    sh "$here/libexec/mover" > /dev/null
[ "$(du -sk "$t/rej" | cut -f1)" -le 700 ] || fail "hidden file kept the rejected folder over its cap"
[ ! -e "$t/rej/.hidden" ] || fail "hidden reject not pruned"
rm -rf "$t/rej"/* "$t/rej"/.[!.]*
for i in 1 2 3; do : > "$t/rej/old-$i"; touch -d "-$((4 - i)) day" "$t/rej/old-$i"; done
for i in 23 24; do printf 'MZ' > "$t/inbox/bad_0000$i.exe"; done; touch -d '-2 min' "$t/inbox"/*
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 REJECT_MAX_FILES=3 MAX_RUNTIME_SECS=1 \
    sh "$here/libexec/mover" > /dev/null
[ "$(ls -A "$t/rej" | wc -l)" -eq 3 ] || fail "rejected folder over its entry cap: $(ls -A "$t/rej" | wc -l)"
[ ! -e "$t/rej/old-1" ] && [ ! -e "$t/rej/old-2" ] && [ -e "$t/rej/old-3" ] || fail "entry cap did not prune oldest first"
rm -rf "$t/rej"/*
printf 'MZ' > "$t/inbox/bad_000025.exe"; touch -d '-2 min' "$t/inbox/bad_000025.exe"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 REJECT_MAX_FILES=0 MAX_RUNTIME_SECS=1 \
    sh "$here/libexec/mover" > /dev/null
[ -z "$(ls -A "$t/rej")" ] && [ -z "$(ls -A "$t/inbox")" ] || fail "reject_max_files=0 kept a reject"

# PARK=1 (stop): every inbox entry, even a fresh one, goes to REJECT within the caps.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/*
head -c 400000 /dev/zero > "$t/rej/old-1"; touch -d '-1 day' "$t/rej/old-1"
printf '%%PDF-1.4\npartial' > "$t/inbox/scan_000026.pdf"          # fresh, unfinished
head -c 300000 /dev/zero > "$t/inbox/.hidden_upload"
ln -s /etc/passwd "$t/inbox/link_000027.pdf"
PARK=1 INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 REJECT_MAX_KB=500 \
    sh "$here/libexec/mover" > "$t/park.log" || fail "PARK run failed"
[ -z "$(ls -A "$t/inbox")" ] || fail "PARK left entries in the inbox: $(ls -A "$t/inbox")"
[ -z "$(ls -A "$t/dest")" ] || fail "PARK delivered something"
[ "$(grep -c 'unfinished upload at stop' "$t/park.log")" -eq 3 ] || fail "PARK did not log 3 parked entries"
[ "$(du -sk "$t/rej" | cut -f1)" -le 500 ] || fail "PARK went over the reject cap"
[ ! -e "$t/rej/old-1" ] || fail "PARK did not prune the oldest reject"
cmp -s /etc/passwd "$t/rej/$(ls "$t/rej" | head -1)" && [ ! -L "$t/rej/$(ls "$t/rej" | head -1)" ] && fail "PARK followed a symlink"
for e in "$t/rej"/*; do [ -L "$e" ] || [ -f "$e" ] || fail "PARK produced a non-file"; done

# Free-space reserve: a scan that would push dest below MIN_FREE_KB stays in the inbox.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/*
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/full_000028.pdf"; touch -d '-2 min' "$t/inbox/full_000028.pdf"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MIN_FREE_KB=999999999999 MAX_RUNTIME_SECS=0 \
    sh "$here/libexec/mover" > "$t/full.log" || fail "mover failed on low space"
[ -z "$(ls -A "$t/dest")" ] || fail "delivered below the free-space reserve"
[ -f "$t/inbox/full_000028.pdf" ] || fail "scan not kept in the inbox on low space"
[ "$(grep -c 'min_free_mb' "$t/full.log")" -eq 1 ] || fail "low-space error not logged exactly once"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MIN_FREE_KB=0 MAX_RUNTIME_SECS=0 \
    sh "$here/libexec/mover" > /dev/null
[ -f "$t/dest/full_000028.pdf" ] || fail "not delivered once space is available"

# Stale .incoming temp files (mover killed hard) are removed at startup; others are not touched.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/dest"/.[!.]* "$t/rej"/*
printf 'half a scan' > "$t/dest/.incoming.AbCd1234"
printf 'mine' > "$t/dest/.incoming.keep"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=0 sh "$here/libexec/mover" > /dev/null
[ ! -e "$t/dest/.incoming.AbCd1234" ] || fail "stale .incoming temp file not removed at startup"
[ -e "$t/dest/.incoming.keep" ] || fail "unrelated dot file in dest removed"
rm -f "$t/dest/.incoming.keep"

# SIGTERM (systemctl stop) while copying: no temp file left, scan stays in the inbox.
mkdir -p "$t/bin"
cat > "$t/bin/cat" <<EOF2
#!/bin/sh
/usr/bin/cat "\$@" && exec sleep 31
EOF2
chmod +x "$t/bin/cat"
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/term_000029.pdf"; touch -d '-2 min' "$t/inbox/term_000029.pdf"
PATH=$t/bin:$PATH INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=0 \
    sh "$here/libexec/mover" > /dev/null 2>&1 &
mpid=$!
i=0; until ls "$t/dest"/.incoming.* > /dev/null 2>&1 || [ $i -ge 50 ]; do sleep 0.1; i=$((i + 1)); done
[ $i -lt 50 ] || fail "mover did not start copying"
kill -TERM "$mpid"; pkill -TERM -f "sleep 31" || :      # like systemd: the whole unit
wait "$mpid" || :
rm -rf "${t:?}/bin"
[ -z "$(ls -A "$t/dest")" ] || fail "SIGTERM left files in dest: $(ls -A "$t/dest")"
[ -f "$t/inbox/term_000029.pdf" ] || fail "SIGTERM lost the scan"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=0 sh "$here/libexec/mover" > /dev/null
[ "$(ls -A "$t/dest")" = "term_000029.pdf" ] || fail "not delivered exactly once after SIGTERM: $(ls -A "$t/dest")"

# An empty file is rejected once quiet for QUIET_SECS (not held for MAX_WAIT_SECS); a fresh one waits.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/*
: > "$t/inbox/empty_000030.pdf"; touch -d '-1 min' "$t/inbox/empty_000030.pdf"
: > "$t/inbox/fresh_000031.pdf"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=30 MAX_WAIT_SECS=900 MAX_RUNTIME_SECS=0 \
    sh "$here/libexec/mover" > "$t/empty.log"
grep -q "REJECTED 'empty_000030.pdf': empty file" "$t/empty.log" || fail "quiet empty file not rejected"
[ ! -e "$t/inbox/empty_000030.pdf" ] || fail "quiet empty file left in the inbox"
[ -e "$t/inbox/fresh_000031.pdf" ] || fail "fresh empty file (upload just started) was rejected"
rm -f "$t/inbox/fresh_000031.pdf"

# Non-ASCII / odd names are delivered under a safe name; hidden names are still rejected.
rm -rf "$t/inbox"/* "$t/inbox"/.[!.]* "$t/dest"/* "$t/rej"/*
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/Scän_000032.pdf"
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/my scan;\$(x)_000033.PDF"
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/.hidden_000034.pdf"
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/scan_000035.p€f"
touch -d '-2 min' "$t/inbox"/* "$t/inbox"/.hidden_000034.pdf
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=0 sh "$here/libexec/mover" > "$t/names.log"
[ -f "$t/dest/Sc__n_000032.pdf" ] || fail "non-ASCII name not delivered as Sc__n_000032.pdf: $(ls -A "$t/dest")"
[ -f "$t/dest/my_scan___x__000033.PDF" ] || fail "odd name not mapped: $(ls -A "$t/dest")"
[ "$(ls -A "$t/dest" | wc -l)" -eq 2 ] || fail "unexpected files in dest: $(ls -A "$t/dest")"
grep -q "hidden_000034.pdf': hidden file" "$t/names.log" || fail "hidden file not rejected"
grep -q "REJECTED 'scan_000035.p???f': extension .p___f not allowed" "$t/names.log" || fail "mapped bad extension not rejected"
rm -rf "$t/dest"/*

# The destination directory is flushed after publishing and before the inbox copy goes;
# if that flush fails, nothing is delivered and the scan stays in the inbox.
rm -rf "$t/inbox"/* "$t/dest"/* "$t/rej"/*
mkdir -p "$t/bin"
cat > "$t/bin/sync" <<EOF2
#!/bin/sh
for a in "\$@"; do [ "\$a" = -- ] || printf '%s inbox=%s\n' "\$a" "\$(ls "$t/inbox")" >> "$t/sync.log"; done
for a in "\$@"; do [ -d "\$a" ] && [ -n "\${FAIL_DIRSYNC:-}" ] && exit 1; done
exec /usr/bin/sync "\$@"
EOF2
chmod +x "$t/bin/sync"; : > "$t/sync.log"
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/dsync_000036.pdf"; touch -d '-2 min' "$t/inbox/dsync_000036.pdf"
FAIL_DIRSYNC=1 PATH=$t/bin:$PATH INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=0 \
    sh "$here/libexec/mover" > /dev/null
[ -z "$(ls -A "$t/dest")" ] || fail "delivered although the directory flush failed: $(ls -A "$t/dest")"
[ -f "$t/inbox/dsync_000036.pdf" ] || fail "scan lost when the directory flush failed"
: > "$t/sync.log"
PATH=$t/bin:$PATH INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=0 \
    sh "$here/libexec/mover" > /dev/null
rm -rf "${t:?}/bin"
[ -f "$t/dest/dsync_000036.pdf" ] || fail "not delivered after a working flush"
grep -qx "$t/dest inbox=dsync_000036.pdf" "$t/sync.log" || fail "dest directory not flushed before the inbox copy was removed: $(cat "$t/sync.log")"

# A reject that cannot be moved must not stop the mover.
rm -rf "$t/inbox"/* "$t/rej"/*
chmod 500 "$t/rej"
printf 'MZ' > "$t/inbox/bad_000013.exe"; touch -d '-2 min' "$t/inbox/bad_000013.exe"
printf '%%PDF-1.4\nok\n%%%%EOF\n' > "$t/inbox/zz_000014.pdf"; touch -d '-2 min' "$t/inbox/zz_000014.pdf"
INBOX=$t/inbox DEST=$t/dest REJECT=$t/rej QUIET_SECS=5 MAX_RUNTIME_SECS=1 \
    sh "$here/libexec/mover" > /dev/null || fail "mover died on an unmovable reject"
chmod 700 "$t/rej"
[ -f "$t/dest/zz_000014.pdf" ] || fail "later file not delivered after a failed reject"
[ -z "$(ls -A "$t/inbox")" ] || fail "unmovable reject left in the inbox"

echo "mover: all checks passed"
