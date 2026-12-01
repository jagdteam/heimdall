"""Tests for the Rerun side of the room map: what gets logged where when
ORB-SLAM3 starts a new map. The viewer's stream is swapped for one that keeps
what it is given, so no Rerun viewer is needed."""

import numpy as np
import pytest
import rerun as rr

from heimdall_drone.slam.protocol import FrameResult, MapPoints
from heimdall_drone.slam.viewer import SlamViewer


class KeptStream:
    """Stands in for a Rerun RecordingStream and keeps every (path, archetype) logged."""

    def __init__(self) -> None:
        """Starts empty."""
        self.logged: list[tuple[str, object]] = []
        self.blueprints: list = []

    def log(self, path: str, *archetypes, static: bool = False) -> None:
        """Keeps each archetype with its path."""
        self.logged.extend((path, archetype) for archetype in archetypes)

    def set_time(self, *args, **kwargs) -> None:
        """Time is not checked here."""

    def send_blueprint(self, blueprint, **kwargs) -> None:
        """Keeps each screen layout sent."""
        self.blueprints.append(blueprint)

    def flush(self) -> None:
        """Nothing to flush."""

    def disconnect(self) -> None:
        """Nothing to disconnect."""

    def at(self, path: str, kind: type) -> list:
        """Everything of one archetype logged at path, in order."""
        return [a for p, a in self.logged if p == path and isinstance(a, kind)]


def texts(archetypes: list) -> list[str]:
    """The text of each TextLog or TextDocument."""
    return [a.text.as_arrow_array().to_pylist()[0] for a in archetypes]


def viewer_with_kept_stream(tmp_path, fps: float = 30.0) -> tuple[SlamViewer, KeptStream]:
    """A viewer saving to a file, then given a KeptStream to log into."""
    viewer = SlamViewer(96, 72, fps, tmp_path / "v.rrd")
    stream = KeptStream()
    viewer._stream = stream
    return viewer, stream


def ok(index: int, x: float, map_id: int | None) -> FrameResult:
    """An OK frame with the camera at (x, 0, 0)."""
    pose = np.eye(4)
    pose[0, 3] = x
    return FrameResult(index, index / 30, "OK", pose, map_id)


def test_a_new_map_clears_the_old_path_and_points(tmp_path):
    """When the map id changes, the old map's path and points are cleared, a
    note says why, and the path starts again from the new map's poses."""
    viewer, stream = viewer_with_kept_stream(tmp_path)
    for i in range(20):
        viewer.log_result(ok(i, 0.1 * i, 0))
    viewer.log_map(MapPoints(14, np.ones((5, 3)), 0))
    for i in range(20, 40):
        viewer.log_result(ok(i, 5.0 + 0.1 * i, 1))
    assert len(stream.at("world/path", rr.Clear)) == 1
    assert len(stream.at("world/map", rr.Clear)) == 1
    assert texts(stream.at("slam/maps", rr.TextLog)) == [
        "new map 1: tracking was lost, starting over"
    ]
    last_path = stream.at("world/path", rr.LineStrips3D)[-1]
    xs = [p[0] for p in last_path.strips.as_arrow_array().to_pylist()[0]]
    assert min(xs) >= 5.0


def test_the_same_map_all_along_clears_nothing(tmp_path):
    """No map change, no Clear, and an older runner (no map id) never clears."""
    viewer, stream = viewer_with_kept_stream(tmp_path)
    for i in range(10):
        viewer.log_result(ok(i, 0.1 * i, 0))
    for i in range(10, 20):
        viewer.log_result(ok(i, 0.1 * i, None))
    assert stream.at("world/path", rr.Clear) == []
    assert stream.at("world/map", rr.Clear) == []


def test_points_from_a_map_that_is_no_longer_current_are_not_shown(tmp_path):
    """A map line for map 0 arriving after map 1 started would put the old map back."""
    viewer, stream = viewer_with_kept_stream(tmp_path)
    viewer.log_result(ok(0, 0.0, 0))
    viewer.log_result(ok(1, 0.0, 1))
    viewer.log_map(MapPoints(1, np.ones((5, 3)), 0))
    viewer.log_map(MapPoints(1, np.ones((3, 3)), 1))
    shown = stream.at("world/map", rr.Points3D)
    assert len(shown) == 1
    assert len(shown[0].positions.as_arrow_array()) == 3


def test_the_status_panel_changes_only_when_the_status_does(tmp_path):
    """Starting, then tracking, then lost after more than 1 s, then tracking:
    four status documents for 70 frames."""
    from heimdall_drone.slam.status import LOST, STARTING, TRACKING

    viewer, stream = viewer_with_kept_stream(tmp_path)
    states = ["NOT_INITIALIZED"] * 3 + ["OK"] * 10 + ["LOST"] * 45 + ["OK"] * 12
    for index, state in enumerate(states):
        pose = np.eye(4) if state == "OK" else None
        viewer.log_result(FrameResult(index, index / 30, state, pose, 0))
    shown = texts(stream.at("slam/status", rr.TextDocument))
    assert all(text.startswith("# ") for text in shown)
    assert [text.removeprefix("# ") for text in shown] == [STARTING, TRACKING, LOST, TRACKING]


