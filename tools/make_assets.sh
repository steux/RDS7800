#!/bin/sh
# Regenerates every generated source in src/gen from the Python generators.
# Requires Python 3 with Pillow, and sprites7800 (tools7800) in the PATH.
set -e
HERE=$(cd "$(dirname "$0")/.." && pwd)
cd "$HERE"
python3 tools/gen_assets.py
(cd resources && sprites7800 tiles.yaml > ../src/gen/tiles.c && sprites7800 sprites.yaml > ../src/gen/sprites.c)
python3 tools/gen_tables.py
python3 tools/gen_dlbuf.py
python3 tools/build_tracks.py
