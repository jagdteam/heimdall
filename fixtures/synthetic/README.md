# Synthetic fixtures

`testsrc-960x720-3s.h264`: raw H.264 Annex-B elementary stream (no container), 960x720, 30 fps, 3 seconds, baseline profile, IDR every 30 frames, SPS/PPS repeated before each IDR. Size 84268 bytes.

Made with ffmpeg:

```
ffmpeg -f lavfi -i testsrc=size=960x720:rate=30 -t 3 -c:v libx264 -profile:v baseline -pix_fmt yuv420p -g 30 -bsf:v h264_mp4toannexb -x264-params repeat-headers=1 -f h264 fixtures/synthetic/testsrc-960x720-3s.h264
```

Counts:

- Frames (`ffprobe -count_frames -select_streams v:0 -show_entries stream=nb_read_frames`): 90
- NAL types (count of start codes by `nal[0] & 0x1f`): type 1 (non-IDR slice) 87, type 5 (IDR slice) 3, type 6 (SEI) 1, type 7 (SPS) 3, type 8 (PPS) 3
- IDR frames: 3 (frames 0, 30, 60)

Real captures go to `fixtures/raw/` (gitignored), never here.
