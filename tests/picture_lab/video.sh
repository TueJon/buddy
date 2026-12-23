# The way through today's video encoder, at 1280x720 per monitor: 0.2 s and 1.3 s after the whole screen changed.
# video.sh SCREENS OUT_EARLY OUT_LATE
set -e
mkdir -p "$2" "$3"; cp "$1/tasks.json" "$2"; cp "$1/tasks.json" "$3"; t=$(mktemp -d)
one() {
  s=$2; m=$3; n=$(( (s + 1) % $4 ))
  ffmpeg -v error -y -loop 1 -t 2 -framerate 15 -i "$1/s${n}m$m.png" -loop 1 -t 2 -framerate 15 -i "$1/s${s}m$m.png" -filter_complex \
    "[0][1]concat=n=2,scale=1280:720:flags=bilinear,format=yuv420p" "$t/$s$m.y4m"
  gst-launch-1.0 -q filesrc location="$t/$s$m.y4m" ! y4mdec ! vp8enc deadline=1 cpu-used=8 threads=3 keyframe-max-dist=25 target-bitrate=2200000 ! webmmux ! filesink location="$t/$s$m.webm"
  ffmpeg -v error -y -i "$t/$s$m.webm" -vf "select=eq(n\,33)" -frames:v 1 "$5/s${s}m$m.png"
  ffmpeg -v error -y -i "$t/$s$m.webm" -vf "select=eq(n\,50)" -frames:v 1 "$6/s${s}m$m.png"
}
count=$(ls "$1"/s*m0.png | wc -l)
for s in $(seq 0 $((count - 1))); do for m in 0 1 2; do one "$1" $s $m $count "$2" "$3" & done; wait; done
