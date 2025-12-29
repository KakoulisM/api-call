#!/usr/bin/env python3
"""Scheduler: read triggers file (Copenhagen local times) and run pipeline when triggers occur.

Behavior:
- Reads TRIGGERS_FILE (default data/triggers_2026_copenhagen.json)
- For each event/session, if trigger time <= now (Europe/Copenhagen) and marker not present,
  invokes `python scripts/run_full_pipeline.py --mongo-uri <MONGODB_URI>` for that event.
- Writes marker `data/runs/<event>__<session>.done` after successful run to avoid duplicates.

Environment variables:
- TRIGGERS_FILE: path to triggers file (default data/triggers_2026_copenhagen.json)
- MONGODB_URI: used to pass to the runner (falls back to env in runner)
- SKIP_TESTS: set to '1' to pass --skip-tests to runner
- DRY_RUN: set to '1' to only log actions without executing runner
"""
import json
import os
import subprocess
from pathlib import Path
from datetime import datetime
import zoneinfo
import time

TRIGGERS_FILE = Path(os.environ.get('TRIGGERS_FILE', 'data/triggers_2026_copenhagen.json'))
RUNNER = Path('scripts/run_full_pipeline.py')
RUNS_DIR = Path('data') / 'runs'
RUNS_DIR.mkdir(parents=True, exist_ok=True)
TZ = zoneinfo.ZoneInfo('Europe/Copenhagen')


def load_triggers():
    if not TRIGGERS_FILE.exists():
        print('Triggers file not found:', TRIGGERS_FILE)
        return []
    return json.loads(TRIGGERS_FILE.read_text(encoding='utf-8'))


def marker_for(event_name, session_name):
    safe_evt = event_name.replace(' ', '_').replace('/', '_')
    safe_sess = session_name.replace(' ', '_').replace('/', '_')
    return RUNS_DIR / f"{safe_evt}__{safe_sess}.done"


def run_pipeline(event_name, dry_run=False, skip_tests=False):
    cmd = [str(subprocess.run.__self__ if False else 'python'), str(RUNNER), '--mongo-uri', os.environ.get('MONGODB_URI', '')]
    if skip_tests:
        cmd += ['--skip-tests']
    # ensure event selection: pass --event? current runner auto-detects latest event; we rely on that
    if dry_run:
        print('(dry-run) Would run:', ' '.join(cmd))
        return 0
    print('Running pipeline for', event_name)
    return subprocess.run(cmd).returncode


def scheduler_loop(dry_run=False, poll_interval=60):
    print('Scheduler started. Using triggers file:', TRIGGERS_FILE)
    skip_tests = os.environ.get('SKIP_TESTS', '') == '1'
    while True:
        now = datetime.now(TZ)
        triggers = load_triggers()
        for ev in triggers:
            event_name = ev.get('name')
            for s in ev.get('sessions', []):
                sess = s.get('session')
                trig_local = s.get('trigger_copenhagen')
                if not trig_local:
                    continue
                try:
                    t = datetime.fromisoformat(trig_local)
                except Exception:
                    continue
                # compare using local tz-aware datetimes
                if t <= now:
                    m = marker_for(event_name, sess)
                    if m.exists():
                        # already processed
                        continue
                    print('Trigger fired for', event_name, sess, 'at', t.isoformat())
                    rc = run_pipeline(event_name, dry_run=dry_run, skip_tests=skip_tests)
                    if rc == 0:
                        try:
                            m.write_text(datetime.now(TZ).isoformat())
                            print('Wrote marker', m)
                        except Exception as e:
                            print('Failed to write marker', e)
                    else:
                        print('Pipeline returned non-zero exit code:', rc)
        time.sleep(poll_interval)


if __name__ == '__main__':
    dry = os.environ.get('DRY_RUN', '') == '1'
    poll = int(os.environ.get('SCHEDULER_POLL', '60'))
    scheduler_loop(dry_run=dry, poll_interval=poll)
