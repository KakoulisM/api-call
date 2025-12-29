import json
from pathlib import Path
from statistics import mean
import math

KEEP_FIELDS = ["SessionTime", "Speed", "X", "Y", "RPM", "nGear", "Throttle", "Brake"]


def load_json(p: Path):
    with open(p, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def to_float(v):
    try:
        return float(v)
    except Exception:
        return None


def parse_session_time_to_seconds(session_time_str):
    # reuse earlier simple parser
    try:
        if not session_time_str:
            return None
        if 'days' in session_time_str:
            parts = session_time_str.split('days', 1)[1].strip()
        else:
            parts = session_time_str
        h, m, s = parts.split(':')
        return int(h) * 3600 + int(m) * 60 + float(s)
    except Exception:
        try:
            return float(session_time_str)
        except Exception:
            return None


def summarize_turn(rows):
    speeds = [to_float(r.get('Speed')) for r in rows]
    speeds = [s for s in speeds if s is not None]
    count = len(rows)
    if speeds:
        smin = min(speeds)
        smax = max(speeds)
        savg = mean(speeds)
    else:
        smin = smax = savg = None
    # delta time
    times = [parse_session_time_to_seconds(r.get('SessionTime')) for r in rows]
    times = [t for t in times if t is not None]
    if times:
        dt = max(times) - min(times)
    else:
        dt = None
    return {"count": count, "speed_min": smin, "speed_max": smax, "speed_avg": savg, "delta_time": dt}


def trim_row(r):
    return {k: r.get(k) for k in KEEP_FIELDS if k in r}


def process_driver_file(in_path: Path, out_path: Path):
    data = load_json(in_path)
    lap_summaries = []
    for lap in data.get('laps', []):
        lap_summary = {"LapNumber": lap.get('LapNumber')}
        turns = lap.get('turns', {})
        summarized = {}
        for turn_key, rows in turns.items():
            trimmed = [trim_row(r) for r in rows]
            summarized[turn_key] = summarize_turn(trimmed)
            # replace rows with trimmed rows to reduce payload
            turns[turn_key] = trimmed
        lap_summary['turns'] = summarized
        lap_summaries.append(lap_summary)

    data['lap_summaries'] = lap_summaries
    save_json(out_path, data)
    print(f"Wrote trimmed data to {out_path}")


def main():
    src_root = Path('data_json_turns')
    out_root = Path('data_json_trimmed')
    for p in src_root.rglob('*.json'):
        if 'runs' in p.parts:
            continue
        rel = p.relative_to(src_root)
        out_path = out_root / rel
        process_driver_file(p, out_path)


if __name__ == '__main__':
    main()
