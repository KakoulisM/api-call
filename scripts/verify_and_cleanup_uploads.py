import os
import argparse
import json
from pathlib import Path
from datetime import datetime
from pymongo import MongoClient
import re

import sys
from pathlib import Path as _Path
_repo_root = _Path(__file__).resolve().parents[1]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
from scripts.load_env import load_dotenv
load_dotenv()


def find_json_files(root: Path):
    if not root.exists():
        return []
    return sorted(root.rglob('*.json'))


def load_json(p: Path):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except Exception as e:
        print('Failed to load', p, e)
        return None


def derive_db_and_coll(p: Path, d: dict, args):
    # Reuse logic similar to upload_lap_jsons_to_mongo for db/collection naming
    raw_main = str((args.db or d.get('event') or d.get('session') or '')).split('__')[0]
    tokens = [t for t in re.split(r'[_\s]+', raw_main) if t]
    year_token = tokens[0] if tokens and re.fullmatch(r'\d{4}', tokens[0]) else ''
    year = year_token or str(d.get('year') or '').strip()
    series_tokens = tokens[1:5] if len(tokens) > 1 else tokens[:]
    series_part = '_'.join(series_tokens) if series_tokens else raw_main.replace(' ', '_')
    session_type = ''
    if '__' in str((args.db or d.get('event') or d.get('session') or '')):
        session_type = str((args.db or d.get('event') or d.get('session') or '')).split('__')[-1]
    session_short = (session_type or '').replace(' ', '_') or (str(d.get('session') or '') or '').split('__')[-1]
    session_short = session_short.upper() if session_short else 'RACE'
    if year:
        db_name = f"{year}_{series_part}_{session_short}"
    else:
        db_name = f"{series_part}_{session_short}"

    # collection
    if args.one_per_folder:
        coll_name = p.parent.name.replace(' ', '_')
    else:
        driver = (d.get('driver_code') or (d.get('driver') or {}).get('code') or p.stem).replace(' ', '_')
        coll_name = driver if not args.collection_prefix else f"{args.collection_prefix}_{driver}"

    return db_name, coll_name


def check_document_exists(db, coll_name, p: Path, d: dict, args):
    coll = db[coll_name]
    # determine _id used by upload script
    if args.one_per_folder:
        _id = p.parent.name.replace(' ', '_')
    else:
        lapnum = d.get('lap_number') or (d.get('lap') or {}).get('LapNumber')
        if lapnum is not None:
            try:
                _id = int(float(lapnum))
            except Exception:
                _id = str(lapnum)
        else:
            raw_session = (d.get('session') or '')
            session_val = raw_session
            if args.short_session and raw_session:
                if '__' in raw_session:
                    session_val = raw_session.split('__')[-1]
                elif '_' in raw_session:
                    session_val = raw_session.split('_')[-1]
            session_val = (session_val or '').replace(' ', '_').upper()
            driver_val = (d.get('driver_code') or (d.get('driver') or {}).get('code') or p.stem).replace(' ', '_')
            lap_part = p.stem.replace(' ', '_')
            _id = f"{driver_val}_{session_val}_{lap_part}".replace(' ', '_')

    doc = coll.find_one({'_id': _id})
    return doc is not None


def move_to_trash(p: Path, trash_root: Path):
    rel = None
    try:
        rel = p.resolve().relative_to(Path.cwd())
    except Exception:
        rel = p.name
    dest = trash_root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    p.rename(dest)
    return dest


def run(args):
    root = Path(args.path)
    files = find_json_files(root)
    if not files:
        print('No JSON files found under', root)
        return 0

    mongo_uri = args.mongo_uri or os.environ.get('MONGODB_URI')
    if not mongo_uri:
        print('MongoDB URI required via --mongo-uri or MONGODB_URI env var')
        return 2

    client = MongoClient(mongo_uri)

    trash_root = Path(args.trash_dir or (root / '.trash'))
    if args.timestamp_trash:
        ts = datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
        trash_root = trash_root.with_name(trash_root.name + '_' + ts)

    to_move = []
    missing = []
    processed = 0
    for p in files:
        d = load_json(p)
        if d is None:
            continue

        db_name, coll_name = derive_db_and_coll(p, d, args)
        db = client[db_name]
        exists = False
        try:
            exists = check_document_exists(db, coll_name, p, d, args)
        except Exception as e:
            print('Error checking', f'{db_name}.{coll_name}', p, e)
            missing.append((p, db_name, coll_name, 'error'))
            continue

        if exists:
            to_move.append((p, db_name, coll_name))
        else:
            missing.append((p, db_name, coll_name, 'not_found'))

        processed += 1
        if args.max and processed >= args.max:
            break

    # summary
    print('Verification summary:')
    print(' Total files scanned:', processed)
    print(' Verified on server (to move):', len(to_move))
    print(' Missing on server:', len(missing))

    if args.dry_run:
        for p, dbn, coll in to_move[:args.preview]:
            print('(dry-run) would move:', p, '->', trash_root)
        for p, dbn, coll, reason in missing[:args.preview]:
            print('(dry-run) missing:', p, 'expected in', f'{dbn}.{coll}', 'reason=', reason)
        return 0

    if not to_move:
        print('Nothing to move.')
        return 0

    print('Moving verified files to:', trash_root)
    if not args.yes:
        ans = input('Proceed with move? Type YES to confirm: ')
        if ans.strip() != 'YES':
            print('Aborted by user')
            return 1

    moved = 0
    for p, dbn, coll in to_move:
        try:
            dest = move_to_trash(p, trash_root)
            print('Moved', p, '->', dest)
            moved += 1
        except Exception as e:
            print('Failed to move', p, e)

    print('Done. Files moved:', moved)
    if missing:
        print('Files missing on server:', len(missing))
    return 0


def parse_args():
    p = argparse.ArgumentParser(description='Verify uploads on MongoDB and safely move local files to .trash')
    p.add_argument('--mongo-uri', type=str, default=None)
    p.add_argument('--path', type=str, default='data/lap_jsons', help='Root folder with lap JSONs')
    p.add_argument('--db', type=str, default=None, help='Override DB base name when deriving DB')
    p.add_argument('--collection-prefix', type=str, default=None, help='Collection prefix used during upload (not required)')
    p.add_argument('--one-per-folder', dest='one_per_folder', action='store_true', help='Verify using one-per-folder id logic')
    p.add_argument('--no-one-per-folder', dest='one_per_folder', action='store_false')
    p.set_defaults(one_per_folder=True)
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--preview', type=int, default=20, help='How many sample lines to show for dry-run')
    p.add_argument('--max', type=int, default=None, help='Max files to scan')
    p.add_argument('--yes', action='store_true', help='Skip confirmation prompt')
    p.add_argument('--trash-dir', type=str, default=None, help='Destination trash folder (default: <path>/.trash)')
    p.add_argument('--timestamp-trash', action='store_true', help='Append timestamp to trash folder name')
    p.add_argument('--short-session', dest='short_session', action='store_true')
    p.add_argument('--no-short-session', dest='short_session', action='store_false')
    p.set_defaults(short_session=True)
    return p.parse_args()


if __name__ == '__main__':
    args = parse_args()
    raise SystemExit(run(args))
