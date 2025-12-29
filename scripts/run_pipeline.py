#!/usr/bin/env python3
"""Auto-run pipeline: pick latest event under data/, run compute and ingestion (dry-run by default).

Usage:
  python scripts/run_pipeline.py [--data-root data] [--lap-jsons-root data/lap_jsons] [--dry-run]
"""
from pathlib import Path
import subprocess
import argparse
import sys


def find_latest_event(data_root: Path) -> Path:
    # look for directories under data_root and pick the most recently modified
    cand = [p for p in data_root.iterdir() if p.is_dir()]
    if not cand:
        raise FileNotFoundError(f"No event folders under {data_root}")
    cand_sorted = sorted(cand, key=lambda p: p.stat().st_mtime, reverse=True)
    return cand_sorted[0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--data-root', default='data', help='Root folder for raw data')
    p.add_argument('--lap-jsons-root', default='data/lap_jsons', help='Root folder for lap jsons')
    p.add_argument('--dry-run', action='store_true', default=True, help='Run in dry-run mode (do not write to Mongo)')
    p.add_argument('--no-dry-run', dest='dry_run', action='store_false', help='Perform live ingestion')
    args = p.parse_args()

    data_root = Path(args.data_root)
    lap_jsons_root = Path(args.lap_jsons_root)

    try:
        latest = find_latest_event(data_root)
    except FileNotFoundError as e:
        print(e)
        sys.exit(2)

    event = latest.name
    # build out_dir following earlier pattern
    year_token = None
    parts = event.split('_')
    if parts and parts[0].isdigit():
        year_token = parts[0]
    out_dir = Path('data_json') / (year_token or 'unknown') / (event + '_auto')

    print('Latest event detected:', event)
    print('Running compute_lap_summaries...')
    cmd_compute = [sys.executable, 'scripts/compute_lap_summaries.py', '--data-root', args.data_root, '--lap-jsons-root', args.lap_jsons_root, '--event', event, '--out-dir', str(out_dir)]
    subprocess.check_call(cmd_compute)

    print('Compute finished. Running ingestion dry-run...')
    cmd_ingest = [sys.executable, 'scripts/upload_lap_jsons_to_mongo.py', '--path', str(out_dir), '--ingest-lap-summaries', '--dry-run']
    if not args.dry_run:
        # remove dry-run flag to perform actual write
        cmd_ingest = [sys.executable, 'scripts/upload_lap_jsons_to_mongo.py', '--path', str(out_dir), '--ingest-lap-summaries']
    subprocess.check_call(cmd_ingest)

    print('Pipeline run complete (dry-run=' + str(args.dry_run) + ')')


if __name__ == '__main__':
    main()
