#!/bin/sh
# Render mock UI states with headless Edge into shots/
E="/c/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"
ROOT="$(cd "$(dirname "$0")/.." && pwd -W)"
OUT="$ROOT/shots"; URL="file:///$ROOT/web/index.html"
shot() { "$E" --headless=new --disable-gpu --hide-scrollbars --allow-file-access-from-files --virtual-time-budget=5000 --window-size=$2 --screenshot="$OUT/$1.png" "$URL#$3" 2>/dev/null; }
nshot() { "$E" --headless=new --disable-gpu --hide-scrollbars --allow-file-access-from-files --virtual-time-budget=5000 --window-size=600,800 --screenshot="$OUT/$1.png" "file:///$ROOT/tools/frame.html#$2" 2>/dev/null; python -c "from PIL import Image;import sys;Image.open(sys.argv[1]).crop((0,0,390,800)).save(sys.argv[1])" "$OUT/$1.png"; }
shot wide-disconnected 1200,760 x
shot wide-connected 1200,760 connected
shot wide-connecting 1200,760 connecting
shot wide-ember-connected 1200,760 connected-us-theme-ember
shot wide-glacier-connected 1200,760 connected-theme-glacier
shot wide-moss-connected 1200,760 connected-theme-moss
shot wide-midnight-connected 1200,760 connected-theme-midnight
shot wide-rose-connected 1200,760 connected-theme-rose
shot wide-speed 1200,760 speed
shot wide-speed-done 1200,760 connected-speedrun
shot wide-settings 1200,760 settings
shot wide-themes 1200,760 themes
shot wide-themes-rose 1200,760 themes-theme-rose
nshot narrow-disconnected x
nshot narrow-connected connected
nshot narrow-speed speedrun
nshot narrow-locations locations
nshot narrow-settings settings
