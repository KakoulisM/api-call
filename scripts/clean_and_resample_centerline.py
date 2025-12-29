"""Clean stitched centerline by removing large gaps and resampling/smoothing.
Writes a new file with suffix `_cleaned.json`.
"""
from pathlib import Path
import json
import numpy as np
import sys
# ensure repo root on sys.path
repo_root = Path(__file__).resolve().parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))
from scripts.build_track_reference import build_centerline, save_reference

IN = Path('data/track_reference/2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race_stitched.json')
OUT = Path('data/track_reference/2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race_cleaned.json')
THRESH = 1000.0  # meters; segments longer than this are considered gaps

if not IN.exists():
    raise SystemExit('Input stitched file not found: '+str(IN))

obj = json.load(open(IN,'r',encoding='utf-8'))
pts = np.array(obj.get('centerline'), dtype=float)
if pts.size==0:
    raise SystemExit('no pts')

# compute consecutive distances
diffs = np.diff(pts,axis=0)
seg_len = np.hypot(diffs[:,0], diffs[:,1])
print('original points', len(pts), 'segments', len(seg_len))
print('segment min/median/max', seg_len.min(), np.median(seg_len), seg_len.max())

# identify indices where segment <= THRESH on both sides
keep = [True]*len(pts)
for i in range(len(pts)):
    # compute distance to previous and next
    prev_d = seg_len[i-1] if i-1>=0 else 0.0
    next_d = seg_len[i] if i < len(seg_len) else 0.0
    if prev_d>THRESH and next_d>THRESH:
        keep[i]=False

kept_pts = pts[keep]
print('kept points after thresholding', len(kept_pts))
if len(kept_pts) < 10:
    print('Too few points kept; aborting cleanup')
    raise SystemExit(2)

# Rebuild (densify & smooth) using existing builder
tr = build_centerline(kept_pts, smooth=True, npoints=2000)
print('cleaned centerline points', len(tr.centerline), 'total length (s[-1])', tr.s[-1])
# save
save_reference(tr, OUT)
print('wrote cleaned track to', OUT)
