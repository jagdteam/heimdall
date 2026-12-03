"""The Rerun side: the camera, its path, the map points, the video, and the
tracking state, logged on a time line made from the frame index. Written for
Rerun 0.44 (pinned in pyproject.toml, since its API changes every minor)."""

import logging
import shutil
import sys
import threading
from pathlib import Path

import numpy as np
import rerun as rr

from heimdall_drone.slam.protocol import OK_STATE, FrameResult, MapPoints
from heimdall_drone.slam.screen import (
    FRUSTUM_COLOUR,
    PATH_COLOUR,
    floor_grid,
    height_colours,
    room_map_layout,
)
from heimdall_drone.slam.status import LockStatus

log = logging.getLogger(__name__)

# Up in ORB-SLAM3's map before any pose says otherwise: its y axis points down.
DEFAULT_UP = np.array([0.0, -1.0, 0.0])


# The Tello's picture size, and a focal length and centre that are only a rough
# guess (the real calibration is in drone/camera). Enough to draw the frustum.
APPROX_FOCAL_PX = 920.0
# The path is re-logged in full after this many posed frames, so a long run
# does not log n points n times over.
PATH_EVERY = 10
# JPEG quality of the video frames in the viewer and the .rrd file.
JPEG_QUALITY = 75
# Map points are drawn this big, in screen points, so they stay visible at any zoom.
POINT_RADIUS_UI = 2.5


