import json, math, statistics, glob, sys
from pathlib import Path

ENRICHED = Path('data_json_turns_summaries_enriched/2025/2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race_clamped')
fn = next(ENRICHED.rglob('ALB.json'))
print('file',fn)
j=json.load(open(fn,'r',encoding='utf-8'))
# find resampled

def find_resampled(obj):
    if isinstance(obj, dict):
        for k,v in obj.items():
            if k=='resampled' and isinstance(v,list):
                return v
            r=find_resampled(v)
            if r: return r
    elif isinstance(obj, list):
        for it in obj:
            r=find_resampled(it)
            if r: return r
    return None

res=find_resampled(j)
ss=[(i, r.get('st'), r.get('s'), r.get('X'), r.get('Y')) for i,r in enumerate(res)]
# compute s deltas
sd=[]
for i in range(1,len(ss)):
    prev = ss[i-1][2]
    cur = ss[i][2]
    if prev is None or cur is None:
        sd.append(None)
    else:
        sd.append(cur - prev)

vals=[v for v in sd if v is not None]
print('count rows', len(ss))
print('count deltas', len(vals))
print('min,median,max', min(vals), statistics.median(vals), max(vals))
# show top 20 largest deltas
big = sorted([(abs(v),i,v) for i,v in enumerate(vals)], reverse=True)
print('\nTop 20 largest deltas:')
for a,i,v in big[:20]:
    idx = i+1
    print(idx, 'delta', v, 'st', ss[idx][1], 's', ss[idx][2], 'X,Y', ss[idx][3], ss[idx][4])
