"""Workspace cleanup utility.

Features:
- Report sizes of top-level data folders
- Archive (zip) old event folders under `data/` to `runs/archives/`
- Prune large telemetry directories (e.g., data/track_reference, data/telemetry) older than N days
- Dry-run support to preview actions

Usage:
  python scripts/cleanup_workspace.py --report
  python scripts/cleanup_workspace.py --archive-older-than 30 --dry-run
"""
import argparse
from pathlib import Path
import shutil
import os
import time
from datetime import datetime, timedelta


def human(n):
    # human-readable bytes
    for unit in ['B','KB','MB','GB','TB']:
        if n < 1024.0:
            return f"{n:3.1f}{unit}"
        n /= 1024.0
    return f"{n:.1f}PB"


def dir_size(path: Path):
    total = 0
    for p in path.rglob('*'):
        try:
            if p.is_file():
                total += p.stat().st_size
        except Exception:
            pass
    return total


def archive_folder(src: Path, dest_dir: Path, dry_run: bool):
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')
    archive_name = dest_dir / f"{src.name}_{stamp}.zip"
    if dry_run:
        print(f"(dry-run) Would archive {src} -> {archive_name}")
        return
    print(f"Archiving {src} -> {archive_name}")
    shutil.make_archive(str(archive_name.with_suffix('')), 'zip', root_dir=str(src))


def remove_folder(src: Path, dry_run: bool):
    if dry_run:
        print(f"(dry-run) Would remove {src}")
        return
    print(f"Removing {src}")
    shutil.rmtree(src)


