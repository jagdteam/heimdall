"""What the floor demo shows in Rerun (decision 0008; the scan view in
architecture/drone-demo.md in the team brain): the video with a box on each
person, and a side panel with the people count, the drone's true height
(labelled as not corrected when it is not), the node's state, the ceiling
alert, and "server lost".

REJECTED and TAMPER are loud: a heading of their own, ahead of everything else
in the panel. The laptop shows what the server said and never works out a node
state, a correction, or an alert itself.
"""

import numpy as np
import rerun as rr
import rerun.blueprint as rrb

from heimdall_drone.feed_state import Shown
from heimdall_drone.people import Person

# Rerun entities: the video, the boxes drawn over it, and the side panel.
VIDEO, PEOPLE, PANEL = "video", "video/people", "panel"
# People in orange (architecture/drone-demo.md), as red, green, blue.
ORANGE = (255, 140, 0)
# JPEG quality of the video sent to the viewer: the picture is for the eye, and
# the people count runs on the full frame.
JPEG_QUALITY = 80
# How the schema's node states read on screen. REJECTED and TAMPER are the loud ones.
NODE_WORDS = {
    "rejecting": "REJECTED",
    "tamper": "TAMPER",
    "stale": "STALE",
    "unarmed": "UNARMED",
    "ok": "OK",
}
LOUD = ("rejecting", "tamper")


def panel_markdown(shown: Shown, people: int | None) -> str:
    """The side panel as Markdown: loud lines first (a node that is REJECTED or
    TAMPER, the ceiling alert), then the people count, the height, and the node's state."""
    lines = []
    if shown.node_state in LOUD:
        lines.append(f"# !!! NODE {NODE_WORDS[shown.node_state]} !!!")
    height = shown.height
    if height is not None and height.ceiling_alert:
        lines.append(f"# CEILING ALERT: {height.ceiling_margin_m:.2f} m left")
    lines.append(f"## People: {'-' if people is None else people}")
    if height is None:
        lines.append("## Height: none (on the ground, or no drone state)")
    elif height.corrected:
        lines.append(f"## Height: {height.alt_m:.2f} m (corrected)")
    else:
        lines.append(f"## Height: {height.alt_m:.2f} m NOT CORRECTED")
    if shown.server_lost:
        lines.append("## SERVER LOST: no node state from the server, heights not corrected")
    else:
        lines.append(f"## Node: {NODE_WORDS[shown.node_state or 'ok']}{_age(shown.node_age_s)}")
    return "\n\n".join(lines)


def _age(age_s: float | None) -> str:
    """How old the node's newest reading was, as ' (reading 2.3 s old)', or nothing."""
    return "" if age_s is None else f" (reading {age_s:.1f} s old)"


def blueprint() -> rrb.Blueprint:
    """The viewer's layout: the video large, the side panel beside it."""
    return rrb.Blueprint(
        rrb.Horizontal(
            rrb.Spatial2DView(origin=VIDEO, name="Tello"),
            rrb.TextDocumentView(origin=PANEL, name="Status"),
            column_shares=[3, 1],
        ),
        rrb.BlueprintPanel(state="collapsed"),
        rrb.SelectionPanel(state="collapsed"),
        rrb.TimePanel(state="collapsed"),
    )


class Display:
    """Logs each frame, its boxes, and the side panel to a Rerun recording."""

    def __init__(self, stream: rr.RecordingStream) -> None:
        """Logs to stream, which the caller made (a spawned viewer, a file, or
        memory for a test)."""
        self._stream = stream

    def show(self, time_s: float, image: np.ndarray, people: list[Person], shown: Shown) -> None:
        """Shows one moment: image (BGR, the size the boxes are in), a box on
        each of people, and the panel for shown. time_s is the frame's wall
        clock time, so the timeline reads in real time."""
        self._stream.set_time("time", timestamp=time_s)
        video = rr.Image(image, color_model="BGR").compress(jpeg_quality=JPEG_QUALITY)
        self._stream.log(VIDEO, video)
        self._stream.log(PEOPLE, self._boxes(people))
        text = rr.TextDocument(panel_markdown(shown, len(people)), media_type=rr.MediaType.MARKDOWN)
        self._stream.log(PANEL, text)

    @staticmethod
    def _boxes(people: list[Person]) -> rr.Boxes2D:
        """A box labelled with each person's number, in orange. An empty list
        gives no boxes, which clears the last frame's."""
        boxes = np.array([person.box for person in people], dtype=np.float32).reshape(-1, 4)
        return rr.Boxes2D(
            array=boxes,
            array_format=rr.Box2DFormat.XYXY,
            labels=[f"person {person.number}" for person in people],
            colors=[ORANGE] * len(people),
        )
