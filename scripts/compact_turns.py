import json
from pathlib import Path
from statistics import mean

SAMPLE_PER_TURN = 5
KEEP_SPEED_FIELD = 'Speed'


def load(p: Path):
    with open(p, 'r', encoding='utf-8') as f:
        return json.load(f)


def save(p: Path, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=2, ensure_ascii=False)


def summarize_turn(rows):
    if not rows:
        return {'count': 0, 'speed_min': None, 'speed_max': None, 'speed_avg': None, 'sample': []}
    speeds = []
    for r in rows:
        s = r.get(KEEP_SPEED_FIELD)
        try:
            speeds.append(float(s))
        except Exception:
            pass
    speed_min = min(speeds) if speeds else None
    speed_max = max(speeds) if speeds else None
    speed_avg = mean(speeds) if speeds else None
    sample = rows[:SAMPLE_PER_TURN]
    return {'count': len(rows), 'speed_min': speed_min, 'speed_max': speed_max, 'speed_avg': speed_avg, 'sample': sample}


def compact_all(src_root: Path, out_root: Path):
    for p in src_root.rglob('*.json'):
        rel = p.relative_to(src_root)
        d = load(p)
        changed = False
        for lap in d.get('laps', []):
            telemetry = lap.get('telemetry') or {}
            if isinstance(telemetry, dict):
                new_tel = {}
                for tname, rows in telemetry.items():
                    new_tel[tname] = summarize_turn(rows)
                lap['telemetry'] = new_tel
                changed = True
        outp = out_root / rel
        save(outp, d)


def main():
    src = Path('data_json_turns_normalized')
    out = Path('data_json_turns_compact')
    compact_all(src, out)
    print('Wrote compacted files to', out)


if __name__ == '__main__':
    main()
