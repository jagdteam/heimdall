# ORB-SLAM3 monocular runner

A headless ORB-SLAM3 build for the Tello video. It reads raw frames on stdin and writes the camera pose and map points as JSON lines on stdout. No GUI is opened.

## Build

```
docker build -t heimdall-orbslam3 drone/slam/orbslam3
```

The image builds ORB-SLAM3 and Pangolin from source on Ubuntu 22.04 (arm64 or amd64), so the first build takes a while. Pinned upstream commits:

| Project | Commit |
| --- | --- |
| ORB-SLAM3 (UZ-SLAMLab/ORB_SLAM3, master) | `4452a3c4ab75b1cde34e5505a36ec3f9edcdc4c4` |
| Pangolin (tag v0.8) | `aff6883c83f3fd7e8268a9715e84266c42e2efe3` |

ORB-SLAM3 itself builds with `-j2` (`-j4` ran out of memory on Tracking.cc in an 8 GB Docker VM); everything else uses at most `-j4`.

## Run on a recording

```
ffmpeg -loglevel error -i clip.mp4 -f rawvideo -pix_fmt bgr24 -r 30 - \
  | docker run --rm -i heimdall-orbslam3 \
      /opt/heimdall/ORBvoc.txt /opt/heimdall/tello.yaml 960 720 30 > out.jsonl
```

The runner's arguments are `runner <vocabulary> <settings yaml> <width> <height> <fps>`. The image's default command already passes the paths above with 960 720 30. To use another settings file, mount it with `-v` and pass its path.

## Protocol

stdin: frames back to back, each exactly `width*height*3` bytes, BGR24 (what `ffmpeg -f rawvideo -pix_fmt bgr24` emits). The timestamp of frame i is `i / fps`. EOF ends the run; the system then shuts down cleanly and the runner exits with code 0.

stdout carries JSON lines only. One line per frame:

```
{"i":<frame>,"t":<seconds>,"state":"<state>","pose":[16 numbers] or null}
```

`state` is one of `NO_IMAGES_YET`, `NOT_INITIALIZED`, `OK`, `RECENTLY_LOST`, `LOST`, `OK_KLT`. `pose` is the camera-to-world 4x4 matrix Twc in row-major order, or `null` when not tracking. The map scale is arbitrary (monocular).

Every 15 frames, and once at EOF, a points line:

```
{"i":<frame>,"points":[[x,y,z],...]}
```

These are the active map's good map points in world coordinates, capped at 20000. ORB-SLAM3's own banner and logs go to stderr.

## Camera numbers are approximate

`tello.yaml` uses fx=fy=920, cx=480, cy=360 and zero distortion. These are placeholders, not a calibration. They will be replaced by the camera model from HMDL-84.
