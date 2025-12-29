import json
import os
p=os.path.join('data','track_reference','2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race.json')
if not os.path.exists(p):
    raise SystemExit('Track reference not found: '+p)
with open(p,'r',encoding='utf-8') as f:
    j=json.load(f)
pts=j.get('centerline', [])
print('Total centerline points:', len(pts))
print('\nFirst 50 points:')
for i,pt in enumerate(pts[:50]):
    print(i, pt)
print('\nLast 50 points:')
for i,pt in enumerate(pts[-50:], start=len(pts)-50):
    print(i, pt)
