import json, os, math
p=os.path.join('data','track_reference','2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race.json')
if not os.path.exists(p):
    raise SystemExit('Track ref not found: '+p)
with open(p,'r',encoding='utf-8') as f:
    j=json.load(f)
pts=j.get('centerline', [])
if not pts:
    raise SystemExit('No centerline in track ref')

d=[]
for i in range(1,len(pts)):
    x0,y0=pts[i-1]
    x1,y1=pts[i]
    d.append(math.hypot(x1-x0,y1-y0))

print('count points=', len(pts))
print('count segments=', len(d))
print('min,median,mean,max =', min(d), sorted(d)[len(d)//2], sum(d)/len(d), max(d))
print('\nSegments > 1000 units:')
for i,dist in enumerate(d):
    if dist>1000:
        print(i, '->', i+1, dist)

# show the segments around the first large gap
for i,dist in enumerate(d):
    if dist>1000:
        print('\nContext around index', i)
        for k in range(max(0,i-3), min(len(pts), i+4)):
            print(k, pts[k])
        break
