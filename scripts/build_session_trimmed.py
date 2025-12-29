import json
from pathlib import Path

KEEP_FIELDS = ['SessionTime', 'Time', 'Speed', 'X', 'Y', 'Z', 'RPM', 'nGear', 'Throttle', 'Brake']


def load_json(p: Path):
    with open(p, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(p: Path, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def trim_row(r: dict):
    out = {}
    for k in KEEP_FIELDS:
        if k in r:
            out[k] = r[k]
    return out


def process_session(src_root: Path, out_path: Path):
    # src_root: data_json_turns/<year>/<event>/<session>
    session = {'drivers': {}, 'track_turn_centroids': None}
    files = list(src_root.glob('*.json'))
    if not files:
        print('No driver files found in', src_root)
        return
    for f in files:
        d = load_json(f)
        code = d.get('driver_code') or d.get('driver', {}).get('code') or f.stem
        # pick centroids if available
        if session['track_turn_centroids'] is None and d.get('track_turn_centroids'):
            session['track_turn_centroids'] = d.get('track_turn_centroids')
        # trim laps
        trimmed_laps = []
        for lap in d.get('laps', []):
            new_lap = {k: lap.get(k) for k in lap.keys() if k != 'telemetry' and k != 'turns'}
            # process turns
            turns = lap.get('turns') or {}
            new_turns = {}
            for tname, rows in turns.items():
                new_turns[tname] = [trim_row(r) for r in rows]
            new_lap['turns'] = new_turns
            trimmed_laps.append(new_lap)
        session['drivers'][code] = {'driver': d.get('driver', {}), 'laps': trimmed_laps}

    save_json(out_path, session)
    print('Wrote trimmed session to', out_path)


def main():
    root = Path('data_json_turns')
    out_root = Path('data_json_sessions_trimmed')
    if not root.exists():
        print('No data_json_turns folder found')
        return
    for year in sorted(root.iterdir()):
        if not year.is_dir():
            continue
        for event in sorted(year.iterdir()):
            if not event.is_dir():
                continue
            for session in sorted(event.iterdir()):
                if not session.is_dir():
                    continue
                out_p = out_root / year.name / event.name / session.name / 'session_trimmed.json'
                process_session(session, out_p)


if __name__ == '__main__':
    main()
