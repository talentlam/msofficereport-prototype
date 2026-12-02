#!/usr/bin/env bash
# Package the repository for hand-over. Run from anywhere inside a clone, on a clean, up-to-date main:
#   tools/handoff-bundle.sh [output-dir]
# Writes:
#   otpl-<commit>.zip     the source tree at HEAD (exactly what's committed: no node_modules, venvs or local data)
#   otpl-<commit>.bundle  the full git history in one file; restore with: git clone otpl-<commit>.bundle otpl
#   otpl-<commit>.sha256  checksums of both
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
out="${1:-.}"
mkdir -p "$out"
if [ -n "$(git status --porcelain)" ]; then
  echo "warning: uncommitted changes are NOT included (commit them first if they matter)" >&2
fi
rev="$(git rev-parse --short HEAD)"
git archive --format=zip --prefix="otpl/" -o "$out/otpl-$rev.zip" HEAD
git bundle create "$out/otpl-$rev.bundle" --all
( cd "$out" && sha256sum "otpl-$rev.zip" "otpl-$rev.bundle" > "otpl-$rev.sha256" )
git bundle verify "$out/otpl-$rev.bundle" >/dev/null
ls -l "$out"/otpl-"$rev".*
