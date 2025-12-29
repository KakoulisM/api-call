#!/usr/bin/env python3
"""Run the full pipeline end-to-end for first-time and repeatable runs.

This script is intended to be run manually from the repository root. It will:
- fetch the latest session data (via fetch_latest_save_local.py)
- consolidate raw CSVs into per-driver JSONs
- assign turns, normalize, write full turn files (if present)
- generate turn summaries
- split driver summaries into per-lap JSONs
- compute canonical lap summaries (JSONL + Parquet)
- optionally run dry-run or live uploads to MongoDB

The default behavior is safe: all uploads run in dry-run unless --no-dry-run is passed.
"""

#python scripts/run_full_pipeline.py --force --no-upload
#python "c:\repositories\api call\scripts\run_full_pipeline.py" --execute
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path
from datetime import datetime, timezone
import logging
import shutil
import os
import json
import tempfile

# Attempt to load .env so MONGODB_URI can be read from it. If python-dotenv
# is not installed we'll continue silently (the env var may be set externally).
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    logging.getLogger(__name__).debug('python-dotenv not available; skipping .env load')


def run(cmd: list[str], cwd: Path | None = None, fatal: bool = True) -> int:
    logging.info('Running: %s', ' '.join(cmd))
    res = subprocess.run(cmd, shell=False, cwd=str(cwd) if cwd else None)
    logging.info('Exit code: %s', res.returncode)
    if res.returncode != 0 and fatal:
        raise SystemExit(res.returncode)
    return res.returncode


def detect_latest_event(data_root: Path) -> tuple[Path, str]:
    """Detect the most recent event folder under `data/`.

    Ignore non-event directories like `runs/` by requiring the folder to contain
    at least one of the expected session files: `laps.csv`, `event.json`, or `drivers.json`.
    """
    if not data_root.exists():
        return None, ''
    candidates = []
    for p in data_root.iterdir():
        if not p.is_dir():
            continue
        # check for indicative files
        if (p / 'laps.csv').exists() or (p / 'event.json').exists() or (p / 'drivers.json').exists():
            candidates.append(p)
    if not candidates:
        return None, ''
    latest = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)[0]
    return latest, latest.name


