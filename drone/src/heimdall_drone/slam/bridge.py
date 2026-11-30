"""The bridge: starts the ORB-SLAM3 runner, writes video frames to its stdin,
reads its answers from stdout, and hands both to a viewer. The runner is a
separate program (Docker), so a slow or crashed runner must never stall or
crash the video side."""

import logging
import subprocess
import sys
import threading
from collections.abc import Iterable

import numpy as np

from heimdall_drone.frames import Frame
from heimdall_drone.slam.frame_queue import FrameQueue
from heimdall_drone.slam.protocol import FrameResult, MapPoints, SlamStats, parse_line
from heimdall_drone.slam.scale import TrackedPose

log = logging.getLogger(__name__)

# Frames waiting between the video and the runner. Small on purpose: a frame
# older than this is stale by the time a slow runner reaches it.
QUEUE_SIZE = 2
# How long the runner gets to finish after its stdin closes before it is killed.
SHUTDOWN_S = 5.0


class SlamBridge:
    """Runs one ORB-SLAM3 session. command is the runner's command line up to
    and including the vocabulary and settings file; the frame width, height and
    fps are added after it. With drop_old (live video), a frame the runner has
    no room for is dropped and counted; without it (a file), every frame waits
    its turn. The viewer takes the images, results and maps."""

    def __init__(
        self,
        command: list[str],
        width: int,
        height: int,
        fps: float,
        viewer,
        drop_old: bool,
    ) -> None:
        """Remembers the settings; nothing starts until run()."""
        self._command = [*command, str(width), str(height), f"{fps:g}"]
        self._width, self._height = width, height
        self._viewer = viewer
        self._queue = FrameQueue(QUEUE_SIZE, drop_old)
        self.stats = SlamStats()
        # The source time of each frame sent, by the runner's frame index (a
        # recording's own clock, or the wall clock live), every result, and
        # each map's latest points with any, for the scale fit after the run.
        self.frame_times: list[float] = []
        self.results: list[FrameResult] = []
        self.map_points: dict[int | None, MapPoints] = {}
        # Set when the runner is gone or the viewer failed mid-run.
        self.failed = threading.Event()
        self._stopping = threading.Event()

    def run(self, frames: Iterable[Frame]) -> SlamStats:
        """Starts the runner, feeds it every frame from frames until they end
        (or Ctrl-C), stops it cleanly, and returns the counts. Raises OSError
        if the runner cannot be started."""
        # All three pipes are binary (never text mode, which would mangle frame
        # bytes on Windows) and each is served by its own thread, never select().
        process = subprocess.Popen(  # noqa: S603 - the command is the user's own
            self._command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        feeder = threading.Thread(target=self._feed, args=(process,), name="slam-feed")
        reader = threading.Thread(target=self._read, args=(process,), name="slam-read")
        logger = threading.Thread(target=self._pass_stderr, args=(process,), name="slam-log")
        feeder.start()
        reader.start()
        logger.start()
        try:
            for frame in frames:
                if self.failed.is_set():
                    break
                self._queue.put(frame)
        except KeyboardInterrupt:
            log.info("stopped by Ctrl-C")
            self._queue.abandon()
        finally:
            # However the video ended (or broke), the feeder must be told to finish.
            self._queue.close()
            self._stop(process, feeder, reader, logger)
        self.stats.frames_dropped = self._queue.dropped
        return self.stats

    def _to_bytes(self, frame: Frame) -> np.ndarray:
        """The frame as a height x width x 3 array of BGR bytes, the runner's
        size, shrunk or stretched by FFmpeg when the frame's own size differs."""
        video = frame.video.reformat(width=self._width, height=self._height, format="bgr24")
        return video.to_ndarray()

    def _feed(self, process: subprocess.Popen) -> None:
        """Runs on the feeder thread: writes each queued frame to the runner's
        stdin, and shows it in the viewer. A write to a runner that has gone
        stops the run, since nothing more can be mapped."""
        while (frame := self._queue.get()) is not None:
            image = self._to_bytes(frame)
            try:
                process.stdin.write(image.tobytes())
                process.stdin.flush()
            except OSError as error:
                if not self._stopping.is_set():
                    log.error("cannot write to the runner, so it has stopped: %s", error)
                    self.failed.set()
                self._queue.abandon()
                return
            self._show(self._viewer.log_image, self.stats.frames_sent, image)
            self.frame_times.append(frame.time_s)
            self.stats.frames_sent += 1

    def _read(self, process: subprocess.Popen) -> None:
        """Runs on the reader thread: parses each runner stdout line and hands
        it to the viewer. A bad line is logged and skipped, never fatal."""
        for raw in process.stdout:
            line = raw.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            try:
                message = parse_line(line)
            except ValueError as error:
                self.stats.bad_lines += 1
                log.warning("skipped a runner line (%s): %.80s", error, line)
                continue
            if isinstance(message, FrameResult):
                self.results.append(message)
                if self.stats.add_result(message):
                    log.info("locked on after %.1f s", message.time_s)
                self._show(self._viewer.log_result, message)
            elif len(message.points) > 0:
                # An empty map is ORB-SLAM3 starting over after it lost tracking:
                # keep showing the last real map until the new one has points.
                self.stats.last_map_points = len(message.points)
                self.map_points[message.map_id] = message
                self._show(self._viewer.log_map, message)
        if not self._stopping.is_set():
            log.error("the runner ended before the video did")
            self.failed.set()
            self._queue.abandon()

    def tracked_poses(self) -> list[TrackedPose]:
        """Every frame the runner gave a pose for, at its source time, in
        order. Call after run()."""
        return [
            TrackedPose(self.frame_times[result.index], result.pose, result.map_id)
            for result in self.results
            if result.pose is not None and result.index < len(self.frame_times)
        ]

    def _pass_stderr(self, process: subprocess.Popen) -> None:
        """Runs on the log thread: copies the runner's stderr (its own log) to
        ours as it comes, so its progress and errors show in the terminal."""
        for raw in process.stderr:
            sys.stderr.buffer.write(raw)
            sys.stderr.buffer.flush()

    def _show(self, log_it, *args) -> None:
        """Calls one viewer method. If the viewer breaks, the run stops: it is
        logged with its traceback, never hidden."""
        try:
            log_it(*args)
        except Exception:
            log.exception("the viewer failed, so the run is stopping")
            self.failed.set()
            self._queue.abandon()

    def _stop(
        self,
        process: subprocess.Popen,
        feeder: threading.Thread,
        reader: threading.Thread,
        logger: threading.Thread,
    ) -> None:
        """Lets the feeder finish what is queued, closes the runner's stdin so
        it finishes, waits SHUTDOWN_S for it, then kills it."""
        self._stopping.set()
        feeder.join(SHUTDOWN_S)
        if feeder.is_alive():
            log.warning("the runner is not taking frames, killing it")
            process.kill()
            feeder.join()
        try:
            process.stdin.close()
        except OSError as error:
            log.warning("closing the runner's stdin failed: %s", error)
        try:
            process.wait(SHUTDOWN_S)
        except subprocess.TimeoutExpired:
            log.warning("the runner did not stop in %g s, killing it", SHUTDOWN_S)
            process.kill()
            process.wait()
        reader.join()
        logger.join()
