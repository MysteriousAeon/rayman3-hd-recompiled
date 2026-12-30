#!/usr/bin/env bash
# Idempotently ensures /proto/deps/plume matches pinned upstream 7b112a68 + /repo/tools/portability/native_proto/plume_ports.patch.
set -euo pipefail

PLUME_DIR=/proto/deps/plume
PATCH=/repo/tools/portability/native_proto/plume_ports.patch
PINNED_REV=7b112a68

if [ ! -d "$PLUME_DIR/.git" ]; then
  echo "FATAL: Plume git checkout missing at $PLUME_DIR" >&2
  exit 2
fi
if [ ! -f "$PATCH" ]; then
  echo "FATAL: Version-controlled Plume patch missing at $PATCH" >&2
  exit 3
fi

git config --global --add safe.directory "$PLUME_DIR" 2>/dev/null || true
HEAD_SHORT=$(git -C "$PLUME_DIR" rev-parse --short=8 HEAD)
if [ "$HEAD_SHORT" != "$PINNED_REV" ]; then
  echo "FATAL: Plume HEAD is $HEAD_SHORT, expected pinned $PINNED_REV" >&2
  exit 4
fi

# Normalize CRLF -> LF into /tmp so Windows core.autocrlf does not break cmp or git apply inside Linux Docker
PATCH_LF=/tmp/plume_ports.lf.patch
tr -d '\r' < "$PATCH" > "$PATCH_LF"

# Check if the exact patch is already applied (no-op keeps mtimes intact for incremental builds)
if git -C "$PLUME_DIR" diff | tr -d '\r' | cmp -s - "$PATCH_LF"; then
  echo "PLUME_PATCH_UP_TO_DATE ($PINNED_REV)"
  exit 0
fi

# Otherwise reset to clean pinned HEAD and apply patch fail-closed
git -C "$PLUME_DIR" checkout -- .
git -C "$PLUME_DIR" apply --check "$PATCH_LF"
git -C "$PLUME_DIR" apply "$PATCH_LF"
echo "PLUME_PATCH_APPLIED ($PINNED_REV)"
