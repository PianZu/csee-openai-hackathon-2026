#!/bin/sh
# Checks of the main demo (video 4): size, frame rate, length, loudness, and a contact sheet (one frame every 4 s).
#   sh demo/v4/check.sh
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
V=$ROOT/demo/out/v4-agnes-demo.mp4
OUTDIR=$ROOT/demo/build/v4
ffprobe -v error -select_streams v:0 -show_entries stream=width,height,r_frame_rate -of csv=p=0 "$V"
ffprobe -v error -show_entries format=duration -of csv=p=0 "$V"
ffmpeg -hide_banner -nostats -i "$V" -af ebur128=peak=true -f null - 2>&1 | grep -A12 Summary | grep -E "I:|LRA:|Peak:"
ffmpeg -v error -y -i "$V" -vf "fps=1/4,scale=480:-1,tile=6x5" -frames:v 1 "$OUTDIR/contact.png"
echo "contact sheet: $OUTDIR/contact.png"
