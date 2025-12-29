import json, math, statistics, sys
from pathlib import Path
# ensure repo root on sys.path (so `scripts` package imports work)
repo_root = Path(__file__).resolve().parents[1]
if str(repo_root) not in sys.path:
    sys.path.insert(0, str(repo_root))
from scripts.build_track_reference import load_reference

ENRICHED = Path('data_json_turns_summaries_enriched/2025/2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race')
fn = next(ENRICHED.rglob('ALB.json'))
print('file', fn)
j = json.load(open(fn, 'r', encoding='utf-8'))

# find resampled
def find_resampled(obj):
    if isinstance(obj, dict):
        for k,v in obj.items():
            if k=='resampled' and isinstance(v, list):
                return v
            r=find_resampled(v)
            if r: return r
    elif isinstance(obj, list):
        for it in obj:
            r = find_resampled(it)
            if r: return r
    return None

res = find_resampled(j)
tr = load_reference(Path('data/track_reference/2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race_stitched.json'))

rows = []
for i,r in enumerate(res):
    s = r.get('s')
    st = r.get('st')
    x = r.get('X')
    y = r.get('Y')
    # compute proj distance using tr
    try:
        s_proj, lateral = tr.project(x, y)
    except Exception:
        s_proj, lateral = None, None
    # Euclidean distance from (x,y) to centerline point: if shapely used, compute projected point and distance
    rows.append({'i': i, 'st': st, 's': s, 's_proj': s_proj, 'x': x, 'y': y, 'lateral': lateral})

# consecutive s deltas
sd = []
for i in range(1, len(rows)):
    prev = rows[i-1]['s_proj']
    cur = rows[i]['s_proj']
    if prev is None or cur is None:
        sd.append(None)
    else:
        sd.append(cur - prev)
vals = [v for v in sd if v is not None]
print('count rows', len(rows))
print('deltas count', len(vals))
print('min,median,max', min(vals), statistics.median(vals), max(vals))

big = sorted([(abs(v), i, v) for i, v in enumerate(vals)], reverse=True)
print('\nTop 20 largest deltas')
for a, idx, v in big[:20]:
    ridx = idx+1
    r = rows[ridx]
    print(ridx, 'delta', v, 'st', r['st'], 's_proj', r['s_proj'], 'x,y', r['x'], r['y'], 'lateral', r['lateral'])
