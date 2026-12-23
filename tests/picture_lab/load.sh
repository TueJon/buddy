# CPU seconds of a 5 fps capture of three 1920x1080 monitors for 10 s, and of one sharp still.
cpu() { /usr/bin/time -f "$1: %U s user + %S s system in %e s" "${@:2}" >/dev/null; }
src="videotestsrc is-live=true pattern=ball num-buffers=300 ! video/x-raw,format=BGRx,width=1920,height=1080,framerate=30/1"
three() { for i in 1 2 3; do printf '%s ! %s ' "$src" "$1"; done; }
enc="vp8enc deadline=1 cpu-used=8 target-bitrate"
cpu "source alone" gst-launch-1.0 -q $(three "videorate ! video/x-raw,framerate=15/1 ! fakesink")
cpu "today, 720 wide VP8" gst-launch-1.0 -q $(three "videorate ! video/x-raw,framerate=15/1 ! videoconvertscale ! video/x-raw,format=I420,width=720,height=404 ! $enc=2200000 ! fakesink")
cpu "full size VP8" gst-launch-1.0 -q $(three "videorate ! video/x-raw,framerate=15/1 ! videoconvertscale ! video/x-raw,format=I420,width=1920,height=1080 ! $enc=6000000 ! fakesink")
