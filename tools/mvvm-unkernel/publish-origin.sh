#!/usr/bin/env bash
# Publishes an MVVM unkernel overlay (see MVVM wasix/unkernel/mkoverlay.sh)
# to the asplos.dev origin and points /mvvm-unkernel/manifest.json at it.
#
# usage: publish-origin.sh OVERLAY.cpio.gz
#
# Required: MVVM_COMMIT, NODE_VERSION, CLAUDE_VERSION
# Optional: MEMORY_MIB (3072), KEEP_OVERLAYS (2),
#           ORIGIN_CONTAINER, ORIGIN_DIR, PUBLIC_BASE,
#           ORIGIN_SSH (host whose docker runs ORIGIN_CONTAINER, e.g. tokio1;
#                       without it docker runs locally),
#           ORIGIN_EXEC (command that runs its arguments on the origin),
#           CURL_BIN
#
# The overlay is uploaded under its content hash and verified through the
# public URL before the manifest moves, so browsers never see a manifest
# whose overlay is missing or different.
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
OVERLAY=${1:?usage: publish-origin.sh OVERLAY.cpio.gz}
CONTAINER=${ORIGIN_CONTAINER:-609e7a811f02}
ORIGIN_DIR=${ORIGIN_DIR:-/www/wwwroot/victoryang00.cn/mvvm-unkernel}
PUBLIC_BASE=${PUBLIC_BASE:-https://asplos.dev/mvvm-unkernel}
MEMORY_MIB=${MEMORY_MIB:-3072}
KEEP_OVERLAYS=${KEEP_OVERLAYS:-2}
CURL=${CURL_BIN:-curl}

# ssh hands the remote shell a single string, so every word is quoted
origin_ssh() {
  local cmd= arg
  for arg in docker exec -i "$CONTAINER" "$@"; do
    cmd+=" '${arg//\'/\'\\\'\'}'"
  done
  ssh -o BatchMode=yes -- "$ORIGIN_SSH" "$cmd"
}

if [[ -n ${ORIGIN_EXEC:-} ]]; then
  read -r -a ORIGIN <<< "$ORIGIN_EXEC"
elif [[ -n ${ORIGIN_SSH:-} ]]; then
  ORIGIN=(origin_ssh)
else
  ORIGIN=(docker exec -i "$CONTAINER")
fi

[[ -f $OVERLAY ]] || { printf '%s\n' "No such overlay: $OVERLAY" >&2; exit 1; }
[[ $KEEP_OVERLAYS =~ ^[1-9][0-9]*$ ]] || { printf '%s\n' "Invalid KEEP_OVERLAYS" >&2; exit 1; }
gzip -t -- "$OVERLAY"

SHA=$(sha256sum -- "$OVERLAY" | cut -d ' ' -f 1)
SIZE=$(stat -c '%s' -- "$OVERLAY")
NAME="overlay-$SHA.cpio.gz"

WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT

MANIFEST="$WORK/manifest.json"
SHA="$SHA" SIZE="$SIZE" NAME="$NAME" MEMORY_MIB="$MEMORY_MIB" \
  node --input-type=module -e '
    import { writeFileSync } from "node:fs";
    import { pathToFileURL } from "node:url";
    const [runtimePath, output] = process.argv.slice(1);
    const { UNKERNEL_VERSION, validateMvvmManifest } =
      await import(pathToFileURL(runtimePath).href);
    const env = process.env;
    const manifest = validateMvvmManifest({
      schema: 1,
      runtime: "mvvm-unkernel",
      overlay: `/mvvm-unkernel/${env.NAME}`,
      size: Number(env.SIZE),
      sha256: env.SHA,
      unkernelVersion: UNKERNEL_VERSION,
      memoryMiB: Number(env.MEMORY_MIB),
      mvvmCommit: env.MVVM_COMMIT ?? "",
      nodeVersion: env.NODE_VERSION ?? "",
      claudeVersion: env.CLAUDE_VERSION ?? "",
    });
    writeFileSync(output, `${JSON.stringify(manifest, null, 2)}\n`);
  ' "$ROOT/claude/src/mvvm-runtime.js" "$MANIFEST"

# put FILE NAME: atomic upload into ORIGIN_DIR
put() {
  "${ORIGIN[@]}" sh -c '
    set -e
    mkdir -p -- "$1"
    cat > "$1/.upload-$2"
    chmod 0644 "$1/.upload-$2"
    mv -f -- "$1/.upload-$2" "$1/$2"
  ' sh "$ORIGIN_DIR" "$2" < "$1"
}

public_sha() {
  "$CURL" -fsS --retry 2 -H 'Cache-Control: no-cache' "$PUBLIC_BASE/$1" \
    | sha256sum | cut -d ' ' -f 1
}

put "$OVERLAY" "$NAME"
if [[ $(public_sha "$NAME") != "$SHA" ]]; then
  printf '%s\n' "Public overlay does not match $SHA; manifest left unchanged" >&2
  exit 1
fi

put "$MANIFEST" manifest.json
if [[ $(public_sha manifest.json) != $(sha256sum -- "$MANIFEST" | cut -d ' ' -f 1) ]]; then
  printf '%s\n' "Public manifest does not match the uploaded one" >&2
  exit 1
fi

# keep the current overlay plus the newest KEEP_OVERLAYS-1 others: pages
# opened before this publish may still be fetching the previous one
"${ORIGIN[@]}" sh -c '
  cd -- "$1" || exit 0
  ls -1t -- overlay-*.cpio.gz 2>/dev/null | grep -vxF -- "$2" \
    | tail -n "+$3" | while IFS= read -r old; do rm -f -- "$old"; done
  rm -f -- probe.json
' sh "$ORIGIN_DIR" "$NAME" "$KEEP_OVERLAYS"

printf '%s\n' "Published MVVM overlay $SHA ($SIZE bytes)"
