"""A small monocular visual odometry: tracks corners from frame to frame,
works out the camera's motion between keyframes from the essential matrix,
and triangulates the tracked corners into a sparse map. It is a quick demo,
not ORB-SLAM3 (HMDL-89): no loop closing, no relocalising, and with one
camera and no IMU the path has the right shape but no real scale, so each
keyframe step counts as one unit."""

from dataclasses import dataclass, field

import cv2
import numpy as np

# Approximate pinhole numbers for the Tello's 960x720 video. There is no
# trusted calibration yet (HMDL-84), so the map's angles are close, not exact.
APPROX_FX = 920.0
APPROX_CX, APPROX_CY = 480.0, 360.0

# Corner tracking: how many to keep, and when to look for new ones.
MAX_CORNERS = 800
REFILL_BELOW = 300
# A new keyframe once the corners moved this far (median, pixels): enough
# baseline for the essential matrix, small enough to keep most tracks.
KEYFRAME_FLOW_PX = 18.0
# The essential matrix needs this many tracked corners, and this many inliers.
MIN_TRACKS = 40
MIN_INLIERS = 30
# The map keeps at most this many points, so the viewer stays fast.
MAX_POINTS = 20000
# Parallax is how far corners moved once the rotation is taken out (median,
# pixels). Under this, the step was a turn or a hover: the essential matrix's
# direction is noise then, so only the rotation is kept and nothing is mapped.
MIN_PARALLAX_PX = 4.0
# Without a real scale, a step's length follows its parallax: this many
# pixels of parallax count as one unit, so a small move draws a short step.
PARALLAX_PX_PER_UNIT = 20.0


def parallax(points0: np.ndarray, points1: np.ndarray, k: np.ndarray, rotation: np.ndarray):
    """The median distance, in pixels, between where the corners are now and
    where the rotation alone would have put them: the part of the motion only
    a translation explains."""
    rotate = k @ rotation @ np.linalg.inv(k)
    moved = cv2.perspectiveTransform(points0.reshape(-1, 1, 2).astype(np.float64), rotate)
    return float(np.median(np.linalg.norm(moved.reshape(-1, 2) - points1, axis=1)))


def camera_matrix(fx: float = APPROX_FX, cx: float = APPROX_CX, cy: float = APPROX_CY):
    """The 3x3 intrinsic matrix K for square pixels."""
    return np.array([[fx, 0.0, cx], [0.0, fx, cy], [0.0, 0.0, 1.0]])


@dataclass
class Motion:
    """The camera's motion from one keyframe to the next: points x1 in the new
    camera's frame are R @ x0 + t of the old one's. t has unit length (no scale).
    inliers marks which correspondences agreed with it."""

    rotation: np.ndarray
    translation: np.ndarray
    inliers: np.ndarray


def estimate_motion(points0: np.ndarray, points1: np.ndarray, k: np.ndarray) -> Motion | None:
    """The relative motion between two views of the same corners (N x 2 pixel
    arrays), or None when there are too few corners or inliers to trust."""
    if len(points0) < MIN_TRACKS:
        return None
    essential, mask = cv2.findEssentialMat(
        points0, points1, k, method=cv2.RANSAC, prob=0.999, threshold=1.0
    )
    if essential is None or essential.shape != (3, 3):
        return None
    inliers, rotation, translation, pose_mask = cv2.recoverPose(
        essential, points0, points1, k, mask=mask
    )
    if inliers < MIN_INLIERS:
        return None
    return Motion(rotation, translation.reshape(3), pose_mask.ravel() > 0)


