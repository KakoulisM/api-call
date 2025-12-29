import os
import json
import argparse
from pathlib import Path
from pymongo import MongoClient
import re
import hashlib

import sys
from pathlib import Path as _Path
# Ensure repository root is on sys.path when running script directly
_repo_root = _Path(__file__).resolve().parents[1]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
from scripts.load_env import load_dotenv
load_dotenv()


def find_driver_jsons(root: Path):
    return sorted([p for p in root.rglob('*.json')])


def load_json(p: Path):
    try:
        return json.loads(p.read_text(encoding='utf-8'))
    except Exception as e:
        print('Failed to load', p, e)
        return None


def run(args):
    # apply preset overrides if provided
    if getattr(args, 'preset', None):
        try:
            from scripts.upload_presets import get_preset
            preset = get_preset(args.preset)
            if 'match' in preset and not args.match:
                args.match = preset['match']
        except Exception:
            pass
    root = Path(args.path)
    if not root.exists():
        print('Path not found:', root)
        return 2

    files = find_driver_jsons(root)
    if not files:
        print('No driver JSON files found under', root)
        return 0

    # If a match filter is provided, keep only files whose path contains any of the substrings
    if getattr(args, 'match', None):
        substrs = [s.strip() for s in str(args.match).split(',') if s.strip()]
        if substrs:
            files = [p for p in files if any(sub in str(p.resolve()) or sub in str(p) for sub in substrs)]

    mongo_uri = args.mongo_uri or os.environ.get('MONGODB_URI')
    if not mongo_uri and not args.dry_run:
        print('MongoDB URI required via --mongo-uri or MONGODB_URI env var (unless --dry-run)')
        return 2

    client = None
    if not args.dry_run:
        try:
            client = MongoClient(mongo_uri)
            # quick ping to fail fast on auth/network issues
            client.admin.command('ping')
        except Exception as e:
            print('Failed to connect to MongoDB. This is often caused by:')
            print('- Incorrect username or password (remember to percent-encode special characters)')
            print("- Using the wrong connection string format (SRV vs direct) or missing authSource")
            print('- Network/IP access list blocking the client IP in Atlas')
            print('- The Atlas user lacks required roles on the target database')
            print('Full error:', repr(e))
            return 3

    # DB/collection naming
    def sanitize_db_name(name: str, max_bytes: int = 38) -> str:
        if name is None:
            return 'db'
        safe = re.sub(r"[\x00/.\\ ]+", '_', name)
        b = safe.encode('utf-8')
        if len(b) <= max_bytes:
            return safe
        hash_suffix = hashlib.sha1(b).hexdigest()[:6]
        reserve = 1 + len(hash_suffix)
        truncated = b[:max_bytes - reserve]
        try:
            truncated_str = truncated.decode('utf-8')
        except Exception:
            truncated_str = truncated.decode('utf-8', errors='ignore')
        return f"{truncated_str}_{hash_suffix}"

    db_name = sanitize_db_name(args.db or (root.name + '_turns'))
    coll_name = args.collection or 'turns_summaries'

    if args.dry_run:
        print('(dry-run) Would ingest', len(files), 'driver summary JSON files from', root)
        return 0

    db = client[db_name]
    coll = db[coll_name]
    if args.drop:
        print('Dropping collection', db_name, coll_name)
        coll.drop()

    inserted = 0
    upserted = 0
    for p in files:
        d = load_json(p)
        if d is None:
            continue
        # create an _id using driver + session
        driver = d.get('driver_code') or (d.get('driver') or {}).get('code') or p.stem
        session = d.get('session') or d.get('event') or root.name
        _id = f"{driver}_{session}"
        d['_id'] = _id
        # Prepare document for insertion: prune heavy fields unless user requests keeping samples
        def prepare_doc_for_write(doc: dict) -> dict:
            # shallow copy
            out = dict(doc)
            removed = []
            # keys often containing large arrays
            large_keys = ['resampled', 'telemetry', 'lap_jsons', 'raw_telemetry', 'samples']
            if not getattr(args, 'keep_samples', False):
                for k in large_keys:
                    if k in out:
                        try:
                            out[f'_removed_{k}_count'] = len(out[k]) if isinstance(out[k], (list, tuple)) else None
                        except Exception:
                            out[f'_removed_{k}_count'] = None
                        out.pop(k, None)
                        removed.append(k)
            # remove any huge string fields
            for k, v in list(out.items()):
                if isinstance(v, str) and len(v) > 200000:
                    out[f'_removed_{k}_len'] = len(v)
                    out.pop(k, None)
                    removed.append(k)
            if removed:
                out['_removed_fields'] = removed
            return out

        doc_to_write = prepare_doc_for_write(d)
        try:
            if args.upsert:
                coll.replace_one({'_id': _id}, doc_to_write, upsert=True)
                upserted += 1
            else:
                coll.insert_one(doc_to_write)
                inserted += 1
        except Exception as e:
            # If document too large, attempt a more aggressive prune and retry
            msg = str(e)
            print('Failed to write', p, e)
            if 'too large' in msg or 'document too large' in msg.lower():
                try:
                    # aggressively remove any keys that look large
                    aggressive = dict(d)
                    for k in list(aggressive.keys()):
                        if k not in ('_id', 'driver_code', 'session', 'event'):
                            # remove arrays and long strings
                            if isinstance(aggressive[k], (list, dict, str)):
                                aggressive.pop(k, None)
                    aggressive['_pruned_for_size'] = True
                    if args.upsert:
                        coll.replace_one({'_id': _id}, aggressive, upsert=True)
                        upserted += 1
                    else:
                        coll.insert_one(aggressive)
                        inserted += 1
                    print('Wrote pruned document for', p)
                except Exception as e2:
                    print('Retry failed for', p, e2)

    print('Ingestion complete. inserted=', inserted, 'upserted=', upserted)
    return 0


def parse_args():
    p = argparse.ArgumentParser(description='Upload turn summaries (driver JSONs) to MongoDB')
    p.add_argument('--path', type=str, default='data_json_turns_summaries', help='Root folder with driver JSON summaries')
    p.add_argument('--mongo-uri', type=str, default=None)
    p.add_argument('--db', type=str, default=None)
    p.add_argument('--collection', type=str, default=None)
    p.add_argument('--drop', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--upsert', action='store_true')
    p.add_argument('--match', type=str, default=None, help='Comma-separated substrings; only process files whose path contains any substring')
    p.add_argument('--preset', type=str, default=None, help='Preset name to apply (overrides some flags)')
    return p.parse_args()


if __name__ == '__main__':
    args = parse_args()
    raise SystemExit(run(args))
