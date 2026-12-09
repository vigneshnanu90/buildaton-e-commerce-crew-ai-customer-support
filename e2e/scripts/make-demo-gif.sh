#!/usr/bin/env bash
# Turns the recorded demo (e2e/demo-output/**/video.webm) into docs/demo/novashop-demo.mp4 (full quality)
# and docs/demo/novashop-demo.gif (plays inline in the README). Needs ffmpeg.
#   cd e2e && npx playwright test -c playwright.demo.config.ts && bash scripts/make-demo-gif.sh
set -euo pipefail
cd "$(dirname "$0")/.."
src=$(find demo-output -name "*.webm" | head -1)
[ -n "$src" ] || { echo "No recording in e2e/demo-output: run the demo first" >&2; exit 1; }
out=../docs/demo
mkdir -p "$out"
SPEED=${SPEED:-1.5}      # faster than real time; replies still read comfortably
WIDTH=${WIDTH:-760}
FPS=${FPS:-8}

ffmpeg -y -loglevel error -i "$src" -vf "setpts=PTS/$SPEED,scale=1440:-2" \
  -c:v libx264 -preset slow -crf 26 -pix_fmt yuv420p -movflags +faststart -an "$out/novashop-demo.mp4"

ffmpeg -y -loglevel error -i "$src" -vf "setpts=PTS/$SPEED,fps=$FPS,scale=$WIDTH:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" \
  "$out/novashop-demo.gif"

ls -la "$out"