def triangulate(
    points0: np.ndarray, points1: np.ndarray, k: np.ndarray, motion: Motion
) -> np.ndarray:
    """The inlier corners as 3D points in the first camera's frame, keeping
    only those in front of both cameras and not absurdly far (M x 3)."""
    p0 = k @ np.hstack([np.eye(3), np.zeros((3, 1))])
    p1 = k @ np.hstack([motion.rotation, motion.translation.reshape(3, 1)])
    a, b = points0[motion.inliers], points1[motion.inliers]
    if len(a) == 0:
        return np.zeros((0, 3))
    homogeneous = cv2.triangulatePoints(p0, p1, a.T, b.T)
    xyz = (homogeneous[:3] / homogeneous[3]).T
    in_second = (motion.rotation @ xyz.T).T + motion.translation
    keep = (xyz[:, 2] > 0) & (in_second[:, 2] > 0) & (np.linalg.norm(xyz, axis=1) < 50)
    return xyz[keep]


@dataclass
class Odometry:
    """Feeds on grayscale frames and keeps the camera's path and the map.
    pose is camera-to-world (4x4); the first keyframe is the world origin."""

    k: np.ndarray = field(default_factory=camera_matrix)
    pose: np.ndarray = field(default_factory=lambda: np.eye(4))
    path: list[np.ndarray] = field(default_factory=lambda: [np.zeros(3)])
    points: np.ndarray = field(default_factory=lambda: np.zeros((0, 3)))
    tracking: bool = False
    frames: int = 0
    tracked_frames: int = 0
    _key_corners: np.ndarray | None = None
    _gray: np.ndarray | None = None
    _corners: np.ndarray | None = None

    def feed(self, gray: np.ndarray) -> None:
        """Tracks the corners into this frame, and makes it a keyframe (with a
        motion step and new map points) once they moved far enough."""
        self.frames += 1
        if self._gray is None or self._corners is None or len(self._corners) < REFILL_BELOW:
            self._start_keyframe(gray)
            return
        moved, status, _ = cv2.calcOpticalFlowPyrLK(self._gray, gray, self._corners, None)
        good = status.ravel() == 1
        self._corners, self._key_corners = moved[good], self._key_corners[good]
        self._gray = gray
        self.tracking = len(self._corners) >= MIN_TRACKS
        if self.tracking:
            self.tracked_frames += 1
        else:
            self._start_keyframe(gray)
            return
        flow = np.linalg.norm(self._corners - self._key_corners, axis=2)
        if np.median(flow) >= KEYFRAME_FLOW_PX:
            self._step(gray)

    def _step(self, gray: np.ndarray) -> None:
        """Works out the motion since the last keyframe, moves the pose by one
        unit along it, adds the triangulated corners to the map, and starts a
        new keyframe here."""
        a, b = self._key_corners.reshape(-1, 2), self._corners.reshape(-1, 2)
        motion = estimate_motion(a, b, self.k)
        if motion is None:
            self.tracking = False
            self._start_keyframe(gray)
            return
        shift = parallax(a[motion.inliers], b[motion.inliers], self.k, motion.rotation)
        # new camera-to-old camera: x_old = R^T (x_new - t)
        step = np.eye(4)
        step[:3, :3] = motion.rotation.T
        if shift >= MIN_PARALLAX_PX:
            length = shift / PARALLAX_PX_PER_UNIT
            step[:3, 3] = -motion.rotation.T @ motion.translation * length
            scaled = Motion(motion.rotation, motion.translation * length, motion.inliers)
            self._add_points(triangulate(a, b, self.k, scaled))
        self.pose = self.pose @ step
        self.path.append(self.pose[:3, 3].copy())
        self._start_keyframe(gray)

    def _add_points(self, local: np.ndarray) -> None:
        """Moves points from the keyframe camera's frame into the world and
        keeps the newest MAX_POINTS."""
        if len(local) == 0:
            return
        world = (self.pose[:3, :3] @ local.T).T + self.pose[:3, 3]
        self.points = np.vstack([self.points, world])[-MAX_POINTS:]

    def _start_keyframe(self, gray: np.ndarray) -> None:
        """Makes this frame the keyframe and finds fresh corners in it."""
        corners = cv2.goodFeaturesToTrack(
            gray, maxCorners=MAX_CORNERS, qualityLevel=0.01, minDistance=10
        )
        self._gray = gray
        self._corners = corners if corners is not None else np.zeros((0, 1, 2), np.float32)
        self._key_corners = self._corners.copy()
