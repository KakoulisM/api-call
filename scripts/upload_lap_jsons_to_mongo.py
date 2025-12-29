import os
import json
import argparse
from pathlib import Path
from pymongo import MongoClient
import hashlib
import re
from datetime import datetime
from statistics import median

# Ensure .env is loaded when available so MONGODB_URI can come from repository .env
import sys
from pathlib import Path as _Path
_repo_root = _Path(__file__).resolve().parents[1]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
from scripts.load_env import load_dotenv
load_dotenv()


def sanitize_db_name(name: str, max_bytes: int = 38) -> str:
    # MongoDB database name restrictions (Atlas): max 38 bytes and cannot contain '\x00' or '/' or '\\' or '.'
    if name is None:
        return 'db'
    # replace problematic chars with underscore (spaces, slashes, backslashes, nulls, dots)
    safe = re.sub(r"[\x00/.\\ ]+", '_', name)
    # Ensure bytes length not exceed max_bytes. If it does, truncate and append a short hash to maintain uniqueness
    b = safe.encode('utf-8')
    if len(b) <= max_bytes:
        return safe
    # truncate to fit hash suffix like _a1b2 (6 hex chars), leave room for '_' and hash
    hash_suffix = hashlib.sha1(b).hexdigest()[:6]
    reserve = 1 + len(hash_suffix)
    truncated = b[:max_bytes - reserve]
    try:
        truncated_str = truncated.decode('utf-8')
    except Exception:
        truncated_str = truncated.decode('utf-8', errors='ignore')
    return f"{truncated_str}_{hash_suffix}"


