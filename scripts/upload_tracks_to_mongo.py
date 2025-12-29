import os
import json
import argparse
from pathlib import Path
from pymongo import MongoClient
from datetime import datetime, timezone

import sys
from pathlib import Path as _Path
# Ensure repository root is on sys.path so 'scripts' package imports work when running this file directly
_repo_root = _Path(__file__).resolve().parents[1]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
from scripts.load_env import load_dotenv  # loads repo .env into environment when available
load_dotenv()


def load_json(p: Path):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except Exception as e:
        print('Failed to load', p, e)
        return None


def to_linestring(centerline):
    # centerline: list of [x,y] or dicts with x,y
    coords = []
    for pt in centerline:
        if isinstance(pt, dict):
            x = pt.get('x') or pt.get('lon') or pt.get('lng')
            y = pt.get('y') or pt.get('lat')
            if x is None or y is None:
                continue
            coords.append([float(x), float(y)])
        elif isinstance(pt, (list, tuple)) and len(pt) >= 2:
            coords.append([float(pt[0]), float(pt[1])])
    return coords


def run(args):
    # apply preset overrides if provided
    if getattr(args, 'preset', None):
        try:
            from scripts.upload_presets import get_preset
            preset = get_preset(args.preset)
            if 'match' in preset and not args.match:
                args.match = preset['match']
            if 'only_cleaned' in preset and not getattr(args, 'only_cleaned', False):
                args.only_cleaned = preset['only_cleaned'].lower() in ('1', 'true', 'yes')
        except Exception:
            pass
    root = Path(args.path)
    if not root.exists():
        print('Path not found:', root)
        return 2

    # find cleaned/stitched track files
    files = sorted(root.glob('*.json'))
    if not files:
        print('No track JSON files found in', root)
        return 0

    # Optionally deduplicate: prefer cleaned -> stitched -> base
    def base_stem(p: Path) -> str:
        s = p.stem
        for suffix in ('_cleaned', '_stitched'):
            if s.endswith(suffix):
                return s[: -len(suffix)]
        return s
    # If a match filter is provided, keep only files whose path contains one of the substrings
    if getattr(args, 'match', None):
        substrs = [s.strip() for s in str(args.match).split(',') if s.strip()]
        if substrs:
            files = [p for p in files if any(sub in str(p.resolve()) or sub in str(p) for sub in substrs)]
    if args.only_cleaned:
        # Build mapping from base -> candidates
        groups: dict[str, dict[str, Path]] = {}
        for p in files:
            b = base_stem(p)
            groups.setdefault(b, {})
            s = p.stem
            if s.endswith('_cleaned'):
                groups[b]['cleaned'] = p
            elif s.endswith('_stitched'):
                groups[b]['stitched'] = p
            else:
                groups[b]['base'] = p
        # select preferred candidate per base
        selected = []
        for b, c in groups.items():
            if args.only_cleaned:
                if 'cleaned' in c:
                    selected.append(c['cleaned'])
                else:
                    # skip if cleaned not present
                    continue
            else:
                if 'cleaned' in c:
                    selected.append(c['cleaned'])
                elif 'stitched' in c:
                    selected.append(c['stitched'])
                elif 'base' in c:
                    selected.append(c['base'])
        files = sorted(selected, key=lambda p: p.name)

    mongo_uri = args.mongo_uri or os.environ.get('MONGODB_URI')
    if not mongo_uri and not args.dry_run:
        print('MongoDB URI required via --mongo-uri or MONGODB_URI env var (unless --dry-run)')
        return 2

    client = None
    if not args.dry_run:
        try:
            client = MongoClient(mongo_uri)
            client.admin.command('ping')
        except Exception as e:
            print('Failed to connect to MongoDB:', e)
            return 3

    # MongoDB Atlas limits database name length; enforce a safe limit (38 bytes)
    db_name = args.db or 'tracks_db'
    try:
        # bytes length matters for some unicode names
        if len(db_name.encode('utf-8')) > 38:
            import hashlib
            h = hashlib.sha1(db_name.encode('utf-8')).hexdigest()[:8]
            short = f"tracks_{h}"
            print(f"Database name {db_name} is too long; using shortened database name {short}")
            db_name = short
    except Exception:
        pass

    db = client[db_name] if client is not None else None
    coll_name = args.collection or 'tracks'
    coll = db[coll_name] if db is not None else None

    processed = 0
    for p in files:
        d = load_json(p)
        if d is None:
            continue
        # find centerline
        centerline = d.get('centerline') or d.get('center_line') or d.get('points') or []
        coords = to_linestring(centerline)
        if not coords:
            print('Skipping', p, '- no centerline coords found')
            continue
        geom = {
            'type': 'LineString',
            'coordinates': coords,
        }
        meta = {
            'source_file': str(p.name),
            'num_points': len(coords),
            'created_at': datetime.now(timezone.utc).isoformat(),
        }
        # attempt to get total length if present (s[-1])
        if isinstance(d.get('s'), list) and d.get('s'):
            try:
                meta['length_m'] = float(d['s'][-1])
            except Exception:
                pass

        doc = {
            'event': getattr(args, 'event', None) or p.stem,
            'year': getattr(args, 'year', None),
            'metadata': meta,
            'geometry': geom,
        }

        if args.dry_run:
            print('(dry-run) Would upsert track', p.name, '->', f'{args.db}.{coll_name}', 'points=', len(coords))
            processed += 1
            continue

        # upsert by source filename
        try:
            coll.replace_one({'metadata.source_file': str(p.name)}, doc, upsert=True)
            print('Upserted track', p.name, '->', f'{args.db}.{coll_name}')
            processed += 1
        except Exception as e:
            print('Failed to write track', p, e)

    print('Tracks upload complete. processed=', processed)
    return 0


def parse_args():
    p = argparse.ArgumentParser(description='Upload track reference JSON files to MongoDB as GeoJSON')
    p.add_argument('--path', type=str, default='data/track_reference', help='Folder with track JSON files')
    p.add_argument('--mongo-uri', type=str, default=None)
    p.add_argument('--db', type=str, default='tracks_db')
    p.add_argument('--collection', type=str, default='tracks')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--event', type=str, default=None, help='Event name to store in track documents')
    p.add_argument('--year', type=str, default=None, help='Year of the event')
    p.add_argument('--only-cleaned', dest='only_cleaned', action='store_true', help='Only upload *_cleaned.json files and skip others')
    p.add_argument('--no-only-cleaned', dest='only_cleaned', action='store_false')
    p.set_defaults(only_cleaned=False)
    p.add_argument('--match', type=str, default=None, help='Comma-separated substrings; only process files whose path contains any substring')
    p.add_argument('--preset', type=str, default=None, help='Preset name to apply (overrides some flags)')
    return p.parse_args()




if __name__ == '__main__':
    args = parse_args()
    raise SystemExit(run(args))
