"""The beacon finder (HMDL-93): finds the node's two LEDs, which blink together
at 2 Hz while the node is armed, in the Tello's front camera picture, so
Gjallarhorn's Home mode can turn the drone toward the node. tee shares the
relay's video with SLAM, finder is the pure picture logic, live sends signed
results to Gjallarhorn, and offline checks a recorded flight."""
