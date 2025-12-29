import json
from pathlib import Path
import sys


def load_json(path: Path):
    with open(path, 'r', encoding='utf-8') as f:
        return json.load(f)


def save_json(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def ensure_turns_for_driver(in_path: Path, out_path: Path):
    """If driver JSON already has per-lap 'turns', return loaded data.
    Otherwise try to use scripts/add_turn_checkpoints.py to generate turns and return the result.
    """
    data = load_json(in_path)
    # quick check
    has_turns = any('turns' in (lap or {}) for lap in data.get('laps', []))
    if has_turns:
        return data

    # try to import and call add_turn_checkpoints.process_driver_file
    try:
        scripts_dir = Path('scripts').resolve()
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import add_turn_checkpoints as atc

        # call process_driver_file to produce an output file under data_json_turns
        tmp_out = Path('data_json_turns') / in_path.relative_to('data_json')
        tmp_out.parent.mkdir(parents=True, exist_ok=True)
        # process_driver_file will read in_path and write tmp_out
        try:
            atc.process_driver_file(in_path, tmp_out, turns=16)
            return load_json(tmp_out)
        except Exception:
            # fallback: return original data
            return data
    except Exception:
        return data


def build_session(session_root: Path, out_root: Path):
    # session_root expected to be like data_json_turns/2025/<event>/<session>
    driver_files = list(session_root.glob('*.json'))
    if not driver_files:
        # fallback: look under data_json
        driver_files = list((Path('data_json') / session_root.relative_to(session_root.parents[1])).glob('*.json'))

    if not driver_files:
        print(f"No driver json files found under {session_root}")
        return None

    session_out = {
        'year': None,
        'event': None,
        'session': None,
        'drivers': {},
        'track_turn_centroids': None,
    }

    for df in driver_files:
        data = ensure_turns_for_driver(df, None)
        # set session metadata from first file
        if session_out['year'] is None:
            session_out['year'] = data.get('year')
            session_out['event'] = data.get('event')
            session_out['session'] = data.get('session')
        # prefer track_turn_centroids if present
        if session_out['track_turn_centroids'] is None and data.get('track_turn_centroids'):
            session_out['track_turn_centroids'] = data.get('track_turn_centroids')

        code = data.get('driver_code') or data.get('driver', {}).get('code') or df.stem
        session_out['drivers'][code] = {
            'driver_code': code,
            'driver': data.get('driver', {}),
            'laps': data.get('laps', []),
        }

    # if centroids still missing, try to take from any driver file
    if session_out['track_turn_centroids'] is None:
        for df in driver_files:
            d = load_json(df)
            if d.get('track_turn_centroids'):
                session_out['track_turn_centroids'] = d.get('track_turn_centroids')
                break

    # write session file
    out_path = out_root / f"{session_out['year']}" / f"{session_out['event']}" / f"{session_out['session']}" / 'session.json'
    save_json(out_path, session_out)
    print(f"Wrote session JSON to {out_path} (drivers: {len(session_out['drivers'])})")
    return out_path


def main():
    # discover sessions from data_json_turns or data_json
    root = Path('data_json_turns')
    out_root = Path('data_json_sessions')
    if not root.exists():
        root = Path('data_json')

    # sessions are two levels deep: year/event/session
    for year_dir in sorted(root.iterdir()):
        if not year_dir.is_dir():
            continue
        for event_dir in sorted(year_dir.iterdir()):
            if not event_dir.is_dir():
                continue
            for session_dir in sorted(event_dir.iterdir()):
                if not session_dir.is_dir():
                    continue
                # build session
                build_session(session_dir, out_root)


if __name__ == '__main__':
    main()
