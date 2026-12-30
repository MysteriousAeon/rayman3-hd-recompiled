#!/bin/bash
# Runs a command in the toolchain image with fewer rights than Docker's default and nothing written to Docker's own storage.
#   run.sh WORK_FOLDER COMMAND...      NET=none|bridge (none)  MEM=4g (memory for /t)      WORK_FOLDER becomes /p, this folder /h
# No --privileged, no added capability (all are dropped), no device, no Docker socket. The image is read-only: what is written goes to /p or to memory.
set -e
W=$1; shift; H=$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd))
export MSYS_NO_PATHCONV=1
exec docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges --pids-limit 2000 --cpus "${CPUS:-6}" --memory "${LIMIT:-9g}" --network "${NET:-none}" \
  --tmpfs "/t:exec,size=${MEM:-4g}" --tmpfs /tmp:exec,size=1g --tmpfs /var/lib/apt/lists:size=300m --tmpfs /var/cache/apt:size=200m --tmpfs /root:size=100m \
  -v "$W:/p" -v "$H:/h:ro" ${MOUNTS:-} r3hd-devkita64:pinned bash "$@" </dev/null
