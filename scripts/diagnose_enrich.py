#!/usr/bin/env python3
"""Diagnostic helper for resampled/enrichment.

Usage:
  python scripts/diagnose_enrich.py         # auto-detect latest event and report
  python scripts/diagnose_enrich.py --run   # run enrichment for detected event

This script prints a short report: detected event/year, number of JSON files
containing 'resampled', a sample file path, and the first 5 resampled samples'
keys (so you can see whether X/Y are present and whether 's' exists).
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import subprocess
import sys


def detect_latest_event(repo_root: Path) -> tuple[Path, str, str]:
    lap_root = repo_root / 'data' / 'lap_jsons'
    if not lap_root.exists():
        return None, '', ''
    candidates = [p for p in lap_root.iterdir() if p.is_dir()]
    if not candidates:
        return None, '', ''
    latest = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)[0]
    name = latest.name
    # try to pull year
    year = 'unknown'
    for tok in name.split('_'):
        if tok.isdigit() and len(tok) == 4:
            year = tok
            break
    return latest, name, year


def find_resampled_files(repo_root: Path, year: str, event: str):
    base = repo_root / 'data_json_turns_summaries'
    if year and event:
        cand = base / year / event
        if cand.exists():
            search_root = cand
        else:
            search_root = base / year if (base / year).exists() else base
    else:
        search_root = base
    files = list(search_root.rglob('*.json')) if search_root.exists() else []
    resampled_files = []
    for p in files:
        try:
            txt = p.read_text(encoding='utf-8')
        except Exception:
            continue
        if '"resampled"' in txt:
            resampled_files.append(p)
    return resampled_files, search_root


def inspect_sample(p: Path):
    try:
        obj = json.loads(p.read_text(encoding='utf-8'))
    except Exception as e:
        print('Failed to load', p, 'due to', e)
        return
    # find first resampled array recursively
    def find_res(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == 'resampled' and isinstance(v, list):
                    return v
                r = find_res(v)
                if r is not None:
                    return r
        elif isinstance(node, list):
            for it in node:
                r = find_res(it)
                if r is not None:
                    return r
        return None

    res = find_res(obj)
    if res is None:
        print('No resampled array found inside', p)
        return
    print('First 5 resampled entries (showing keys present):')
    for i, s in enumerate(res[:5]):
        if not isinstance(s, dict):
            print('  sample', i, 'not dict')
            continue
        keys = list(s.keys())
        print('  sample', i, 'keys:', keys)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--run', action='store_true', help='Run enrichment for detected event')
    args = p.parse_args()
    repo_root = Path(__file__).resolve().parents[1]
    latest_dir, event_name, year = detect_latest_event(repo_root)
    print('Detected event:', event_name, 'year:', year)
    res_files, search_root = find_resampled_files(repo_root, year, event_name)
    print('Search root used:', search_root)
    print('JSON files with resampled found:', len(res_files))
    if res_files:
        sample = res_files[0]
        print('Sample file:', sample)
        inspect_sample(sample)
    else:
        print('No resampled files under', search_root)

    if args.run:
        print('Running enrichment for event:', event_name)
        cmd = [sys.executable, 'scripts/enrich_resample.py']
        # pass no args: script will auto-discover
        subprocess.run(cmd, cwd=repo_root)


if __name__ == '__main__':
    main()
