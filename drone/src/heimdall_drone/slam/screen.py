"""The room map's screen in Rerun: where each view sits, the map points'
colours by height, and the floor grid of the metres view. Written for Rerun
0.44 (pinned in pyproject.toml, since its API changes every minor)."""

import numpy as np
import rerun as rr
import rerun.blueprint as rrb

# The screen: the 3D map takes this share of the width, the column beside it the rest.
MAP_SHARE = 2.6
SIDE_SHARE = 1.0
# Beside the map, top to bottom: the status, the drone's camera, the tracked share.
SIDE_ROW_SHARES = [0.35, 1.5, 1.0]
# The camera picture's letterbox, dark like the map's background.
CAMERA_BACKGROUND = (24, 24, 30)
# Map points are coloured by height, from LOW_COLOUR through MID_COLOUR to
# HIGH_COLOUR, between the 2nd and 98th percentile of their heights, so a few
# stray points do not wash out the rest.
LOW_COLOUR = (52, 101, 235)
MID_COLOUR = (38, 198, 170)
HIGH_COLOUR = (255, 196, 61)
HEIGHT_PERCENTILES = (2.0, 98.0)
PATH_COLOUR = (255, 90, 120)
FRUSTUM_COLOUR = (235, 235, 245)
# The floor grid in the metres view: one line every GRID_SPACING_M.
GRID_SPACING_M = 0.5
GRID_COLOUR = (150, 150, 170, 120)


def room_map_layout(floor_grid: rrb.LineGrid3D | None = None) -> rrb.Blueprint:
    """The room map's screen: the 3D map large on the left, on a dark
    background; beside it the status line, the drone's camera, and the share
    of frames tracked. The per-frame state log stays in the recording but off
    the screen, and Rerun's side panels start collapsed. floor_grid, once the
    floor is known, lays a grid on it; until then there is none."""
    return rrb.Blueprint(
        rrb.Horizontal(
            rrb.Spatial3DView(
                origin="world",
                name="Room map",
                background=rrb.Background(kind=rrb.BackgroundKind.GradientDark),
                line_grid=floor_grid or rrb.LineGrid3D(visible=False),
            ),
            rrb.Vertical(
                rrb.TextDocumentView(origin="slam/status", name="Status"),
                rrb.Spatial2DView(
                    origin="world/camera/image",
                    name="Drone camera",
                    background=CAMERA_BACKGROUND,
                ),
                rrb.TimeSeriesView(
                    origin="slam/tracked_percent",
                    name="Frames tracked (%)",
                    axis_y=rrb.ScalarAxis(range=(0.0, 100.0)),
                    plot_legend=rrb.PlotLegend(visible=False),
                ),
                row_shares=SIDE_ROW_SHARES,
            ),
            column_shares=[MAP_SHARE, SIDE_SHARE],
        ),
        collapse_panels=True,
    )


def floor_grid(up: np.ndarray, offset_m: float) -> rrb.LineGrid3D:
    """A grid on the floor of a map in metres: the plane where a point's
    height, its position along up plus offset_m, is zero."""
    up = np.asarray(up, dtype=float) / np.linalg.norm(up)
    return rrb.LineGrid3D(
        visible=True,
        spacing=GRID_SPACING_M,
        plane=rr.encodings.Plane3D(normal=up, distance=-offset_m),
        color=GRID_COLOUR,
    )


def height_colours(points: np.ndarray, up: np.ndarray) -> np.ndarray:
    """An (n, 3) array of colours for map points by their height along up,
    from LOW_COLOUR to HIGH_COLOUR across HEIGHT_PERCENTILES of the heights."""
    heights = np.asarray(points, dtype=float) @ (np.asarray(up, dtype=float) / np.linalg.norm(up))
    if len(heights) == 0:
        return np.zeros((0, 3), dtype=np.uint8)
    low, high = np.percentile(heights, HEIGHT_PERCENTILES)
    share = np.full(len(heights), 0.5) if high <= low else (heights - low) / (high - low)
    share = np.clip(share, 0.0, 1.0)[:, None]
    low_c, mid_c, high_c = (np.array(c, dtype=float) for c in (LOW_COLOUR, MID_COLOUR, HIGH_COLOUR))
    lower = low_c + (mid_c - low_c) * (share * 2)
    upper = mid_c + (high_c - mid_c) * (share * 2 - 1)
    return np.rint(np.where(share < 0.5, lower, upper)).astype(np.uint8)