def main():
    p = argparse.ArgumentParser(description='Cleanup workspace data folders')
    p.add_argument('--report', action='store_true')
    p.add_argument('--archive-older-than', type=int, default=None, help='Archive event folders older than N days')
    p.add_argument('--prune-telemetry-older-than', type=int, default=None, help='Remove telemetry subfolders older than N days (e.g., telemetry raw dumps)')
    p.add_argument('--prune-folders', type=str, default=None, help='Comma-separated list of repo-relative folders to prune (archive or delete)')
    p.add_argument('--presets', type=str, default=None, help='Comma-separated presets to run: fastf1cache, prune_data_except_whitelist, zip_event_telemetry')
    p.add_argument('--event', type=str, default=None, help='Event folder name (used with presets to target specific event telemetry)')
    p.add_argument('--zip-then-delete', action='store_true', help='When pruning a folder, zip it to runs/archives/<event>/ and then delete the original')
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--max-size-gb', type=float, default=None, help='If provided, prune until workspace size is below this (GB)')
    args = p.parse_args()

    repo = Path(__file__).resolve().parents[1]
    data = repo / 'data'
    runs = repo / 'runs'

    # Define whitelist for data/ when running prune_data_except_whitelist preset
    data_whitelist = { 'schedule_2026.json', 'triggers_2026_copenhagen.json', 'triggers_2026.json' }

    if args.report:
        print('Workspace size report:')
        entries = []
        for child in repo.iterdir():
            try:
                if child.is_dir():
                    size = dir_size(child)
                    entries.append((child, size))
            except Exception:
                continue
        entries = sorted(entries, key=lambda e: e[1], reverse=True)
        for pth, sz in entries:
            print(f"{pth}: {human(sz)}")
        return

    # Archive old event folders
    if args.archive_older_than is not None:
        cutoff = datetime.utcnow() - timedelta(days=args.archive_older_than)
        for ev in sorted((data).iterdir() if data.exists() else []):
            if not ev.is_dir():
                continue
            mtime = datetime.utcfromtimestamp(ev.stat().st_mtime)
            if mtime < cutoff:
                archive_folder(ev, runs / 'archives', args.dry_run)

    # Explicit folder pruning (user-specified list)
    if args.prune_folders:
        parts = [p.strip() for p in args.prune_folders.split(',') if p.strip()]
        for rel in parts:
            target = (repo / rel).resolve()
            if not target.exists():
                print('Path not found, skipping:', target)
                continue
            if args.zip_then_delete:
                # create per-event archives folder
                evname = target.name
                archive_folder(target, runs / 'archives' / evname, args.dry_run)
                if not args.dry_run:
                    remove_folder(target, False)
            else:
                # delete directly
                if args.dry_run:
                    print(f"(dry-run) Would remove {target}")
                else:
                    if target.is_dir():
                        shutil.rmtree(target)
                    else:
                        target.unlink()


    # Prune telemetry subfolders (e.g., telemetry dumps under event folder)
    if args.prune_telemetry_older_than is not None:
        cutoff = datetime.utcnow() - timedelta(days=args.prune_telemetry_older_than)
        for ev in sorted((data).iterdir() if data.exists() else []):
            telemetry_dir = ev / 'telemetry'
            if telemetry_dir.exists():
                for f in telemetry_dir.iterdir():
                    try:
                        mtime = datetime.utcfromtimestamp(f.stat().st_mtime)
                        if mtime < cutoff:
                            # remove files older than cutoff
                            if f.is_dir():
                                remove_folder(f, args.dry_run)
                            else:
                                if args.dry_run:
                                    print(f"(dry-run) Would remove file {f}")
                                else:
                                    print(f"Removing file {f}")
                                    f.unlink()
                    except Exception:
                        continue

    # Optional size-based pruning (simple greedy: remove largest archives until under limit)
    if args.max_size_gb is not None:
        target = args.max_size_gb * 1024**3
        total = dir_size(repo)
        print('Current workspace size:', human(total), 'target:', human(target))
        if total <= target:
            print('No pruning required')
            return
        # Candidate folders to remove: runs/archives, data/telemetry subfolders
        candidates = []
        if runs.exists():
            for f in runs.iterdir():
                try:
                    if f.is_dir():
                        candidates.append((f, dir_size(f)))
                except Exception:
                    continue
        # sort by size desc
        candidates.sort(key=lambda x: x[1], reverse=True)
        for f, sz in candidates:
            if total <= target:
                break
            if args.dry_run:
                print(f"(dry-run) Would remove {f} ({human(sz)})")
            else:
                print(f"Removing {f} ({human(sz)})")
                shutil.rmtree(f)
            total -= sz

    # Preset actions (higher-level convenience operations)
    if args.presets:
        presets = [p.strip() for p in args.presets.split(',') if p.strip()]
        for preset in presets:
            if preset == 'fastf1cache':
                target = repo / '.fastf1cache'
                if target.exists():
                    if args.zip_then_delete:
                        archive_folder(target, runs / 'archives' / '.fastf1cache', args.dry_run)
                        if not args.dry_run:
                            remove_folder(target, False)
                    else:
                        remove_folder(target, args.dry_run)
                else:
                    print('No .fastf1cache folder found; skipping')

            elif preset == 'prune_data_except_whitelist':
                if not data.exists():
                    print('No data/ folder present; skipping')
                    continue
                for child in sorted(data.iterdir()):
                    name = child.name
                    # keep whitelist entries (files) and skip directories named in whitelist
                    if name in data_whitelist:
                        print(f'Skipping whitelisted file {child}')
                        continue
                    # Also skip files that match whitelist by filename
                    if child.is_file() and child.name in data_whitelist:
                        print(f'Skipping whitelisted file {child}')
                        continue
                    # Otherwise prune
                    if args.zip_then_delete:
                        archive_folder(child, runs / 'archives' / name, args.dry_run)
                        if not args.dry_run:
                            remove_folder(child, False)
                    else:
                        remove_folder(child, args.dry_run)

            elif preset == 'zip_event_telemetry':
                if not args.event:
                    print('zip_event_telemetry preset requires --event <event_name>; skipping')
                    continue
                ev = data / args.event
                telemetry = ev / 'telemetry'
                if not telemetry.exists():
                    print(f'No telemetry folder for event {args.event}; skipping')
                    continue
                # Zip entire telemetry folder into runs/archives/<event>/telemetry_<stamp>.zip
                if args.zip_then_delete or True:
                    archive_folder(telemetry, runs / 'archives' / args.event, args.dry_run)
                    if not args.dry_run:
                        remove_folder(telemetry, False)
                else:
                    archive_folder(telemetry, runs / 'archives' / args.event, args.dry_run)

            else:
                print('Unknown preset:', preset)


if __name__ == '__main__':
    main()
