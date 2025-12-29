import json
import os
import fnmatch

candidates = [
    'data_json_turns_summaries_enriched',
    'data_json_turns_summaries',
    'data_json_turns_normalized',
    'data_json_turns_full',
    'data_json'
]

relname = os.path.join('2025','2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race')
target_file = None
for base in candidates:
    root = os.path.join(base, relname)
    if not os.path.isdir(root):
        continue
    # search recursively for ALB.json
    for dirpath, dirnames, filenames in os.walk(root):
        for fname in fnmatch.filter(filenames, 'ALB.json'):
            target_file = os.path.join(dirpath, fname)
            break
        if target_file:
            break
    if target_file:
        break

if not target_file:
    raise SystemExit('ALB.json not found in candidate folders under 2025 event')

with open(target_file, 'r', encoding='utf-8') as fh:
    j = json.load(fh)
def find_resampled(obj):
    # recursively search for the first 'resampled' key
    if isinstance(obj, dict):
        if 'resampled' in obj and isinstance(obj['resampled'], list):
            return obj['resampled']
        for v in obj.values():
            res = find_resampled(v)
            if res:
                return res
    elif isinstance(obj, list):
        for item in obj:
            res = find_resampled(item)
            if res:
                return res
    return None

rows = find_resampled(j) or []
print('Showing up to 10 samples from', target_file)
print('idx, st, X, Y, x_proj, y_proj, s, lateral')
for i, r in enumerate(rows[:10]):
    print(i,
          r.get('st'),
          r.get('X'),
          r.get('Y'),
          r.get('x_proj'),
          r.get('y_proj'),
          r.get('s'),
          r.get('lateral'))
