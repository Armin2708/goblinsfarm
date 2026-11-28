#!/bin/bash
# Patch day, the mechanical part, in one command.
#
#   _build/patch_day.sh            # do nothing if the game has not moved on
#   _build/patch_day.sh --force    # rebuild from the files already fetched
#
# Reads the published client's build, and if it is newer than the local
# snapshot: fetches the game files, rebuilds and validates the tables, merges
# them into the site, writes the patch notes, rebuilds every page, runs the
# tests and regenerates the open data repository.
#
# It stops there. Nothing is committed or pushed: a new build has to be read
# first (validate.py's problem list, the patch notes, prose that quotes old
# numbers). The last lines it prints are the commands that publish.
#
# Expects the usual layout next to the site checkout:
#   coc-gamefiles/  coc-data-out/  clash-of-clans-data/
# or set GF_WORKSPACE to the folder that holds them.
set -euo pipefail

SITE="$(cd "$(dirname "$0")/.." && pwd)"
WS="${GF_WORKSPACE:-$(dirname "$SITE")}"
FILES="$WS/coc-gamefiles"; DATA="$WS/coc-data-out"; OPEN="$WS/clash-of-clans-data"
for d in "$FILES" "$DATA" "$OPEN"; do
  [ -d "$d" ] || { echo "missing $d (set GF_WORKSPACE)"; exit 1; }
done

version_of() { python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$1"; }

report="$(cd "$FILES" && python3 latest_fingerprint.py)"
echo "$report"
sha="$(printf '%s\n' "$report" | sed -n 's/^published client .* sha \([0-9a-f]\{40\}\)$/\1/p')"
[ -n "$sha" ] || { echo "could not read the published build"; exit 1; }
old="$(version_of "$FILES/fingerprint.json")"

if printf '%s\n' "$report" | grep -q '^up to date$' && [ "${1:-}" != "--force" ]; then
  echo "Nothing to do: the local snapshot is the published build."
  exit 0
fi

# The changelog and the sanity check both work by comparing old against new.
backup="$DATA/backup-$old-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$backup" && cp "$DATA"/*.json "$backup"/
echo "backed up the $old tables to $backup"

if [ "${1:-}" != "--force" ]; then
  (cd "$FILES" && ./fetch_assets.sh "$sha")
fi
new="$(version_of "$FILES/fingerprint.json")"

(cd "$DATA" && python3 build_gamedata.py && python3 validate.py)
cd "$SITE"
python3 _build/merge_data.py
python3 _build/changelog.py --since origin/main --version "$new" --previous "$old" --write
python3 _build/build.py
python3 _build/build.py --check
(cd _build && python3 -m unittest test_calculator test_patch_watch)
python3 _build/export_open_data.py --out "$OPEN"

cat <<DONE

Build $new is generated ($old before). Nothing is committed yet. Read first:
  - validate.py's output above: an empty table means a column was renamed
  - the new post in _build/data/patchnotes.json
  - prose that quotes old numbers: git diff _build/data | grep '^-' | less
Then publish, from a worktree of the site (never the shared checkout):
  git add -A && git commit -m "Data: game build $new" && git push origin HEAD:main
  cd "$OPEN" && git add -A && git commit -m "Game build $new" && git push
DONE