def views(container) -> list:
    """Every view in a layout container, depth first."""
    found = []
    for part in container.contents:
        found.extend(views(part) if hasattr(part, "kind") else [part])
    return found


def test_the_screen_shows_the_map_large_with_status_camera_and_tracking_beside_it():
    """The 3D map takes three quarters of the width; beside it, the status, the
    drone's camera and the share of frames tracked. The per-frame state log is
    left off the screen, and Rerun's side panels are collapsed."""
    import rerun.blueprint as rrb

    from heimdall_drone.slam.viewer import room_map_layout

    layout = room_map_layout()
    assert layout.collapse_panels
    root = layout.root_container
    assert isinstance(root, rrb.Horizontal)
    shares = list(root.column_shares)
    assert shares[0] / sum(shares) >= 0.7
    map_view = root.contents[0]
    assert isinstance(map_view, rrb.Spatial3DView)
    assert str(map_view.origin) == "world"
    beside = {str(view.origin): type(view) for view in views(root.contents[1])}
    assert beside == {
        "slam/status": rrb.TextDocumentView,
        "world/camera/image": rrb.Spatial2DView,
        "slam/tracked_percent": rrb.TimeSeriesView,
    }
    assert "slam/state" not in {str(view.origin) for view in views(root)}


def colours(points: rr.Points3D) -> list[tuple[int, int, int]]:
    """Each point's colour as (r, g, b)."""
    packed = points.colors.as_arrow_array().to_pylist()
    return [((c >> 24) & 255, (c >> 16) & 255, (c >> 8) & 255) for c in packed]


def test_map_points_are_coloured_from_low_to_high(tmp_path):
    """Up is the camera's up (its y axis points down): the lowest point gets
    the low colour and the highest the high colour."""
    from heimdall_drone.slam.viewer import HIGH_COLOUR, LOW_COLOUR

    viewer, stream = viewer_with_kept_stream(tmp_path)
    viewer.log_result(ok(0, 0.0, 0))
    points = np.array([[0.0, 1.0, 2.0], [0.0, 0.0, 2.0], [0.0, -1.0, 2.0]])
    viewer.log_map(MapPoints(0, points, 0))
    shown = colours(stream.at("world/map", rr.Points3D)[-1])
    assert shown[0] == LOW_COLOUR
    assert shown[2] == HIGH_COLOUR
    assert shown[1] not in (LOW_COLOUR, HIGH_COLOUR)


def test_the_map_in_metres_lays_a_grid_on_the_floor(tmp_path):
    """With the map's up and the Tello's height at the map's origin, the
    metres view sends a layout whose 3D grid lies on the floor: the plane
    1.2 m below the origin along up."""
    viewer, stream = viewer_with_kept_stream(tmp_path)
    poses = [ok(i, 0.1 * i, 0).pose for i in range(5)]
    up = np.array([0.0, -1.0, 0.0])
    viewer.log_in_metres(2.0, poses, None, "in metres", up=up, offset_m=1.2)
    assert len(stream.blueprints) == 1
    map_view = stream.blueprints[-1].root_container.contents[0]
    grid = map_view.properties["LineGrid3D"]
    assert grid.visible.as_arrow_array().to_pylist() == [True]
    normal_and_distance = grid.plane.as_arrow_array().to_pylist()[0]
    assert normal_and_distance == pytest.approx([0.0, -1.0, 0.0, -1.2])


def test_the_map_in_metres_scales_path_points_and_camera_and_adds_a_1_m_bar(tmp_path):
    """After a scale fit, the path, the points and the camera are shown times
    the scale, with a 1 m bar at the path's start and a note."""
    viewer, stream = viewer_with_kept_stream(tmp_path)
    poses = [ok(i, 0.1 * i, 0).pose for i in range(5)]
    points = MapPoints(4, np.array([[1.0, 2.0, 3.0]]), 0)
    viewer.log_in_metres(2.0, poses, points, "in metres")
    path = stream.at("world/path", rr.LineStrips3D)[-1].strips.as_arrow_array().to_pylist()[0]
    assert [p[0] for p in path] == pytest.approx([0.0, 0.2, 0.4, 0.6, 0.8])
    shown = stream.at("world/map", rr.Points3D)[-1].positions.as_arrow_array().to_pylist()
    assert shown[0] == pytest.approx([2.0, 4.0, 6.0])
    camera = stream.at("world/camera", rr.Transform3D)[-1]
    assert camera.translation.as_arrow_array().to_pylist()[0] == pytest.approx([0.8, 0.0, 0.0])
    bar = stream.at("world/scale_bar", rr.LineStrips3D)[-1]
    assert bar.labels.as_arrow_array().to_pylist() == ["1 m"]
    assert texts(stream.at("slam/maps", rr.TextLog)) == ["in metres"]
