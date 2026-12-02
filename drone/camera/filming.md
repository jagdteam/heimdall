# Filming the calibration clip

How to record the one clip the camera calibration needs (`README.md` in this folder covers the command). It takes about 15 minutes, and the drone never takes off: it sits on the table while someone moves a printed checkerboard in front of its camera.

## What you need

- The Tello, charged, and a laptop with Gjallarhorn (`gjallarhorn/README.md`).
- A printed checkerboard of **10 by 7 squares** (9 by 6 inner corners), squares 25 mm. The calib.io pattern generator makes one: Checkerboard, 7 rows, 10 columns, 25 mm squares, on Letter or A4.
- Print it at 100% ("Actual size", not "Fit to page"), on matte paper if you have it.
- Something flat and stiff to tape it to: a clipboard, foam board, or a hardcover book. The paper must not bend or bubble.
- A ruler.

## Before you film

1. Count the squares: 10 across, 7 down. A board with a different count will not be found.
2. Measure one square with the ruler, to the half millimetre, across several squares (for example 4 squares and divide by 4). Write the number down; the calibration needs it, and printers often scale a little.
3. Leave a white margin of at least one square around the board; tape only on the margin.
4. Pick a spot with even light: no window behind the board, no lamp glaring off the paper.
5. Nobody else needs to be in the shot. If someone will be in view, ask them first (decision 0009 in the team brain).

## The session

1. Put the Tello on the table, camera facing the open space where you will hold the board. It stays there for the whole clip, motors off.
2. Start Gjallarhorn and connect over the Tello's Wi-Fi. Press **Video** and check the picture shows (the drone-on-the-table check, decision 0022). No takeoff.
3. Keep it short: the Tello gets hot sitting on with its motors off. If it warns about temperature, stop, let it cool, and record again.
4. With Video on, Gjallarhorn records `flight-<date>-<time>.mp4` next to its flight log. Pressing Video again stops it.

## The shots (one clip, 45 to 60 seconds)

Hold the board 0.3 to 0.6 m from the camera so it fills about a third to half of the picture. Move **slowly**: a blurred board is skipped. Watch the Gjallarhorn picture as you go.

1. **Centre, flat (5 s):** board facing the camera, in the middle.
2. **Corners (20 s):** slide it into each of the four corners of the picture and hold about 2 s in each, then along the top, bottom, left, and right edges. This matters most: the lens bends the picture most at the edges.
3. **Tilts (15 s):** in the middle, tilt the board left, right, up, and down by about 30 to 40 degrees, holding each about 2 s. Really tilt it: a board kept nearly face-on gives a tiny error with a wrong focal length, and the calibration refuses it.
4. **Distance (10 s):** move it closer (about 0.3 m) and further (about 0.6 m), tilted a little, in a few places in the picture.

Every view only counts if the **whole board** is in the picture, so near the edges keep all of it just inside the frame.

## After filming

1. Press Video to stop. Find the MP4 next to the flight log (Gjallarhorn's `flight-logs` folder, or the folder set in `GJALLARHORN_LOG_DIR`).
2. Put the MP4 in the team Drive's recordings folder (decision 0009). It never goes in git.
3. Run the calibration from `drone/`, with the square size you measured:

       .venv/bin/python -m heimdall_drone.calibration --file flight-<date>-<time>.mp4 --pattern 9x6 --square-mm <measured> --out camera/tello.json

   On Windows the start is `.venv\Scripts\python` instead of `.venv/bin/python`. It reads the whole clip and calibrates from every view where the board moved.

4. Check the result:
   - **It wrote the file** (exit 0, every check passed) and used **20 views or more**: done. Make the side-by-side picture (`README.md`, "Checking it by eye") and look at it; door frames and table edges should be straight on the right side.
   - **"the reprojection error is ... not under 0.5 px"**: film again, slower, with more time in the corners.
   - **"the focal length moves ...%"** or **"tilted 30 degrees or more in only ... views"**: the board stayed too face-on. Film again with real 30 to 40 degree tilts, held still for a second or two each.
   - **"too few views"**: the board was not found. Check the square count, the light, and that the whole board was in view.
5. Share the result line, the side-by-side picture, and the Drive link in `#heimdall`. Only `camera/tello.json` is committed, never the clip.

## If something goes wrong

| What you see | Likely cause | Fix |
|---|---|---|
| "too few views" | wrong square count, glare, or the board cut off by the edge | count 10 by 7, move out of the glare, keep the whole board in view |
| Error over 0.5 px | blur, or a bent board | move slower, tape the paper flatter |
| Few views from a long clip | the board barely moved | cover the corners and tilts, not just the middle |
| "the focal length moves" or "tilted ... in only" | the board stayed nearly face-on | tilt it 30 to 40 degrees each way and hold each tilt still |
| The picture freezes in Gjallarhorn | the Tello overheated or the Wi-Fi dropped | stop, let it cool, reconnect, record a new clip |