def find_json_files(root: Path):
    return sorted(root.rglob('*.json'))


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

    files = []
    if not args.ingest_lap_summaries:
        files = find_json_files(root)
        if not files:
            print('No JSON files found under', root)
            return 0

    # If a match filter is provided, keep only files whose path contains any of the substrings
    if getattr(args, 'match', None):
        substrs = [s.strip() for s in str(args.match).split(',') if s.strip()]
        if substrs:
            files = [p for p in files if any(sub in str(p.resolve()) or sub in str(p) for sub in substrs)]

    # Optionally ingest lap_summaries.jsonl if requested
    if args.ingest_lap_summaries:
        summaries_path = root / 'lap_summaries.jsonl'
        if not summaries_path.exists():
            print('lap_summaries.jsonl not found at', summaries_path)
            return 2
        # read summaries and either dry-run or insert into a collection
        count = 0
        with summaries_path.open('r', encoding='utf-8') as sf:
            for line in sf:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                count += 1
        if args.dry_run:
            print('(dry-run) Would ingest', count, 'lap_summary records from', summaries_path)
            return 0
        # perform actual insert/upsert
        mongo_uri = args.mongo_uri or os.environ.get('MONGODB_URI')
        if not mongo_uri:
            print('MongoDB URI required via --mongo-uri or MONGODB_URI env var')
            return 2
        client = MongoClient(mongo_uri)
        # choose DB and collection
        db_name_raw = args.db or (root.name + '_lap_summaries')
        db_name = sanitize_db_name(db_name_raw)
        coll_name = args.collection_prefix + '_lap_summaries' if args.collection_prefix else 'lap_summaries'
        db = client[db_name]
        coll = db[coll_name]
        if args.drop:
            print('Dropping collection', db_name, coll_name)
            coll.drop()
        inserted = 0
        upserted = 0
        with summaries_path.open('r', encoding='utf-8') as sf:
            for line in sf:
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                # ensure an _id: use driverId + session + lapNumber where possible
                _id = None
                try:
                    _id = f"{rec.get('driverId')}_{rec.get('session')}_{int(rec.get('lapNumber') or 0)}"
                except Exception:
                    _id = None
                if _id:
                    rec['_id'] = _id
                try:
                    if args.upsert:
                        coll.replace_one({'_id': rec.get('_id')}, rec, upsert=True)
                        upserted += 1
                    else:
                        coll.insert_one(rec)
                        inserted += 1
                except Exception as e:
                    print('Failed to insert summary record', e)
        print('Ingestion complete. inserted=', inserted, 'upserted=', upserted)
        return 0

    mongo_uri = args.mongo_uri or os.environ.get('MONGODB_URI')
    if not mongo_uri and not args.dry_run:
        print('MongoDB URI required via --mongo-uri or MONGODB_URI env var (unless --dry-run)')
        return 2

    # create client only when necessary (skip if dry-run to avoid requiring a real URI)
    client = None
    if not args.dry_run:
        try:
            client = MongoClient(mongo_uri)
            client.admin.command('ping')
        except Exception as e:
            print('Failed to connect to MongoDB. This is often caused by:')
            print('- Incorrect username or password (remember to percent-encode special characters)')
            print("- Using the wrong connection string format (SRV vs direct) or missing authSource")
            print('- Network/IP access list blocking the client IP in Atlas')
            print('- The Atlas user lacks required roles on the target database')
            print('Full error:', repr(e))
            return 3

    def simple_db_name(event_or_session: str, year: str) -> str:
        # Build DB name like '2025_FORMULA_1_ETIHAD_AIRWAYS_RACE' or '<event>_<year>'
        base = (event_or_session or '').replace(' ', '_')
        if year:
            return f"{base}_{year}"
        return base

    processed = 0
    max_proc = int(args.max) if args.max is not None else None
    one_per_folder = args.one_per_folder

    # If one_per_folder, collapse files by parent folder and pick one sample per folder
    if one_per_folder:
        folders = {}
        for f in files:
            parent = f.parent
            if parent not in folders:
                folders[parent] = f
        files = list(folders.values())
    for p in files:
        d = load_json(p)
        if d is None:
            continue

        # Determine DB name (prefer CLI --db, else event/session from JSON)
        event_or_session = args.db or d.get('event') or d.get('session') or ''
        if not event_or_session:
            try:
                rel = p.resolve().relative_to(Path(args.path).resolve())
                event_or_session = rel.parts[0] if rel.parts else p.parent.name
            except Exception:
                event_or_session = p.parent.name
        # Build DB name as: <year>_<first4_tokens_after_year>_<SESSIONTYPE>
        # Example: 2025_FORMULA_1_ETIHAD_AIRWAYS_RACE
        raw_main = str(event_or_session or '').split('__')[0]
        session_type = str(event_or_session or '').split('__')[-1] if '__' in str(event_or_session or '') else ''
        tokens = [t for t in re.split(r'[_\s]+', raw_main) if t]
        year_token = tokens[0] if tokens and re.fullmatch(r'\d{4}', tokens[0]) else ''
        year = year_token or str(d.get('year') or '').strip()
        series_tokens = tokens[1:5] if len(tokens) > 1 else tokens[:]
        series_part = '_'.join(series_tokens) if series_tokens else raw_main.replace(' ', '_')
        session_short = (session_type or '').replace(' ', '_') or (str(d.get('session') or '') or '').split('__')[-1]
        session_short = session_short.upper() if session_short else 'RACE'
        if year:
            db_name_raw = f"{year}_{series_part}_{session_short}"
        else:
            db_name_raw = f"{series_part}_{session_short}"
        # sanitize DB name to comply with Atlas limits
        db_name = sanitize_db_name(db_name_raw)

        # Collection name: when one_per_folder -> use folder name; otherwise use driver code
        if one_per_folder:
            coll_name = p.parent.name.replace(' ', '_')
        else:
            driver = (d.get('driver_code') or (d.get('driver') or {}).get('code') or p.stem).replace(' ', '_')
            coll_name = driver if not args.collection_prefix else f"{args.collection_prefix}_{driver}"

        # Only access Mongo client when not in dry-run
        db = None
        coll = None
        if not args.dry_run:
            db = client[db_name]
            coll = db[coll_name]
            if args.drop:
                print('Dropping collection', db_name, coll_name)
                coll.drop()

        # If one_per_folder, create a simple ID: <FOLDER>_SAMPLE
        if one_per_folder:
            folder_name = p.parent.name.replace(' ', '_')
            _id = folder_name
            # add metadata so it's clear which file was sampled
            d['_id'] = _id
            d['_sample_from'] = str(p.name)
        else:
            # Build requested _id format: DRIVER_SESSION_LAPn -> ALB_RACE_LAP1
            raw_session = (d.get('session') or '')
            if args.short_session and raw_session:
                if '__' in raw_session:
                    session_val = raw_session.split('__')[-1]
                elif '_' in raw_session:
                    session_val = raw_session.split('_')[-1]
                else:
                    session_val = raw_session
            else:
                session_val = raw_session
            session_val = (session_val or db_name).replace(' ', '_').upper()
            driver_val = driver.replace(' ', '_')
            lapnum = d.get('lap_number') or (d.get('lap') or {}).get('LapNumber')
            # If lap number is available, set a deterministic string _id: DRIVER_SESSION_LAP<n>
            if lapnum is not None:
                try:
                    lapnum_int = int(float(lapnum))
                    _id = f"{driver_val}_{session_val}_LAP{lapnum_int}"
                    d['_id'] = _id
                except Exception:
                    _id = f"{driver_val}_{session_val}_LAP{str(lapnum)}"
                    d['_id'] = _id
            else:
                # fallback to filename-based id
                lap_part = p.stem.replace(' ', '_')
                _id = f"{driver_val}_{session_val}_{lap_part}".replace(' ', '_')
                d['_id'] = _id

        # Accept optional CLI arg to record which track reference file was used
        if args.track_ref_file:
            try:
                processing = d.get('processing') or {}
                processing['track_ref_file'] = str(args.track_ref_file)
                d['processing'] = processing
            except Exception:
                pass

        # compute lightweight summaries/diagnostics if possible
        try:
            resampled = d.get('resampled') or []
            sample_count = len(resampled) if isinstance(resampled, list) else 0
            projected_count = 0
            clamped_count = 0
            speeds = []
            accels = []
            jerks = []
            proj_dists = []
            s_values = []
            for s in resampled:
                if not isinstance(s, dict):
                    continue
                if ('x' in s and 'y' in s) and (('s' in s) or ('_s_raw' in s) or ('_s_clamped' in s)):
                    projected_count += 1
                if s.get('_s_clamped'):
                    clamped_count += 1
                # support a few common numeric keys
                sp = s.get('speed_m_s') or s.get('speed')
                if sp is not None:
                    try:
                        speeds.append(float(sp))
                    except Exception:
                        pass
                a = s.get('accel_m_s2') or s.get('accel')
                if a is not None:
                    try:
                        accels.append(float(a))
                    except Exception:
                        pass
                j = s.get('jerk_m_s3') or s.get('jerk')
                if j is not None:
                    try:
                        jerks.append(float(j))
                    except Exception:
                        pass
                pd = s.get('proj_distance_m') or s.get('proj_distance')
                if pd is not None:
                    try:
                        proj_dists.append(abs(float(pd)))
                    except Exception:
                        pass
                s_val = s.get('s')
                if s_val is not None:
                    try:
                        s_values.append(float(s_val))
                    except Exception:
                        pass
            clamped_fraction = (clamped_count / sample_count) if sample_count else 0.0
            # compute s-deltas
            max_s_delta = None
            median_s_delta = None
            if len(s_values) >= 2:
                diffs = [abs(b - a) for a, b in zip(s_values[:-1], s_values[1:])]
                try:
                    max_s_delta = max(diffs)
                    median_s_delta = median(diffs)
                except Exception:
                    pass

            derived_metrics = {
                'max_speed_m_s': max(speeds) if speeds else None,
                'median_speed_m_s': median(speeds) if speeds else None,
                'max_accel_m_s2': max(accels) if accels else None,
                'max_decel_m_s2': min(accels) if accels else None,
                'max_jerk_m_s3': max(jerks) if jerks else None,
            }
            samples_summary = {
                'sample_count': sample_count,
                'projected_count': projected_count,
                'clamped_count': clamped_count,
                'clamped_fraction': clamped_fraction,
                'max_proj_distance_m': max(proj_dists) if proj_dists else None,
            }
            # Identify top-N projection issues (largest proj_distance)
            proj_issues = []
            try:
                top_n = int(args.top_n_proj)
            except Exception:
                top_n = 5
            if proj_dists:
                # collect tuples (idx, proj_distance, s_raw, x, y, t)
                issue_rows = []
                for idx, s in enumerate(resampled):
                    if not isinstance(s, dict):
                        continue
                    pd = s.get('proj_distance_m') or s.get('proj_distance')
                    if pd is None:
                        continue
                    try:
                        pdv = abs(float(pd))
                    except Exception:
                        continue
                    s_raw = s.get('_s_raw') or s.get('s')
                    x = s.get('x') or s.get('X') or s.get('GlobalX')
                    y = s.get('y') or s.get('Y') or s.get('GlobalY')
                    t = s.get('t') or s.get('time') or s.get('st')
                    issue_rows.append((idx, pdv, s_raw, x, y, t))
                issue_rows = sorted(issue_rows, key=lambda r: r[1], reverse=True)
                for item in issue_rows[:top_n]:
                    proj_issues.append({
                        'idx': item[0],
                        'proj_distance_m': item[1],
                        's_raw': item[2],
                        'x': item[3],
                        'y': item[4],
                        't': item[5],
                    })
            d['projection_issues'] = proj_issues
            track_projection = {
                'max_s_delta': max_s_delta,
                'median_s_delta': median_s_delta,
            }
            # attach processing metadata (do not override existing processing info)
            processing = d.get('processing') or {}
            processing.setdefault('pipeline_version', os.environ.get('PIPELINE_VERSION'))
            processing['upload_run_ts'] = datetime.utcnow().isoformat() + 'Z'
            # prefer existing track_ref_file value if present
            # leave full provenance to the pipeline which should have added more details
            d['processing'] = processing
            d['samples_summary'] = samples_summary
            d['derived_metrics'] = derived_metrics
            d['track_projection'] = track_projection
            # quality flags
            flags = []
            if clamped_fraction > 0.05:
                flags.append('high_clamped_fraction')
            if samples_summary.get('max_proj_distance_m') and samples_summary['max_proj_distance_m'] > 20:
                flags.append('large_projection_distance')
            if max_s_delta and max_s_delta > 1000:
                flags.append('large_s_jumps')
            if flags:
                d['quality_flags'] = flags
        except Exception:
            # non-fatal: do not prevent upload on diagnostic errors
            pass

        # Optionally store per-sample records into a lap_samples collection for problematic laps
        store_samples_threshold = None
        try:
            if args.store_samples_threshold is not None:
                store_samples_threshold = float(args.store_samples_threshold)
        except Exception:
            store_samples_threshold = None

        samples_to_store = []
        if store_samples_threshold is not None and samples_summary.get('clamped_fraction') is not None and samples_summary['clamped_fraction'] >= store_samples_threshold:
            # prepare compact per-sample docs
            for idx, s in enumerate(resampled):
                if not isinstance(s, dict):
                    continue
                sample_doc = {
                    'lap_id': _id,
                    'idx': idx,
                }
                for key in ('t', 'st', 'time', 'x', 'X', 'y', 'Y', 's', '_s_raw', '_s_clamped', 'proj_distance_m', 'speed_m_s', 'accel_m_s2', 'jerk_m_s3', 'lateral_m'):
                    if key in s:
                        try:
                            sample_doc[key] = s.get(key)
                        except Exception:
                            pass
                samples_to_store.append(sample_doc)

        if args.dry_run:
            print('(dry-run) Would upsert into', f'{db_name}.{coll_name}', f'_id={_id}', 'from', p,
                  'samples=', d.get('samples_summary', {}).get('sample_count'),
                  'projected=', d.get('samples_summary', {}).get('projected_count'),
                  'clamped_frac=', d.get('samples_summary', {}).get('clamped_fraction'))
            processed += 1
            if max_proc and processed >= max_proc:
                break
            continue
            processed += 1
            if max_proc and processed >= max_proc:
                break
            continue

        try:
            if args.upsert:
                coll.replace_one({'_id': _id}, d, upsert=True)
                print('Upserted', p, '->', f'{db_name}.{coll_name}', '_id=', _id)
            else:
                coll.insert_one(d)
                print('Inserted', p, '->', f'{db_name}.{coll_name}', '_id=', _id)
            processed += 1
        except Exception as e:
            print('Failed to write', p, e)

        # If configured, write per-sample compact documents to lap_samples collection for problematic laps
        if samples_to_store and client is not None:
            try:
                sample_coll = db.get_collection('lap_samples')
                # insert many (could be large) — use insert_many
                sample_coll.insert_many(samples_to_store)
                print('Wrote', len(samples_to_store), 'sample docs to', f'{db_name}.lap_samples', 'for lap', _id)
            except Exception as e:
                print('Failed to write lap_samples for', p, e)

        if max_proc and processed >= max_proc:
            break

    print('Upload complete. Total processed:', processed)
    return 0


