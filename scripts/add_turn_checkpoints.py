import json
from pathlib import Path
import math
import random
from statistics import mean


def load_driver_json(path: Path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_driver_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def kmeans(points, k=16, max_iters=100):
    # points: list of (x,y)
    if not points:
        return []
    # initialize centroids by sampling
    centroids = random.sample(points, min(k, len(points)))
    for _ in range(max_iters):
        clusters = {i: [] for i in range(len(centroids))}
        for p in points:
            dists = [ (i, (p[0]-c[0])**2 + (p[1]-c[1])**2) for i,c in enumerate(centroids)]
            idx = min(dists, key=lambda x: x[1])[0]
            clusters[idx].append(p)
        new_centroids = []
        for i in range(len(centroids)):
            pts = clusters[i]
            if pts:
                new_centroids.append((mean([p[0] for p in pts]), mean([p[1] for p in pts])))
            else:
                new_centroids.append(centroids[i])
        if all(math.isclose(new_centroids[i][0], centroids[i][0], rel_tol=1e-6) and math.isclose(new_centroids[i][1], centroids[i][1], rel_tol=1e-6) for i in range(len(centroids))):
            break
        centroids = new_centroids
    return centroids


def assign_turns(centroids, rows):
    # rows: list of telemetry dicts with X,Y
    assigned = []
    for r in rows:
        try:
            x = float(r.get('X'))
            y = float(r.get('Y'))
        except Exception:
            assigned.append((None, r))
            continue
        dists = [ (i, (x-c['x'])**2 + (y-c['y'])**2) for i,c in enumerate(centroids)]
        idx = min(dists, key=lambda x: x[1])[0]
        assigned.append((idx, r))
    return assigned


def process_driver_file(in_path: Path, out_path: Path, turns=16):
    data = load_driver_json(in_path)
    # collect all XY points from all laps
    all_points = []
    for lap in data.get('laps', []):
        for r in lap.get('telemetry', []):
            try:
                all_points.append((float(r.get('X')), float(r.get('Y'))))
            except Exception:
                continue

    if not all_points:
        print(f"No telemetry XY points for {in_path}")
        save_driver_json(out_path, data)
        return

    # Try to use FastF1 official track turn coordinates if available
    centroids = None
    try:
        import fastf1
        import re

        def extract_gp_name(event_str: str):
            # try to find token containing GRAND_PRIX and take the preceding tokens as GP name
            if not event_str:
                return None
            s = event_str.upper()
            m = re.search(r'([A-Z0-9_]+)GRAND_PRIX', s)
            if m:
                token = m.group(1)
                # token might be like ABU_DHABI_ ; remove trailing underscores
                token = token.strip('_')
                name = token.replace('_', ' ').title()
                return name
            # fallback: take middle words as name
            parts = [p for p in s.split('_') if p.isalpha()]
            if parts:
                # join last two alpha tokens
                name = ' '.join(parts[-2:]).title()
                return name
            return None

        year = None
        try:
            year = int(data.get('year'))
        except Exception:
            pass
        event = data.get('event')
        session_name = data.get('session') or ''
        gp_name = extract_gp_name(event)
        # map session to FastF1 code
        sess_code = 'R'
        if 'QUAL' in session_name.upper() or 'Q' in session_name.upper():
            sess_code = 'Q'
        elif 'FP' in session_name.upper():
            # default to FP1 if any FP
            sess_code = 'FP1'
        elif 'SPRINT' in session_name.upper():
            sess_code = 'S'

        if gp_name and year:
            try:
                # non-fatal: try to fetch session and track info
                fastf1.Cache.enable_cache('cache') if hasattr(fastf1, 'Cache') else None
                sess = fastf1.get_session(year, gp_name, sess_code)
                sess.load()  # load session data (may fetch track info)
                # try multiple possible attributes for track corners
                track_obj = None
                for attr in ('track', 'track_layout', 'track_map', 'circuit'):
                    if hasattr(sess, attr):
                        track_obj = getattr(sess, attr)
                        break
                # try to find corner coordinates on track_obj
                coords = []
                if track_obj is not None:
                    # look for iterable of turns/corners
                    for key in ('corners', 'turns', 'layout', 'coords'):
                        if hasattr(track_obj, key):
                            val = getattr(track_obj, key)
                            try:
                                # val may be list of tuples
                                coords = [(float(x), float(y)) for x,y in val]
                            except Exception:
                                coords = []
                            break
                # As a last resort, check sess.laps telemetry to build approximate centroids
                if not coords:
                    # try to use session data (fastf1) to get ideal line points
                    try:
                        # some FastF1 versions provide session.track_points or similar
                        if hasattr(sess, 'track_points'):
                            tp = sess.track_points
                            coords = [(float(p[0]), float(p[1])) for p in tp]
                    except Exception:
                        coords = []

                if coords:
                    # Attempt to extract official turn indices if coords elements contain them
                    # coords may be list of tuples (x,y) or list of dicts or list of (turn_idx,x,y)
                    chosen = []
                    if all(isinstance(c, dict) for c in coords):
                        # dicts may include keys 'x','y' and optionally 'turn' or 'index'
                        chosen = coords
                    elif all(isinstance(c, (list, tuple)) and len(c) >= 2 for c in coords):
                        # convert tuples to dicts, try to detect (turn,x,y) vs (x,y)
                        for c in coords:
                            if len(c) >= 3 and isinstance(c[0], (int, str)):
                                # (turn_idx, x, y)
                                chosen.append({'official_turn': int(c[0]) if isinstance(c[0], int) or str(c[0]).isdigit() else None, 'x': float(c[1]), 'y': float(c[2])})
                            else:
                                chosen.append({'official_turn': None, 'x': float(c[0]), 'y': float(c[1])})
                    else:
                        # fallback: convert whatever to tuples then to dicts
                        for c in coords:
                            try:
                                x,y = float(c[0]), float(c[1])
                                chosen.append({'official_turn': None, 'x': x, 'y': y})
                            except Exception:
                                continue

                    # Downsample chosen to requested number of turns
                    if len(chosen) > turns:
                        step = max(1, len(chosen) // turns)
                        centroids = [chosen[i] for i in range(0, len(chosen), step)][:turns]
                    else:
                        centroids = chosen
            except Exception:
                centroids = None
    except Exception:
        centroids = None

    if centroids is None:
        centroids = kmeans(all_points, k=turns)
        # convert to dict form
        centroids = [{'x': float(c[0]), 'y': float(c[1])} for c in centroids]
    else:
        # if centroids from fastf1 may be list of tuples; convert
        centroids = [{'x': float(c[0]), 'y': float(c[1])} if isinstance(c, (list, tuple)) else {'x': float(c['x']), 'y': float(c['y'])} for c in centroids]

    # for each lap assign telemetry rows to turns
    for lap in data.get('laps', []):
        rows = lap.get('telemetry', [])
        assigned = assign_turns(centroids, rows)
        # build turns dict: 'track_turn_i' -> list of rows
        turns_map = {f'track_turn_{i+1}': [] for i in range(len(centroids))}
        turns_map['unknown'] = []
        for tid, r in assigned:
            if tid is None:
                turns_map['unknown'].append(r)
            else:
                turns_map[f'track_turn_{tid+1}'].append(r)
        lap['turns'] = turns_map

    # also include centroid coordinates for reference
    data['track_turn_centroids'] = [{'turn_id': i+1, 'x': c['x'], 'y': c['y'], 'official_turn': c.get('official_turn')} for i,c in enumerate(centroids)]
    save_driver_json(out_path, data)
    print(f"Wrote turns to {out_path}")


def main():
    src_root = Path('data_json')
    out_root = Path('data_json_turns')
    # iterate driver json files
    for p in src_root.rglob('*.json'):
        # skip run markers or other unrelated files
        if 'runs' in p.parts:
            continue
        rel = p.relative_to(src_root)
        out_path = out_root / rel
        process_driver_file(p, out_path, turns=16)


if __name__ == '__main__':
    main()
