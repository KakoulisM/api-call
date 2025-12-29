import json
from pathlib import Path
import re


def load(p: Path):
    with open(p, 'r', encoding='utf-8') as f:
        return json.load(f)


def save(p: Path, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=2, ensure_ascii=False)


def read_csv(path: Path):
    import csv
    rows = []
    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for r in reader:
            rows.append(r)
    return rows


def collect_telemetry_for_driver(data_dir: Path, driver_code: str):
    # returns mapping lapnum -> list of rows
    telemetry_dir = data_dir / 'telemetry'
    pattern = re.compile(rf'^{re.escape(driver_code)}[_-]?lap[_-]?(\d+)\.csv$', re.IGNORECASE)
    mapping = {}
    if not telemetry_dir.exists():
        return mapping
    for p in sorted(telemetry_dir.iterdir()):
        m = pattern.match(p.name)
        if not m:
            continue
        lapn = int(m.group(1))
        mapping[lapn] = read_csv(p)
    return mapping


def build_full_files(src_normalized_root: Path, data_root: Path, out_root: Path):
    for p in src_normalized_root.rglob('*.json'):
        rel = p.relative_to(src_normalized_root)
        d = load(p)
        driver = d.get('driver_code') or d.get('driver', {}).get('code') or p.stem
        # collect raw telemetry CSVs for this driver
        # data_root is like 'data/<sessionfolder>' -> find matching session folder by event name
        # attempt to find a single data session where the event matches d['event']
        data_session = None
        for s in Path('data').iterdir():
            if not s.is_dir():
                continue
            if s.name == d.get('event') or d.get('event') in s.name:
                data_session = s
                break
        if data_session is None:
            # fallback to first session
            sessions = [s for s in Path('data').iterdir() if s.is_dir()]
            if sessions:
                data_session = sessions[0]
        telem_by_lap = collect_telemetry_for_driver(data_session, driver) if data_session else {}

        # create new structure where each lap telemetry is the per-turn mapping already present in normalized file
        # but replace each turn sample with the full telemetry rows from telem_by_lap (if lap available)
        for lap in d.get('laps', []):
            lapnum = None
            try:
                lapnum = int(float(lap.get('LapNumber') or 0))
            except Exception:
                pass
            # if we have telemetry CSV for this lap, read it and re-assign rows to turns using existing turn centroids
            full_rows = telem_by_lap.get(lapnum, [])
            # if normalized telemetry mapping exists, we'll keep the same turn keys but fill with matching rows
            tel_map = lap.get('telemetry') if isinstance(lap.get('telemetry'), dict) else {}
            if not tel_map and full_rows:
                # no turns available: keep full telemetry as-is (but this will be big)
                lap['telemetry'] = full_rows
                continue

            # If we have per-turn sample keys, try to assign full_rows to the same turns by proximity on SessionTime
            # Build sessionTime ranges per turn from sample rows
            turn_ranges = {}
            for tname, summary in tel_map.items():
                sample = summary.get('sample') if isinstance(summary, dict) else summary
                times = []
                for r in (sample or []):
                    st = r.get('SessionTime') or r.get('Time')
                    if st:
                        times.append(st)
                # If we have string times, keep raw strings for matching; we'll assign by substring match where possible
                if times:
                    turn_ranges[tname] = (min(times), max(times))

            # naive assignment: if full_rows have SessionTime, match them to the turn whose sample range includes the SessionTime
            assigned = {t: [] for t in tel_map.keys()}
            assigned.setdefault('unknown', [])
            for r in full_rows:
                st = r.get('SessionTime') or r.get('Time')
                found = False
                if st and turn_ranges:
                    for tname, (tmin, tmax) in turn_ranges.items():
                        try:
                            if tmin <= st <= tmax:
                                assigned[tname].append(r)
                                found = True
                                break
                        except Exception:
                            continue
                if not found:
                    # fallback: append to unknown
                    assigned['unknown'].append(r)

            lap['telemetry'] = assigned

        outp = out_root / rel
        save(outp, d)


def main():
    src = Path('data_json_turns_normalized')
    out = Path('data_json_turns_full')
    data_root = Path('data')
    build_full_files(src, data_root, out)
    print('Wrote full per-driver files to', out)


if __name__ == '__main__':
    main()
