# drone

The ungraded demo: a Ryze Tello flown from a laptop with no GPS, shown on a self-hosted TAK map in iTAK and ATAK-CIV. It is not part of the graded CS244P device, and it is kept in this folder so the node stays clean.

Vision work here starts once the Progress Report is in (2026-11-13), and the rest of step 7 once the full vertical slice (step 5) runs end to end on our own bench from a fresh clone (decision 0011 in the team brain). The parts below are the first plan; decision 0007 in the team brain replaces their order, and this file will be updated to match:

1. `recorder/`: records the Tello's video and state packet (attitude, height, range to floor, barometer) with djitellopy. Recordings go in `recorder/recordings/`, which git ignores.
2. The TAK server: FreeTAKServer in Docker, in `infra/`.
3. `publish/`: sends the drone, the node, and detected people to the TAK map as Cursor on Target messages with pytak.
4. `slam/`: monocular ORB-SLAM3 in Docker for the drone's pose, scaled by the Tello's range sensor.
5. `perception/`: YOLOv8 people detection, with each person placed on the floor plane.

Step 7 also gives this folder its own Python 3.11+ virtualenv and `pyproject.toml`, like `server/`.
