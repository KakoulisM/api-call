"""Build a track centerline and provide helpers to map (X,Y) -> s (distance along track).

Usage:
  from scripts.build_track_reference import build_centerline, TrackReference

Functions:
 - build_centerline(points): build and return a TrackReference from a list of (x,y) points.
 - TrackReference.project(x, y): returns s (meters) and lateral_offset.

This module uses shapely/pyproj when available for robust geometry, otherwise
falls back to a simple numpy-based smoothing and cumulative distance.
"""
from __future__ import annotations
import json
from pathlib import Path
from typing import Iterable, Tuple, List
import numpy as np

try:
    from shapely.geometry import LineString, Point
    from shapely.ops import nearest_points
    HAS_SHAPELY = True
except Exception:
    HAS_SHAPELY = False


class TrackReference:
    def __init__(self, centerline: np.ndarray):
        # centerline: Nx2 array of x,y in meters
        self.centerline = np.asarray(centerline, dtype=float)
        # compute cumulative s
        diffs = np.diff(self.centerline, axis=0)
        seg_lengths = np.hypot(diffs[:, 0], diffs[:, 1])
        self.seg_lengths = seg_lengths
        self.s = np.concatenate(([0.0], np.cumsum(seg_lengths)))
        if HAS_SHAPELY:
            self._line = LineString(self.centerline.tolist())

    def project(self, x: float, y: float) -> Tuple[float, float]:
        """Project (x,y) to centerline.
        Returns (s, lateral_offset) where s is distance along centerline (meters)
        and lateral_offset is signed distance from centerline (meters) (positive to
        the right-hand side of the centerline coordinate order).
        """
        if HAS_SHAPELY:
            p = Point(float(x), float(y))
            proj_dist = self._line.project(p)
            # get point on line
            pt_on = self._line.interpolate(proj_dist)
            s_val = float(proj_dist)
            lateral = p.distance(pt_on)
            # determine sign by computing cross product of tangent and vector
            # from line point to p
            # compute nearest segment tangent
            coords = np.array(pt_on.coords[0])
            # approximate direction using a small offset along the line
            eps = 1e-3
            ahead = self._line.interpolate(min(self._line.length, proj_dist + eps))
            dir_vec = np.array(ahead.coords[0]) - coords
            vec_to_p = np.array([x, y]) - coords
            cross = dir_vec[0] * vec_to_p[1] - dir_vec[1] * vec_to_p[0]
            sign = 1.0 if cross < 0 else -1.0
            return s_val, sign * lateral
        else:
            # numpy fallback: find nearest centerline point and linearize along s
            pts = self.centerline
            d2 = np.sum((pts - np.array([x, y]))**2, axis=1)
            i = int(np.argmin(d2))
            # s at nearest node
            s0 = float(self.s[i])
            lateral = np.sqrt(float(d2[i]))
            return s0, lateral


def build_centerline(points: Iterable[Tuple[float, float]], smooth: bool = True, npoints: int | None = 1000) -> TrackReference:
    """Build a TrackReference from an iterable of (x,y) points.

    - If shapely is available, the returned TrackReference uses LineString.
    - `smooth` will densify the centerline by linear interpolation.
    - `npoints` controls densification count; if None, keep input resolution.
    """
    pts = np.asarray(list(points), dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 2:
        raise ValueError('points must be iterable of (x,y)')
    if npoints is None or not smooth:
        return TrackReference(pts)
    # densify by interpolation along cumulative distance
    diffs = np.diff(pts, axis=0)
    seg_lengths = np.hypot(diffs[:, 0], diffs[:, 1])
    s = np.concatenate(([0.0], np.cumsum(seg_lengths)))
    total = s[-1]
    if total <= 0:
        return TrackReference(pts)
    new_s = np.linspace(0.0, total, int(npoints))
    new_x = np.interp(new_s, s, pts[:, 0])
    new_y = np.interp(new_s, s, pts[:, 1])
    new_pts = np.vstack((new_x, new_y)).T
    return TrackReference(new_pts)


def save_reference(tr: TrackReference, path: Path):
    obj = {
        'centerline': tr.centerline.tolist(),
        's': tr.s.tolist(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=2)


def load_reference(path: Path) -> TrackReference:
    with open(path, 'r', encoding='utf-8') as f:
        obj = json.load(f)
    return TrackReference(np.array(obj['centerline'], dtype=float))


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('infile', help='JSON file or CSV with X,Y points (json expected)')
    p.add_argument('outfile', help='output JSON for track reference')
    p = p.parse_args()
    inp = Path(p.infile)
    if inp.suffix.lower() == '.json':
        with open(inp, 'r', encoding='utf-8') as f:
            data = json.load(f)
        pts = np.array(data.get('points') or data.get('centerline') or data, dtype=float)
    else:
        # try CSV with X,Y columns
        import csv
        pts = []
        with open(inp, 'r', encoding='utf-8') as f:
            r = csv.DictReader(f)
            for row in r:
                pts.append((float(row['X']), float(row['Y'])))
        pts = np.array(pts, dtype=float)
    tr = build_centerline(pts, smooth=True, npoints=2000)
    save_reference(tr, Path(p.outfile))
    print('Wrote track reference to', p.outfile)