def parse_args():
    p = argparse.ArgumentParser(description='Upload lap JSONs to MongoDB')
    p.add_argument('--mongo-uri', type=str, default=None)
    p.add_argument('--path', type=str, default='data/lap_jsons', help='Root folder with lap JSONs')
    p.add_argument('--db', type=str, default=None, help='Target DB name (default: use session/event from JSON)')
    p.add_argument('--collection-prefix', type=str, default=None, help='Prefix for collections (default: none — use driver code like summaries uploader)')
    p.add_argument('--drop', action='store_true', help='Drop target collections before upload')
    p.add_argument('--dry-run', action='store_true', help='Do not write to DB, only print actions')
    p.add_argument('--upsert', action='store_true', help='Use upsert (replace_one) when writing')
    p.add_argument('--short-session', dest='short_session', action='store_true', help='Use short session names for _id (e.g., RACE)')
    p.add_argument('--no-short-session', dest='short_session', action='store_false', help='Do not shorten session names')
    p.set_defaults(short_session=True)
    p.add_argument('--max', type=int, default=None, help='Optional max number of files to process (useful for dry-run)')
    p.add_argument('--one-per-folder', dest='one_per_folder', action='store_true', help='Upload one representative document per driver folder')
    p.add_argument('--no-one-per-folder', dest='one_per_folder', action='store_false', help='Upload every lap file individually')
    p.set_defaults(one_per_folder=True)
    p.add_argument('--ingest-lap-summaries', dest='ingest_lap_summaries', action='store_true', help='Ingest lap_summaries.jsonl from the provided path instead of scanning lap jsons')
    p.add_argument('--no-ingest-lap-summaries', dest='ingest_lap_summaries', action='store_false')
    p.set_defaults(ingest_lap_summaries=False)
    p.add_argument('--track-ref-file', type=str, default=None, help='Optional track reference file used for enrichment (record in processing.track_ref_file)')
    p.add_argument('--top-n-proj', type=int, default=5, help='Number of top projection issues to promote into projection_issues')
    p.add_argument('--store-samples-threshold', type=float, default=None, help='If clamped_fraction >= threshold, store compact per-sample docs in lap_samples collection')
    p.add_argument('--match', type=str, default=None, help='Comma-separated substrings; only process files whose path contains any substring')
    p.add_argument('--preset', type=str, default=None, help='Preset name to apply (overrides some flags)')
    return p.parse_args()


if __name__ == '__main__':
    args = parse_args()
    raise SystemExit(run(args))
