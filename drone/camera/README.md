# Tello camera model

This folder holds the Tello's camera calibration, `tello.json`, made by
`heimdall_drone.calibration` from a clip of a printed checkerboard. The Tello's
lens bends straight lines outward (barrel distortion), and the people, depth and
map steps need frames with that bending taken out. `tello.json` is not here
until it has been made from a real clip.

## Making it

From `drone/`, with the clip of the board:

    python -m heimdall_drone.calibration --file clip.mp4 --pattern 9x6 --square-mm 25 \
        --out camera/tello.json [--every 10]

- `--pattern` is the board's inner corners, columns by rows. A board of 10 x 7
  squares has 9x6.
- `--square-mm` is the side of one printed square, measured with a ruler.
- `--every` looks at every Nth frame (default 10); frames where the board
  barely moved from the last kept view are left out. Every other view is used:
  a clip spends only moments tilted, and picking a subset of views can drop
  exactly those. Johnny's 79 s clip of 2026-11-30 gave 167 views and took 10 s.

It prints one line, like `calibrated from 167 views of 2360 frames, rms
reprojection error 0.33 px, focal length 941 px (moves up to 0.9% on half the views),
board tilted 30 degrees or more in 13 views (most 36), wrote camera/tello.json`.

A low error alone does not prove the model: a board kept nearly face-on fits
almost any focal length with a tiny error. So it writes the file only when all
three checks pass (decision 0007, step 2):

- the error is under 0.5 px;
- refitting on alternate views, and on the first and second half of the clip,
  keeps the focal length within 5% of the one from all views;
- at least 3 views show the board tilted 30 degrees or more from face-on.

Otherwise it says which checks failed, writes nothing, and exits 1. It also exits
1 when the board was found in fewer than 10 views, and 2 on a bad option.

## What to film

`filming.md` is the step-by-step for the recording session. In short:

- A flat, rigid board (a printout glued to a clipboard or foam board, not
  curled paper), with a white margin around the squares, 25 mm squares or larger.
- The Tello's own camera, in the video mode and resolution it will fly in; the
  model only fits frames of that size.
- The board filling a third to half of the frame, about 0.3 to 0.6 m away, in
  even light with no glare on the print.
- Slowly, for 30 to 60 seconds: move the board (or the Tello) through the middle
  and into every corner of the frame, and tilt it up to 30 to 40 degrees each
  way, so the corners and edges are covered, where the bending is strongest.
- The whole board in view in each view you want counted; a board cut off by the
  frame edge is skipped.

## Checking it by eye

The error number says the fit is tight on the board; this shows whether it
looks right. Pick a frame of a clip with straight edges in it (the board, a door
frame, a tabletop):

    python -m heimdall_drone.undistort --file clip.mp4 --model camera/tello.json \
        --frame 120 --out check.png

It saves one PNG with the frame as it came on the left and the corrected frame on
the right, and prints `frame 120 of clip.mp4, 960x720, saved check.png`. Straight
edges that curve outward on the left should be straight on the right. `--frame`
counts from 0 and defaults to 0. It exits 1 when the clip or model is missing,
the frame is past the clip's end, or the clip's frame size is not the model's.

## The file

`tello.json` is plain JSON with keys always in this order:

| Key | Meaning |
| --- | --- |
| `width`, `height` | the image size in pixels the model holds for |
| `camera_matrix` | 3x3 as rows: `[[fx, 0, cx], [0, fy, cy], [0, 0, 1]]`, in pixels |
| `distortion` | `[k1, k2, p1, p2, k3]`: radial, tangential, radial (k3 is held at 0) |
| `rms_px` | root mean square reprojection error, in pixels |
| `views` | how many views of the board were used |
| `pattern` | `[columns, rows]` of inner corners |
| `square_mm` | the side of one square, in mm |

## Using it

    from pathlib import Path
    from heimdall_drone.camera_model import CameraModel, Undistorter

    undistorter = Undistorter(CameraModel.load(Path("camera/tello.json")))
    straight = undistorter.undistort(frame.bgr())

The remap tables are made once, when the `Undistorter` is made. A frame of any
other size than the model's is refused with an error. The undistorted frames
have their own camera matrix, `undistorter.camera_matrix`; use that one, not the
one in the file, for anything measured on them. With the default `alpha=0` they
are cropped to the pixels that are all real; `alpha=1` keeps every source pixel
with black edges.
