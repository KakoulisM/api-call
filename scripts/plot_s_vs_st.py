"""Plot s vs st and overlay _s_raw for a clamped enriched ALB.json
Saves PNG to runs/plots/ALB_s_vs_st_clamped.png
"""
import json, math, sys
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ENRICHED = Path('data_json_turns_summaries_enriched/2025/2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race_clamped')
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
sts = [r.get('st') for r in res]
ss = [r.get('s') for r in res]
s_raw = [r.get('_s_raw') for r in res]
clamped = [('_s_clamped' in r and r['_s_clamped']) for r in res]

plt.figure(figsize=(14,6))
plt.plot(sts, ss, label='s (clamped)', color='C0')
# overlay raw where present
x_raw = [st for st, sr in zip(sts, s_raw) if sr is not None]
y_raw = [sr for sr in s_raw if sr is not None]
plt.scatter(x_raw, y_raw, s=6, color='C1', alpha=0.6, label='_s_raw (raw projection)')
# highlight clamped samples
x_cl = [st for st,c in zip(sts, clamped) if c]
y_cl = [s for s,c in zip(ss, clamped) if c]
plt.scatter(x_cl, y_cl, s=8, facecolors='none', edgecolors='r', label='clamped')
plt.xlabel('st (sec)')
plt.ylabel('s (m)')
plt.title('ALB: s vs st (clamped) with raw projections')
plt.legend()

out = Path('runs/plots')
out.mkdir(parents=True, exist_ok=True)
png = out / 'ALB_s_vs_st_clamped.png'
plt.savefig(png, dpi=150)
print('wrote', png)
