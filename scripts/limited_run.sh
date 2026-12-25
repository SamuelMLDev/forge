#!/usr/bin/env bash
# Runs a command under hard limits without Docker: 2 CPUs, 4 GB RAM, no network. Needs root and cgroup v1 or v2.
# usage: scripts/limited_run.sh python -m forge run examples/platform -o out
set -euo pipefail
LIMIT=$((4 * 1024 * 1024 * 1024)); N=forge_$$
if [ -d /sys/fs/cgroup/memory ]; then G=/sys/fs/cgroup/memory/$N; mkdir "$G"; echo $LIMIT > "$G/memory.limit_in_bytes"; echo $LIMIT > "$G/memory.memsw.limit_in_bytes" 2>/dev/null || true; PEAK=memory.max_usage_in_bytes; FAIL=memory.failcnt
else G=/sys/fs/cgroup/$N; mkdir "$G"; echo $LIMIT > "$G/memory.max"; echo 0 > "$G/memory.swap.max" || true; PEAK=memory.peak; FAIL=memory.events; fi
set +e
( echo $BASHPID > "$G/cgroup.procs"; exec taskset -c 0,1 unshare -rn "$@" ); code=$?
echo "limit 4096 MB, peak $(( $(cat "$G/$PEAK") / 1048576 )) MB (includes file cache), limit events: $(tr '\n' ' ' < "$G/$FAIL")"
rmdir "$G" 2>/dev/null
exit $code
