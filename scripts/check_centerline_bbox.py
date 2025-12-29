import json, glob, sys

TRACK_FN = 'data/track_reference/2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race.json'

try:
    j = json.load(open(TRACK_FN))
except Exception as e:
    print('ERROR loading track file', TRACK_FN, e)
    sys.exit(2)

pts = j.get('centerline')
if not pts:
    print('no centerline in', TRACK_FN)
    sys.exit(2)

xs = [p[0] for p in pts]
ys = [p[1] for p in pts]
print('centerline bbox', min(xs), min(ys), max(xs), max(ys))

# find ALB.json in enriched or raw folders
fn = glob.glob('data_json_turns_summaries/**/ALB.json', recursive=True)
if not fn:
    fn = glob.glob('data_json/**/ALB.json', recursive=True)
if not fn:
    print('no ALB found')
    sys.exit(0)

fn = fn[0]
print('using telemetry file', fn)
try:
    t = json.load(open(fn))
except Exception as e:
    print('ERROR loading telemetry file', fn, e)
    sys.exit(2)

# find first resampled array anywhere in the JSON
def find_resampled(obj):
    if isinstance(obj, dict):
        for k,v in obj.items():
            if k=='resampled' and isinstance(v, list):
                return v
            r = find_resampled(v)
            if r:
                return r
    elif isinstance(obj, list):
        for item in obj:
            r = find_resampled(item)
            if r:
                return r
    return None

res = find_resampled(t)
if not res:
    print('no resampled telemetry in', fn)
    sys.exit(0)

xs = [r.get('X', 0) for r in res]
ys = [r.get('Y', 0) for r in res]
print('telemetry bbox', min(xs), min(ys), max(xs), max(ys))
print('sample rows:', len(res))
print('first row sample:', res[0])
