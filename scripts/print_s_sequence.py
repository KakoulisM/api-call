import json
import os
import math

p=os.path.join('data_json_turns_summaries','2025','2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race','2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race','ALB.json')
if not os.path.exists(p):
    raise SystemExit('ALB.json not found: '+p)

with open(p,'r',encoding='utf-8') as fh:
    j=json.load(fh)

# find first resampled list
def find_resampled(obj):
    if isinstance(obj, dict):
        if 'resampled' in obj and isinstance(obj['resampled'], list):
            return obj['resampled']
        for v in obj.values():
            r=find_resampled(v)
            if r:
                return r
    elif isinstance(obj, list):
        for it in obj:
            r=find_resampled(it)
            if r:
                return r
    return None

rows=find_resampled(j) or []

# collect (st, s)
seq=[]
for r in rows:
    st=r.get('st')
    s=r.get('s')
    if st is None or s is None:
        continue
    try:
        st_f=float(st)
        s_f=float(s)
    except Exception:
        continue
    seq.append((st_f,s_f))

if not seq:
    print('No (st,s) pairs found')
    raise SystemExit(0)

# sort by st
seq.sort()

# compute deltas and flag large jumps
print('idx, st, s, delta_s, delta_s_abs, note')
last_s=None
for i,(st,s) in enumerate(seq):
    if last_s is None:
        delta=0.0
    else:
        delta=s-last_s
    note=''
    if abs(delta)>1000:
        note='LARGE_JUMP'
    elif abs(delta)>100:
        note='BIG_JUMP'
    print(i, f'{st:.3f}', f'{s:.6f}', f'{delta:.6f}', f'{abs(delta):.6f}', note)
    last_s=s

# summary
deltas=[abs(seq[i][1]-seq[i-1][1]) for i in range(1,len(seq))]
if deltas:
    print('\nSummary: count=', len(seq), 'max_delta=', max(deltas), 'median_delta=', sorted(deltas)[len(deltas)//2])
else:
    print('\nNo deltas computed')
