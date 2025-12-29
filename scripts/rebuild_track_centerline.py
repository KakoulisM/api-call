"""Rebuild centerline by greedy nearest-neighbor walk to stitch points into a path.
Writes a new track_reference JSON with '_stitched' suffix.

Usage:
  python scripts/rebuild_track_centerline.py [input.json] [output.json]

If `input.json` contains a `centerline` key it's used; if it contains `points` that list is used.
If no args are provided the script falls back to the historical hardcoded paths.
"""
import json
import os
import math
import sys
from collections import deque

# Defaults kept for backwards compatibility
DEFAULT_IN = os.path.join('data', 'track_reference', '2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race.json')
DEFAULT_OUT = os.path.join('data', 'track_reference', '2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race_stitched.json')

in_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_IN
out_path = sys.argv[2] if len(sys.argv) > 2 else DEFAULT_OUT

if not os.path.exists(in_path):
    raise SystemExit('Input track reference missing: ' + in_path)

with open(in_path, 'r', encoding='utf-8') as fh:
    j = json.load(fh)

# Accept either 'centerline' or 'points' as the input list
pts = j.get('centerline') or j.get('points') or []
if not pts:
    raise SystemExit('No centerline/points found in ' + in_path)

# Convert to list of (x,y) floats
conv = []
for entry in pts:
    if isinstance(entry, dict):
        x = entry.get('x') or entry.get('X')
        y = entry.get('y') or entry.get('Y')
        if x is None or y is None:
            continue
        conv.append((float(x), float(y)))
    elif isinstance(entry, (list, tuple)) and len(entry) >= 2:
        conv.append((float(entry[0]), float(entry[1])))

pts = conv
N = len(pts)
print('Original points:', N)

if N == 0:
    raise SystemExit('No usable XY points')

# Greedy NN walk using a KD-tree for performance
try:
    from scipy.spatial import cKDTree as KDTree
except Exception:
    KDTree = None

if KDTree is not None:
    # Build KD-tree for fast nearest-neighbor queries
    tree = KDTree(pts)
    visited = [False] * N
    order = []
    cur_idx = 0
    visited[cur_idx] = True
    order.append(cur_idx)
    batch = 1000
    remaining = N - 1
    # For efficiency, we'll query a small neighborhood and expand if needed
    for step in range(remaining):
        # adaptive k for neighbor queries
        k = 8
        found = -1
        while True:
            # ensure k <= N
            kk = min(k, N)
            dists, idxs = tree.query(pts[cur_idx], k=kk)
            # normalize shapes
            if kk == 1:
                idxs = [idxs]
                dists = [dists]
            for cand in idxs:
                if cand == cur_idx:
                    continue
                if not visited[cand]:
                    found = int(cand)
                    break
            if found != -1:
                break
            if kk >= N:
                break
            k *= 2
        if found == -1:
            # fallback linear scan for remaining unvisited (should be rare)
            best_i = -1
            best_d = float('inf')
            cx, cy = pts[cur_idx]
            for i in range(N):
                if visited[i]:
                    continue
                dx = pts[i][0] - cx
                dy = pts[i][1] - cy
                d = dx * dx + dy * dy
                if d < best_d:
                    best_d = d
                    best_i = i
            found = best_i
        visited[found] = True
        order.append(found)
        cur_idx = found
        if (len(order) % batch) == 0:
            print('Stitched', len(order), 'of', N, 'points...')
    pts_source = pts
else:
    # No KD-tree available: fall back to a conservative downsample to avoid O(N^2)
    print('scipy.spatial.cKDTree not available — falling back to downsampled stitching')
    if N > 5000:
        import math
        step = max(1, N // 2000)
        pts_small = pts[::step]
        print(f'Downsampled from {N} to {len(pts_small)} points for stitching')
        # reuse the original greedy NN on the smaller set
        xs = [p[0] for p in pts_small]
        ys = [p[1] for p in pts_small]
        M = len(pts_small)
        visited = [False] * M
        order = []
        cur_idx = 0
        visited[cur_idx] = True
        order.append(cur_idx)
        remaining = M - 1
        while remaining > 0:
            cx, cy = xs[cur_idx], ys[cur_idx]
            best_i = -1
            best_d = float('inf')
            for i in range(M):
                if visited[i]:
                    continue
                dx = xs[i] - cx
                dy = ys[i] - cy
                d = dx * dx + dy * dy
                if d < best_d:
                    best_d = d
                    best_i = i
            if best_i == -1:
                break
            visited[best_i] = True
            order.append(best_i)
            cur_idx = best_i
            remaining -= 1
    else:
        # Small N: use exact greedy NN
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        visited = [False] * N
        order = []
        cur_idx = 0
        visited[cur_idx] = True
        order.append(cur_idx)
        remaining = N - 1
        while remaining > 0:
            cx, cy = xs[cur_idx], ys[cur_idx]
            best_i = -1
            best_d = float('inf')
            for i in range(N):
                if visited[i]:
                    continue
                dx = xs[i] - cx
                dy = ys[i] - cy
                d = dx * dx + dy * dy
                if d < best_d:
                    best_d = d
                    best_i = i
            if best_i == -1:
                break
            visited[best_i] = True
            order.append(best_i)
            cur_idx = best_i
            remaining -= 1
    pts_source = pts

if not order:
    raise SystemExit('Stitcher produced empty order; aborting')

# Build stitched coordinates from the pts_source used to compute `order`
stitched = [[float(pts_source[i][0]), float(pts_source[i][1])] for i in order]

# Compute segment distances and basic stats
dists = [math.hypot(stitched[i+1][0] - stitched[i][0], stitched[i+1][1] - stitched[i][1]) for i in range(len(stitched)-1)]
print('Stitched points:', len(stitched))
print('min,median,max segment dist:', min(dists), sorted(dists)[len(dists)//2], max(dists))

out = {'event': j.get('event'), 'centerline': stitched}
os.makedirs(os.path.dirname(out_path), exist_ok=True)
with open(out_path, 'w', encoding='utf-8') as fh:
    json.dump(out, fh)

print('Wrote stitched track to', out_path)