class SlamViewer:
    """Logs a SLAM session to Rerun: opens the viewer, or with rrd_path saves a
    file instead. Methods can be called from different threads; each call sets
    its time and logs under one lock, since Rerun keeps the time per thread."""

    def __init__(self, width: int, height: int, fps: float, rrd_path: Path | None) -> None:
        """Starts a recording and its sink, and logs the fixed things once: the
        world's axes (x right, y down, z forward, as ORB-SLAM3 has them), and
        the approximate pinhole camera."""
        self._fps = fps
        self._lock = threading.Lock()
        self._path: list[list[float]] = []
        self._posed = 0
        # The map the path and points on screen belong to (None until a
        # runner that names its maps says).
        self._map_id: int | None = None
        # The status line for whoever holds or flies the drone (slam/status).
        self._status = LockStatus()
        # Frames whose result came, how many were OK, and the newest frame's index.
        self._seen = self._ok = self._last_index = 0
        # The sum of the posed cameras' up directions, for colouring points by
        # height while the map has no metres yet.
        self._up_sum = np.zeros(3)
        self._stream = rr.RecordingStream("heimdall_room_map")
        layout = room_map_layout()
        if rrd_path is None:
            # rr.spawn, not RecordingStream.spawn: only rr.spawn takes the
            # viewer's path (rerun 0.44).
            rr.spawn(
                executable_path=self._viewer_executable(),
                recording=self._stream,
                default_blueprint=layout,
            )
        else:
            self._stream.save(rrd_path, default_blueprint=layout)
        self._stream.log("world", rr.ViewCoordinates.RDF, static=True)
        self._stream.log(
            "world/camera/image",
            rr.Pinhole(
                focal_length=APPROX_FOCAL_PX,
                principal_point=[width / 2, height / 2],
                resolution=[width, height],
                camera_xyz=rr.ViewCoordinates.RDF,
                image_plane_distance=0.3,
                color=FRUSTUM_COLOUR,
            ),
            static=True,
        )
        self._stream.log(
            "slam/pinhole_note",
            rr.TextLog(
                "the camera frustum uses an approximate pinhole (fx=fy=920), not calibrated"
            ),
            static=True,
        )

    @staticmethod
    def _viewer_executable() -> str | None:
        """The rerun viewer installed next to this Python (the virtualenv's
        bin or Scripts folder), so it is found even when the virtualenv is not
        activated and its folder is not on PATH. None lets Rerun search PATH."""
        return shutil.which("rerun", path=str(Path(sys.executable).parent))

    def _set_time(self, index: int) -> None:
        """Puts the next log call at frame index, on a frame timeline and a
        time timeline (index / fps seconds). Call with the lock held."""
        self._stream.set_time("frame", sequence=index)
        self._stream.set_time("time", duration=index / self._fps)

    def log_image(self, index: int, bgr: np.ndarray) -> None:
        """Shows the frame sent to the runner, JPEG compressed to keep the
        file small, as the camera's picture."""
        image = rr.Image(bgr, color_model="BGR").compress(jpeg_quality=JPEG_QUALITY)
        with self._lock:
            self._set_time(index)
            self._stream.log("world/camera/image", image)

    def log_result(self, result: FrameResult) -> None:
        """Logs the tracking state as text and the running share of OK frames
        as a number, and with a pose, moves the camera and extends its path. A
        frame in a new map first clears the old map's path and points, since
        the new map has its own origin and scale."""
        with self._lock:
            self._set_time(result.index)
            self._follow_map(result.map_id)
            status = self._status.update(result)
            if status is not None:
                # A markdown heading, so the status reads from across the room.
                self._stream.log(
                    "slam/status", rr.TextDocument(f"# {status}", media_type="text/markdown")
                )
            self._stream.log("slam/state", rr.TextLog(result.state))
            self._ok += result.state == OK_STATE
            self._seen += 1
            self._last_index = max(self._last_index, result.index)
            self._stream.log("slam/tracked_percent", rr.Scalars(100 * self._ok / self._seen))
            if result.pose is None:
                return
            rotation, position = result.pose[:3, :3], result.pose[:3, 3]
            self._up_sum -= rotation[:, 1]
            self._stream.log("world/camera", rr.Transform3D(translation=position, mat3x3=rotation))
            self._path.append(position.tolist())
            self._posed += 1
            if self._posed % PATH_EVERY == 0:
                self._log_path()

    def _follow_map(self, map_id: int | None) -> None:
        """On a change of map id, clears the path and points on screen and
        notes it. Call with the lock held."""
        if map_id is None:
            return
        if self._map_id is not None and map_id != self._map_id:
            self._stream.log("world/path", rr.Clear(recursive=False))
            self._stream.log("world/map", rr.Clear(recursive=False))
            self._stream.log(
                "slam/maps", rr.TextLog(f"new map {map_id}: tracking was lost, starting over")
            )
            self._path = []
            self._posed = 0
            self._up_sum = np.zeros(3)
        self._map_id = map_id

    def _live_up(self) -> np.ndarray:
        """The map's up as the posed cameras' mean up so far. The Tello's
        camera points about 12 degrees down, so this is only close enough for
        colours; the metres view uses the up fitted from the heights."""
        size = np.linalg.norm(self._up_sum)
        return DEFAULT_UP if size == 0 else self._up_sum / size

    def _log_path(self) -> None:
        """Logs the whole path so far as one line. Call with the lock held."""
        if len(self._path) > 1:
            self._stream.log(
                "world/path",
                rr.LineStrips3D([self._path], radii=rr.Radius.ui_points(2.0), colors=[PATH_COLOUR]),
            )

    def log_map(self, points: MapPoints) -> None:
        """Logs the runner's map points as a point cloud at this frame, unless
        they belong to a map that is no longer the one on screen."""
        with self._lock:
            if points.map_id is not None and self._map_id is not None:
                if points.map_id != self._map_id:
                    return
            self._set_time(points.index)
            self._stream.log(
                "world/map",
                rr.Points3D(
                    points.points,
                    radii=rr.Radius.ui_points(POINT_RADIUS_UI),
                    colors=height_colours(points.points, self._live_up()),
                ),
            )

    def log_in_metres(
        self,
        scale: float,
        poses: list[np.ndarray],
        points: MapPoints | None,
        note: str,
        up: np.ndarray | None = None,
        offset_m: float | None = None,
    ) -> None:
        """At the end of the run, shows one map in metres: its camera path,
        its points, the camera, and a 1 m bar at the path's start, all scaled
        by scale (metres per map unit), with a note saying so. poses are that
        map's camera-to-world 4x4s in order. With the fitted up and the
        Tello's height at the map's origin (offset_m), the points are coloured
        by their height along that up, and a grid is laid on the floor."""
        with self._lock:
            self._set_time(self._last_index)
            self._path = [(scale * pose[:3, 3]).tolist() for pose in poses]
            self._log_path()
            colour_up = self._live_up() if up is None else up
            if points is not None:
                self._stream.log(
                    "world/map",
                    rr.Points3D(
                        scale * points.points,
                        radii=rr.Radius.ui_points(POINT_RADIUS_UI),
                        colors=height_colours(points.points, colour_up),
                    ),
                )
            if up is not None and offset_m is not None:
                self._stream.send_blueprint(room_map_layout(floor_grid(up, offset_m)))
            if poses:
                last = poses[-1]
                self._stream.log(
                    "world/camera",
                    rr.Transform3D(translation=scale * last[:3, 3], mat3x3=last[:3, :3]),
                )
                start = np.array(self._path[0])
                self._stream.log(
                    "world/scale_bar",
                    rr.LineStrips3D(
                        [[start, start + [1.0, 0.0, 0.0]]],
                        radii=rr.Radius.ui_points(3.0),
                        labels=["1 m"],
                        colors=[[255, 200, 0]],
                    ),
                )
            self._stream.log("slam/maps", rr.TextLog(note))

    def log_note(self, note: str) -> None:
        """Logs one line in the map notes at the end of the run."""
        with self._lock:
            self._set_time(self._last_index)
            self._stream.log("slam/maps", rr.TextLog(note))

    def close(self) -> None:
        """Logs the final path and flushes everything to the sink."""
        with self._lock:
            self._set_time(self._last_index)
            self._log_path()
            self._stream.flush()
            self._stream.disconnect()
