"""Enrich resampled telemetry with s-coordinate (distance along track).

This script expects a track reference JSON produced by `build_track_reference.py`.
It walks a directory of per-driver JSONs (or lap JSONs) and if a `resampled` array
is found it projects each sample's X,Y onto the centerline and adds `s` and
`lateral` values next to the sample.

Usage:
  python scripts/enrich_resample.py --track track_ref.json --input data_json_turns_full --output data_json_turns_full_enriched

The script is robust to missing X/Y columns and will skip files where projection
is not possible.
"""
from __future__ import annotations
import argparse
import math
import json
from pathlib import Path
from typing import Any
import sys

# Ensure repo root on path so 'scripts' imports work when executed from repo root
_root = Path(__file__).resolve().parents[1]
if str(_root) not in sys.path:
    sys.path.insert(0, str(_root))

from scripts.build_track_reference import load_reference, TrackReference


def enrich_file(path: Path, tr: TrackReference, outbase: Path) -> bool:
    with open(path, 'r', encoding='utf-8') as f:
        obj = json.load(f)

    # Helper: try to extract numeric X/Y from a sample dict using common key names
    def _get_xy_from_sample(samp: dict) -> tuple | None:
        candidates_x = ('X', 'x', 'GlobalX', 'global_x', 'WorldX', 'worldX', 'PosX', 'posX')
        candidates_y = ('Y', 'y', 'GlobalY', 'global_y', 'WorldY', 'worldY', 'PosY', 'posY')
        x = None
        y = None
        for kx in candidates_x:
            if kx in samp:
                x = samp.get(kx)
                break
        for ky in candidates_y:
            if ky in samp:
                y = samp.get(ky)
                break
        if x is None or y is None:
            return None
        try:
            return float(x), float(y)
        except Exception:
            return None

    # Recursively walk the object and project any 'resampled' arrays found.
    found_resampled = 0
    found_xy_samples = 0
    projected_samples = 0
    clamped_samples = 0

    def _walk_and_project(node: Any) -> None:
        nonlocal found_resampled, found_xy_samples, projected_samples, clamped_samples
        if isinstance(node, dict):
            for k, v in node.items():
                if k == 'resampled' and isinstance(v, list):
                    found_resampled += 1
                    prev_s = None
                    for samp in v:
                        if not isinstance(samp, dict):
                            continue
                        xy = _get_xy_from_sample(samp)
                        if xy is None:
                            continue
                        found_xy_samples += 1
                        try:
                            s_val, lat = tr.project(xy[0], xy[1])
                        except Exception:
                            continue

                        # Continuity clamp: if the new s is far from previous s, clamp it
                        s_window = getattr(tr, '_s_window', None)
                        clamped = False
                        final_s = s_val
                        if prev_s is not None and s_window is not None:
                            if abs(s_val - prev_s) > s_window:
                                # store raw projection for diagnostics
                                samp['_s_raw'] = s_val
                                # clamp towards the new value up to the window
                                final_s = prev_s + math.copysign(s_window, s_val - prev_s)
                                samp['_s_clamped'] = True
                                clamped = True
                                clamped_samples += 1

                        # Only write if not already present (avoid updating unchanged files)
                        if samp.get('s') != final_s or samp.get('lateral') != lat:
                            samp['s'] = final_s
                            samp['lateral'] = lat
                            projected_samples += 1
                        prev_s = final_s
                else:
                    _walk_and_project(v)
        elif isinstance(node, list):
            for it in node:
                _walk_and_project(it)

    _walk_and_project(obj)

    if projected_samples == 0:
        # nothing changed
        return False

    # write output preserving relative structure
    rel = path
    outpath = outbase / rel
    outpath.parent.mkdir(parents=True, exist_ok=True)
    with open(outpath, 'w', encoding='utf-8') as f:
        json.dump(obj, f, indent=2)
    # For diagnostics, print a brief summary for the file
    print(f'Enriched {path} : resampled arrays={found_resampled}, samples_with_xy={found_xy_samples}, projected={projected_samples}, clamped={clamped_samples}')
    return True


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--track', required=False, help='track reference JSON (optional). If omitted the script will try to auto-detect the latest track reference under data/track_reference or infer from available event folders.')
    p.add_argument('--input', required=False, help='input folder containing JSON files to enrich (optional)')
    p.add_argument('--output', required=False, help='output folder to write enriched JSONs (optional)')
    p.add_argument('--event', required=False, help='Event folder name; used to auto-discover input/output when not provided')
    p.add_argument('--year', required=False, help='Year (e.g. 2025) used to auto-discover folders when not provided')
    p.add_argument('--repo-root', required=False, help='Repository root to resolve default locations (defaults to script parent)', default=None)
    p.add_argument('--s-window', required=False, type=float, help='Maximum allowed change in s between consecutive samples; larger changes will be clamped (meters).')
    args = p.parse_args()
    # Resolve repo root
    if args.repo_root:
        repo_root = Path(args.repo_root)
    else:
        repo_root = Path(__file__).resolve().parents[1]

    # Auto-discover event/track when not provided
    event_name = args.event
    year = args.year
    track_path = Path(args.track) if args.track else None
    # 1) If no track provided, look for any track file under data/track_reference; pick most recent
    track_ref_dir = repo_root / 'data' / 'track_reference'
    if track_path is None and track_ref_dir.exists():
        candidates = sorted(track_ref_dir.glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
        if candidates:
            track_path = candidates[0]
            # infer event name from filename
            event_name = event_name or candidates[0].stem
    # 2) If still no event_name, try to detect latest event folder under data/lap_jsons
    if not event_name:
        lap_root = repo_root / 'data' / 'lap_jsons'
        if lap_root.exists():
            candidates = [p for p in lap_root.iterdir() if p.is_dir()]
            if candidates:
                latest = sorted(candidates, key=lambda p: p.stat().st_mtime, reverse=True)[0]
                event_name = latest.name
    # 3) If year not provided, try to extract from event_name
    if event_name and not year:
        import re
        m = re.search(r'20\d{2}', event_name)
        if m:
            year = m.group(0)

    # Auto-discover input folder if not provided
    if args.input:
        inp = Path(args.input)
    else:
        # Prefer data_json_turns_summaries/<year>/<event>
        base = repo_root / 'data_json_turns_summaries'
        if year and event_name:
            cand = base / year / event_name
            if cand.exists():
                inp = cand
            else:
                cand2 = base / year
                inp = cand2 if cand2.exists() else base
        elif event_name:
            # search for a folder matching event_name under data_json_turns_summaries
            if base.exists():
                matches = [p for p in base.rglob('*') if p.is_dir() and event_name in p.name]
                inp = matches[0] if matches else base
            else:
                inp = base
        else:
            inp = base

    # Auto-discover output folder if not provided
    if args.output:
        out = Path(args.output)
    else:
        enriched_base = repo_root / 'data_json_turns_summaries_enriched'
        if year and event_name:
            out = enriched_base / year / event_name
        elif event_name:
            out = enriched_base / event_name
        else:
            out = enriched_base
    if not inp.exists():
        print('Input folder not found', inp, file=sys.stderr)
        raise SystemExit(2)

    # If track_path still not found, try expected default path under data/track_reference/<event>.json
    if track_path is None:
        candidate = repo_root / 'data' / 'track_reference' / f"{event_name}.json" if event_name else None
        if candidate and candidate.exists():
            track_path = candidate
    if track_path is None or not Path(track_path).exists():
        print('Track reference not found (auto-discovery failed). Looked for:', file=sys.stderr)
        if track_ref_dir.exists():
            for p in sorted(track_ref_dir.glob('*.json')):
                print('  ' + str(p), file=sys.stderr)
        raise SystemExit(2)

    tr = load_reference(Path(track_path))
    # attach s-window to track reference for continuity clamping
    if args.s_window:
        setattr(tr, '_s_window', float(args.s_window))
    count = 0
    updated = 0
    for path in inp.rglob('*.json'):
        count += 1
        ok = enrich_file(path, tr, out)
        if ok:
            updated += 1
    print(f'Processed {count} files, updated {updated}')


if __name__ == '__main__':
    main()
