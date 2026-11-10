# drone

The ungraded demo: a Ryze Tello flown from a laptop with no GPS, shown on a self-hosted TAK map in iTAK and ATAK-CIV. It is not part of the graded CS244P device, and it is kept in this folder so the node stays clean.

Nothing here is touched until the vertical slice (step 5) passes. Then step 7 adds, in this order:

1. `recorder/`: records the Tello's video and state packet (attitude, height, range to floor, barometer) with djitellopy. Recordings go in `recorder/recordings/`, which git ignores.
2. The TAK server: FreeTAKServer in Docker, in `infra/`.
3. `publish/`: sends the drone, the node, and detected people to the TAK map as Cursor on Target messages with pytak.
4. `slam/`: monocular ORB-SLAM3 in Docker for the drone's pose, scaled by the Tello's range sensor.
5. `perception/`: YOLOv8 people detection, with each person placed on the floor plane.

Since HMDL-14, `gjallarhorn/` is the only program that connects to the Tello. The recorder and everything else here read the drone's data and video from Gjallarhorn instead of connecting with djitellopy. How they connect is still being agreed with giuseppi.

Step 7 also gives this folder its own Python 3.11+ virtualenv and `pyproject.toml`, like `server/`.
