#!/usr/bin/env bash
# The original updaters only understand the full ZIP. Bridge those installations once.
set -euo pipefail
archive=MahjongCopilot-windows-x64.zip
base="https://github.com/NiuYihan1999/MahjongCopilot/releases/download"
while read -r version digest; do
  prior="$RUNNER_TEMP/v$version.zip"
  curl --retry 3 -fsSL --proto '=https' --proto-redir '=https' "$base/v$version/$archive" -o "$prior"
  echo "$digest  $prior" | sha256sum --check -
  python scripts/build_patch.py "$prior" "dist/$archive" "dist/MahjongCopilot-patch-from-v$version.zip"
  rm "$prior"
done <<'BASES'
0.7.2 607ae124fc8f5cd032f44e5be8ef66a36dcc595cd09a42ca472f420510dfe92d
0.7.1 31aae2e1551a9711957ce4d53c3baa1221918cab1f40116eff07e487eccfa30e
0.7.0 fcd7b6e3dad0e8f87e4350eb92dca91bb435c9f7e4a418a284a9f7130286bad4
BASES