def main():
    p = argparse.ArgumentParser(description='Run full ETL pipeline (first-run friendly)')
    p.add_argument('--no-upload', action='store_true', help='Disable all uploads')
    p.add_argument('--dry-run', action='store_true', help='Explicitly request dry-run of uploads')
    p.add_argument('--execute', action='store_true', help='Perform live uploads (overrides dry-run). This is the single flag for live execution.')
    p.add_argument('--skip-tests', action='store_true', help='Skip running unit tests before upload')
    # Default mongo uri from environment variable MONGODB_URI (possibly loaded from .env)
    default_mongo = os.environ.get('MONGODB_URI')
    p.add_argument('--mongo-uri', type=str, default=default_mongo, help='MongoDB connection string to pass to uploader (defaults to MONGODB_URI from .env)')
    p.add_argument('--force', action='store_true', help='Force run even if a processed marker exists for the event')
    p.add_argument('--wait-for-trigger', action='store_true', help='Wait for a trigger file before running the pipeline for a detected event')
    p.add_argument('--trigger-path', type=str, default=None, help='Path to trigger file to wait for (default: data/runs/<event>.trigger)')
    p.add_argument('--poll-interval', type=int, default=60, help='Seconds between checks when waiting for a trigger file')
    p.add_argument('--split-laps', action='store_true', help='Run lap splitting step explicitly')
    p.add_argument('--out-suffix', type=str, default=None, help='Suffix to append to auto out dir (useful for uniqueness)')
    # build/enrich behavior: enabled by default for convenience. Use the --no-* flags to opt out.
    p.add_argument('--no-build-track', action='store_true', help="Don't build track centerline from lap JSONs")
    p.add_argument('--track-out', type=str, default=None, help='Path to write track reference JSON (default: data/track_reference/<event>.json)')
    p.add_argument('--no-enrich-resampled', action='store_true', help="Don't enrich resampled telemetry with s-coordinate using track reference")
    p.add_argument('--enrich-out', type=str, default=None, help='Output folder for enriched turn summaries (default: data_json_turns_summaries_enriched/<year>/<event>)')
    # Optional auto-fix steps for track reference quality
    p.add_argument('--no-stitch-track', action='store_true', help="Don't run greedy nearest-neighbor stitching to reorder track points before building reference")
    p.add_argument('--no-clean-track', action='store_true', help="Don't remove large gaps from stitched track and resample to produce a cleaned centerline")
    p.add_argument('--clean-threshold', type=float, default=1000.0, help='Gap threshold in meters to consider a centerline segment a break (used by cleaning)')
    p.add_argument('--s-window', type=float, default=200.0, help='Maximum allowed change in s between consecutive samples; used to clamp s changes (meters). Set to 0 to disable')
    p.add_argument('--no-prune', action='store_true', help="Don't run post-upload pruning/cleanup")
    p.add_argument('--prune-folders', type=str, default=None, help='Comma-separated list of paths (repo-relative) to prune after upload')
    p.add_argument('--prune-zip', action='store_true', help='When pruning, zip folder to runs/archives before deleting')
    p.add_argument('--cleanup-presets', type=str, default=None, help='Comma-separated cleanup presets to run after uploads (overrides defaults). Use "none" to skip presets.')
    p.add_argument('--upload-preset', type=str, default='notebook_files', help='Preset name to use for upload scripts (overrides match/flags).')
    args = p.parse_args()

    # Defaults for upload/quality thresholds (race-engineer defaults)
    STORE_SAMPLES_THRESHOLD_DEFAULT = float(os.environ.get('STORE_SAMPLES_THRESHOLD', '0.05'))
    TOP_N_PROJ_DEFAULT = int(os.environ.get('TOP_N_PROJ', '5'))
    EVENT_CLAMPED_THRESHOLD_DEFAULT = float(os.environ.get('EVENT_CLAMPED_THRESHOLD', '0.05'))

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    repo_root = Path(__file__).resolve().parents[1]
    logging.info('Repo root: %s', repo_root)

    # Decide whether we will actually perform live uploads early so other steps can respect dry-run
    execute_live = False
    if args.execute:
        execute_live = True
    elif args.mongo_uri and not args.dry_run:
        # user provided a mongo uri and did not request dry-run -> assume live
        execute_live = True

    # 1) Fetch latest session & telemetry (this will create data/ folder)
    run([sys.executable, 'fetch_latest_save_local.py', '--latest', '--fetch-telemetry'], cwd=repo_root)

    # 2) Consolidate raw telemetry into data_json (per-driver JSONs)
    run([sys.executable, 'scripts/consolidate_to_json.py'], cwd=repo_root)

    # 3) Assign turns
    run([sys.executable, 'scripts/add_turn_checkpoints.py'], cwd=repo_root)

    # 4) Normalize driver files
    run([sys.executable, 'scripts/normalize_driver_files.py'], cwd=repo_root)

    # 5) Write full turn files if available
    full_script = repo_root / 'scripts' / 'write_full_turn_files.py'
    if full_script.exists():
        run([sys.executable, str(full_script)], cwd=repo_root)
    else:
        logging.info('No write_full_turn_files.py script present; skipping')

    # 6) Generate turn summaries
    run([sys.executable, 'scripts/generate_turn_summaries.py'], cwd=repo_root)

    # 7) Detect latest event under data/
    data_root = repo_root / 'data'
    latest_dir, event_name = detect_latest_event(data_root)
    if latest_dir is None:
        logging.error('No event folders detected under data/. Cannot continue.')
        raise SystemExit(2)
    # try to extract year
    year = 'unknown'
    for tok in event_name.split('_'):
        if tok.isdigit() and len(tok) == 4:
            year = tok
            break
    logging.info('Detected latest event: %s (year: %s)', event_name, year)

    # Check for processed marker: data/runs/<event>.done
    runs_dir = repo_root / 'data' / 'runs'
    runs_dir.mkdir(parents=True, exist_ok=True)
    marker_file = runs_dir / f"{event_name}.done"
    if marker_file.exists() and not args.force:
        # If user explicitly requested execution (or provided a mongo-uri), treat this as an override
        if args.execute or args.mongo_uri:
            logging.warning('Event %s already processed (marker found at %s) but --execute or --mongo-uri provided; proceeding anyway.', event_name, marker_file)
        else:
            logging.info('Event %s already processed (marker found at %s). Use --force or --execute to override. Exiting.', event_name, marker_file)
            return

    # Optionally wait for a trigger file before running processing for this event
    if args.wait_for_trigger and not args.force:
        if args.trigger_path:
            trigger = Path(args.trigger_path)
        else:
            trigger = runs_dir / f"{event_name}.trigger"
        logging.info('Waiting for trigger file at %s (poll interval %ss)', trigger, args.poll_interval)
        import time
        while not trigger.exists():
            logging.info('Trigger not present yet; sleeping %s seconds...', args.poll_interval)
            time.sleep(args.poll_interval)
        logging.info('Trigger detected at %s; proceeding with pipeline', trigger)

    # 8) Split driver summaries into lap JSONs (write to data/lap_jsons/<event>)
    lap_jsons_out = repo_root / 'data' / 'lap_jsons' / event_name
    # Prefer enriched turn summaries if present
    enriched_candidate = repo_root / 'data_json_turns_summaries_enriched' / year / event_name
    if enriched_candidate.exists():
        logging.info('Using enriched turn summaries from %s', enriched_candidate)
        turns_src = enriched_candidate
    else:
        turns_src = repo_root / 'data_json_turns_summaries' / year / event_name
        if not turns_src.exists():
            turns_src = repo_root / 'data_json_turns_summaries' / year
        if not turns_src.exists():
            turns_src = repo_root / 'data_json_turns_summaries'

    # Always run splitter so lap JSONs are created automatically
    logging.info('Running splitter to produce lap JSONs from turn summaries: %s -> %s', turns_src, lap_jsons_out)
    lap_jsons_out.mkdir(parents=True, exist_ok=True)
    run([sys.executable, 'scripts/split_driver_into_lap_jsons.py', str(turns_src), '--out', str(lap_jsons_out)], cwd=repo_root)

    # Build a track reference from the generated lap JSONs by default unless opted out
    track_ref_path = None
    if not args.no_build_track:
        # default track output
        if args.track_out:
            track_ref_path = Path(args.track_out)
        else:
            track_ref_path = repo_root / 'data' / 'track_reference' / f"{event_name}.json"
        # gather candidate X,Y points from lap JSONs by recursively searching for any
        # 'resampled' arrays nested anywhere in the JSON. Accept several common
        # coordinate key names for robustness.
        def _collect_xy_from_obj(obj):
            pts_local = []
            if isinstance(obj, dict):
                for k, v in obj.items():
                    if k == 'resampled' and isinstance(v, list):
                        for s in v:
                            if not isinstance(s, dict):
                                continue
                            # common X keys, common Y keys
                            x = None
                            y = None
                            for kx in ('X', 'x', 'GlobalX', 'global_x', 'WorldX', 'worldX', 'PosX', 'posX'):
                                if kx in s:
                                    x = s.get(kx)
                                    break
                            for ky in ('Y', 'y', 'GlobalY', 'global_y', 'WorldY', 'worldY', 'PosY', 'posY'):
                                if ky in s:
                                    y = s.get(ky)
                                    break
                            if x is None or y is None:
                                continue
                            try:
                                pts_local.append((float(x), float(y)))
                            except Exception:
                                continue
                    else:
                        pts_local.extend(_collect_xy_from_obj(v))
            elif isinstance(obj, list):
                for item in obj:
                    pts_local.extend(_collect_xy_from_obj(item))
            return pts_local

        pts = []
        for p in lap_jsons_out.rglob('*.json'):
            try:
                with open(p, 'r', encoding='utf-8') as f:
                    obj = json.load(f)
            except Exception:
                continue
            pts.extend(_collect_xy_from_obj(obj))
        if not pts:
            logging.warning('No XY points found in %s; cannot build track reference', lap_jsons_out)
        else:
            logging.info('Collected %d XY points from lap JSONs (sample from %s)', len(pts), lap_jsons_out)
            # optionally downsample points if excessively many
            if len(pts) > 200000:
                logging.info('Downsampling points from %d to 200000 for performance', len(pts))
                pts = pts[::max(1, len(pts)//200000)]
        # write temporary points file and call the build script
            with tempfile.NamedTemporaryFile('w', delete=False, suffix='.json', encoding='utf-8') as tf:
                json.dump({'points': pts}, tf)
                tf_name = tf.name
            try:
                # Optionally stitch prior to building: call our small stitch script which writes a _stitched.json
                stitched_path = None
                if not args.no_stitch_track:
                    stitched_path = repo_root / 'data' / 'track_reference' / f"{event_name}_stitched.json"
                    # pass the temporary points file to the stitcher so it can operate on collected pts
                    run([sys.executable, 'scripts/rebuild_track_centerline.py', tf_name, str(stitched_path)], cwd=repo_root)
                    logging.info('Stitched track written to %s', stitched_path)

                # Build base track reference (this will use the collected pts)
                run([sys.executable, 'scripts/build_track_reference.py', tf_name, str(track_ref_path)], cwd=repo_root)
                logging.info('Built track reference at %s', track_ref_path)

                # Optionally clean/resample the produced track reference
                if not args.no_clean_track:
                    cleaned_path = repo_root / 'data' / 'track_reference' / f"{event_name}_cleaned.json"
                    # call our cleanup script which reads the stitched/track file and writes cleaned
                    run([sys.executable, 'scripts/clean_and_resample_centerline.py'], cwd=repo_root)
                    logging.info('Cleaned/resampled track written to %s', cleaned_path)
                    # prefer cleaned_path for downstream
                    track_ref_path = cleaned_path
                else:
                    # If stitch ran but clean is disabled, prefer stitched file if it exists
                    if not args.no_stitch_track:
                        possible = repo_root / 'data' / 'track_reference' / f"{event_name}_stitched.json"
                        if possible.exists():
                            track_ref_path = possible
            finally:
                try:
                    Path(tf_name).unlink()
                except Exception:
                    pass

    # Enrich turn summaries with s using the produced track reference by default unless opted out
    if not args.no_enrich_resampled:
        if args.enrich_out:
            enrich_out = Path(args.enrich_out)
        else:
            enrich_out = repo_root / 'data_json_turns_summaries_enriched' / year / event_name
        # determine track reference path
        if args.track_out:
            trp = Path(args.track_out)
        else:
            # prefer the one we just created, otherwise look under data/track_reference
            trp = track_ref_path or (repo_root / 'data' / 'track_reference' / f"{event_name}.json")
        if not trp or not trp.exists():
            logging.error('Track reference not found at %s; cannot enrich resampled telemetry', trp)
        else:
            enrich_cmd = [sys.executable, 'scripts/enrich_resample.py', '--track', str(trp), '--input', str(turns_src), '--output', str(enrich_out)]
            if args.s_window:
                enrich_cmd += ['--s-window', str(args.s_window)]
            run(enrich_cmd, cwd=repo_root)

    # If we produced/selected a track_ref_path, upload it to MongoDB (dry-run by default)
    if track_ref_path and track_ref_path.exists():
        upload_tracks_cmd = [sys.executable, 'scripts/upload_tracks_to_mongo.py', '--path', str(track_ref_path.parent)]
        if args.mongo_uri:
            upload_tracks_cmd += ['--mongo-uri', args.mongo_uri, '--db', f'{event_name}_tracks']
        # apply upload preset if provided
        if args.upload_preset:
            upload_tracks_cmd += ['--preset', args.upload_preset]
        if not execute_live:
            upload_tracks_cmd += ['--dry-run']
        logging.info('Uploading track references (dry-run=%s) from %s', not execute_live, track_ref_path.parent)
        run(upload_tracks_cmd, cwd=repo_root, fatal=False)

    # 9) Compute lap summaries — create a timestamped outdir to avoid accidental overwrite
    ts = datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
    suffix = f"_{args.out_suffix}" if args.out_suffix else f"_{ts}"
    out_dir = repo_root / 'data_json' / year / f"{event_name}{suffix}"
    run([sys.executable, 'scripts/compute_lap_summaries.py', '--data-root', 'data', '--lap-jsons-root', str(repo_root / 'data' / 'lap_jsons'), '--event', event_name, '--out-dir', str(out_dir)], cwd=repo_root)

    # Copy lap_summaries.jsonl into a deterministic test folder so unit tests can find it
    try:
        test_out_dir = repo_root / 'data_json' / year / f"{event_name}_test_full"
        test_out_dir.mkdir(parents=True, exist_ok=True)
        computed_jsonl = out_dir / 'lap_summaries.jsonl'
        if computed_jsonl.exists():
            shutil.copy2(str(computed_jsonl), str(test_out_dir / 'lap_summaries.jsonl'))
            logging.info('Copied %s -> %s for tests', computed_jsonl, test_out_dir / 'lap_summaries.jsonl')
        else:
            logging.warning('Expected lap_summaries.jsonl not found at %s; tests may fail', computed_jsonl)
    except Exception as e:
        logging.warning('Failed to copy lap_summaries.jsonl for tests: %s', e)

    # 10) Upload step
    # Run unit tests before uploads unless skipped
    if args.no_upload:
        logging.info('Uploads disabled via --no-upload')
        return

    if not args.skip_tests:
        # Ensure tests can find the lap_summaries.jsonl at a deterministic path
        # Some tests expect a folder named '<event>_test_full' under data_json/<year>
        try:
            test_out_dir = repo_root / 'data_json' / year / f"{event_name}_test_full"
            test_out_dir.mkdir(parents=True, exist_ok=True)
            src_jsonl = out_dir / 'lap_summaries.jsonl'
            if src_jsonl.exists():
                dst = test_out_dir / 'lap_summaries.jsonl'
                shutil.copy2(src_jsonl, dst)
                logging.info('Copied %s -> %s for test consumption', src_jsonl, dst)
            else:
                # Fallback: search any data_json for a lap_summaries.jsonl related to this event
                candidates = list((repo_root / 'data_json').rglob('lap_summaries.jsonl'))
                candidates = [p for p in candidates if event_name in str(p.parent) or event_name in str(p)]
                if candidates:
                    # prefer most recent
                    best = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)[0]
                    dst = test_out_dir / 'lap_summaries.jsonl'
                    shutil.copy2(best, dst)
                    logging.info('Copied fallback %s -> %s for tests', best, dst)
                else:
                    logging.warning('Expected lap_summaries.jsonl at %s for tests, and no fallback found', src_jsonl)
        except Exception as e:
            logging.warning('Failed to prepare test folder for lap_summaries: %s', e)

        logging.info('Running unit tests before uploads')
        # run pytest; abort if tests fail
        run([sys.executable, '-m', 'pytest', '-q'], cwd=repo_root)
    else:
        logging.info('--skip-tests specified; skipping unit tests')
    # Decide whether we will actually perform live uploads
    execute_live = False
    if args.execute:
        execute_live = True
    elif args.mongo_uri and not args.dry_run:
        # user provided a mongo uri and did not request dry-run -> assume live
        execute_live = True

    # prefer enriched turn summaries for upload if present
    turns_upload_path = None
    enriched_candidate = repo_root / 'data_json_turns_summaries_enriched' / year / event_name
    if enriched_candidate.exists():
        turns_upload_path = enriched_candidate
    else:
        turns_upload_path = repo_root / 'data_json_turns_summaries' / year / event_name
        if not turns_upload_path.exists():
            turns_upload_path = repo_root / 'data_json_turns_summaries' / year
        if not turns_upload_path.exists():
            turns_upload_path = repo_root / 'data_json_turns_summaries'

    upload_args = [sys.executable, 'scripts/upload_summaries_to_mongo.py', '--upsert', '--path', str(turns_upload_path)]
    # prefer explicit mongo uri
    if args.mongo_uri:
        upload_args += ['--mongo-uri', args.mongo_uri]
    if args.upload_preset:
        upload_args += ['--preset', args.upload_preset]
    # add --dry-run unless execute_live is true
    if not execute_live:
        upload_args += ['--dry-run']

    logging.info('Upload mode: %s', 'LIVE' if execute_live else 'DRY-RUN')
    # Run uploader but don't fatal-exit here; capture return code to decide marker write
    rc_summaries = run(upload_args, cwd=repo_root, fatal=False)

    # Upload individual lap JSONs from data/lap_jsons/<event> (upload all laps, not the consolidated jsonl)
    lap_jsons_event_dir = repo_root / 'data' / 'lap_jsons' / event_name
    if lap_jsons_event_dir.exists():
        upload_laps_cmd = [sys.executable, 'scripts/upload_lap_jsons_to_mongo.py', '--path', str(lap_jsons_event_dir)]
        if args.mongo_uri:
            upload_laps_cmd += ['--mongo-uri', args.mongo_uri]
        if args.upload_preset:
            upload_laps_cmd += ['--preset', args.upload_preset]
        if track_ref_path and track_ref_path.exists():
            upload_laps_cmd += ['--track-ref-file', str(track_ref_path)]
        upload_laps_cmd += ['--top-n-proj', str(TOP_N_PROJ_DEFAULT), '--store-samples-threshold', str(STORE_SAMPLES_THRESHOLD_DEFAULT)]
        # default uploader behavior: upsert and upload every lap file (not one-per-folder)
        upload_laps_cmd += ['--upsert', '--no-one-per-folder']
        if not execute_live:
            upload_laps_cmd += ['--dry-run']
        rc_laps = run(upload_laps_cmd, cwd=repo_root, fatal=False)
    else:
        logging.warning('Lap JSONs folder not found at %s; skipping lap uploads', lap_jsons_event_dir)

    # Upload stints.json if present in the event folder
    stints_path = repo_root / 'data' / event_name / 'stints.json'
    if stints_path.exists():
        upload_stints_cmd = [sys.executable, 'scripts/upload_file_to_mongo.py', '--file', str(stints_path), '--collection', 'stints', '--upsert']
        # choose DB name consistent with other uploads if provided
        if args.mongo_uri:
            upload_stints_cmd += ['--mongo-uri', args.mongo_uri]
        if args.upload_preset:
            # pass-through; uploader will ignore but kept for consistency
            upload_stints_cmd += ['--preset', args.upload_preset]
        if not execute_live:
            upload_stints_cmd += ['--dry-run']
        logging.info('Uploading stints.json (dry-run=%s) from %s', not execute_live, stints_path)
        try:
            run(upload_stints_cmd, cwd=repo_root, fatal=False)
        except Exception as e:
            logging.warning('Stints upload failed: %s', e)

    logging.info('Full run completed. Outputs written to %s', out_dir)
    # Only write processed marker if uploads succeeded (or uploads were skipped)
    uploads_ok = True
    # if upload commands were run, ensure they returned 0
    if 'rc_summaries' in locals() and rc_summaries != 0:
        uploads_ok = False
    if 'rc_laps' in locals() and rc_laps != 0:
        uploads_ok = False

    try:
        if uploads_ok:
            if not marker_file.exists():
                marker_file.write_text(datetime.now(timezone.utc).isoformat())
                logging.info('Wrote processed marker at %s', marker_file)
            # write a processing report document to MongoDB (dry-run unless execute_live)
            report = {
                'event': event_name,
                'year': year,
                'run_ts': datetime.utcnow().isoformat() + 'Z',
                'pipeline': {
                    'version': os.environ.get('PIPELINE_VERSION'),
                    'steps': {
                        'build_track': not args.no_build_track,
                        'stitch_track': not args.no_stitch_track,
                        'clean_track': not args.no_clean_track,
                        'enrich_resampled': not args.no_enrich_resampled,
                        's_window': args.s_window,
                    }
                }
            }
            # attempt to write the report into a processing_reports collection
            try:
                if execute_live and args.mongo_uri:
                    from pymongo import MongoClient
                    import re, hashlib

                    def sanitize_db_name(name: str, max_bytes: int = 38) -> str:
                        if name is None:
                            return 'processing'
                        safe = re.sub(r"[\x00/.\\ ]+", '_', name)
                        b = safe.encode('utf-8')
                        if len(b) <= max_bytes:
                            return safe
                        h = hashlib.sha1(b).hexdigest()[:8]
                        return f"proc_{h}"

                    client = MongoClient(args.mongo_uri)
                    db_name = sanitize_db_name((event_name + '_processing').replace(' ', '_'))
                    db = client[db_name]
                    coll = db['processing_reports']
                    coll.insert_one(report)
                    logging.info('Wrote processing report to %s.processing_reports', db_name)
                else:
                    logging.info('(dry-run) Would write processing report: %s', report)
            except Exception as e:
                logging.warning('Failed to write processing report to MongoDB: %s', e)

            # Compute local event-level clamped fraction from lap JSONs and enforce threshold
            try:
                total_samples = 0
                total_clamped = 0
                for p in (repo_root / 'data' / 'lap_jsons' / event_name).rglob('*.json'):
                    try:
                        doc = json.loads(p.read_text(encoding='utf-8'))
                    except Exception:
                        continue
                    ss = doc.get('samples_summary') or {}
                    sc = ss.get('sample_count') or 0
                    cc = ss.get('clamped_count') or 0
                    total_samples += sc
                    total_clamped += cc
                event_clamped_frac = (total_clamped / total_samples) if total_samples else 0.0
                logging.info('Event-level clamped fraction: %.4f (threshold %.4f)', event_clamped_frac, EVENT_CLAMPED_THRESHOLD_DEFAULT)
                if event_clamped_frac > EVENT_CLAMPED_THRESHOLD_DEFAULT:
                    logging.error('Event clamped fraction %.4f exceeds threshold %.4f — failing run', event_clamped_frac, EVENT_CLAMPED_THRESHOLD_DEFAULT)
                    raise SystemExit(4)
            except SystemExit:
                raise
            except Exception as e:
                logging.warning('Failed to compute event-level clamped fraction: %s', e)

            # Post-upload pruning/cleanup (live only unless user explicitly requests dry-run)
            if not args.no_prune:
                try:
                    cleanup_cmd = [sys.executable, 'scripts/cleanup_workspace.py']
                    # Determine presets to run: if user provided --cleanup-presets use it; otherwise default to our recommended set
                    if args.cleanup_presets is not None:
                        presets = args.cleanup_presets
                    else:
                        presets = 'fastf1cache,prune_data_except_whitelist,zip_event_telemetry'
                    if presets.lower() != 'none':
                        cleanup_cmd += ['--presets', presets]
                        # pass event name for zip_event_telemetry preset
                        cleanup_cmd += ['--event', event_name]
                    # Also pass any user-specified prune-folders for backward compatibility
                    if args.prune_folders:
                        cleanup_cmd += ['--prune-folders', args.prune_folders]
                    if args.prune_zip or args.prune_zip:
                        cleanup_cmd += ['--zip-then-delete']
                    # respect dry-run unless executing live
                    if not execute_live:
                        cleanup_cmd += ['--dry-run']
                    logging.info('Running post-upload cleanup (dry-run=%s)', not execute_live)
                    run(cleanup_cmd, cwd=repo_root, fatal=False)
                except Exception as e:
                    logging.warning('Post-upload cleanup failed: %s', e)
        else:
            logging.warning('Not writing processed marker because one or more upload steps failed.')
    except Exception as e:
        logging.warning('Failed to write processed marker: %s', e)


if __name__ == '__main__':
    main()
