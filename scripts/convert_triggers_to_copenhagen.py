#!/usr/bin/env python3
"""Convert triggers_2026.json trigger_utc timestamps to Europe/Copenhagen local time.

Writes data/triggers_2026_copenhagen.json with local_time and local_trigger fields.
"""
import json
from pathlib import Path
from datetime import datetime
import zoneinfo

INP = Path('data/triggers_2026.json')
OUT = Path('data/triggers_2026_copenhagen.json')

def main():
    if not INP.exists():
        print('Input not found:', INP)
        return
    data = json.loads(INP.read_text(encoding='utf-8'))
    tz = zoneinfo.ZoneInfo('Europe/Copenhagen')
    out = []
    for ev in data:
        sessions = []
        for s in ev.get('sessions', []):
            trig = s.get('trigger_utc') or s.get('utc_time')
            if not trig:
                continue
            # parse ISO
            dt = datetime.fromisoformat(trig)
            # ensure timezone aware
            if dt.tzinfo is None:
                from datetime import timezone
                dt = dt.replace(tzinfo=timezone.utc)
            local = dt.astimezone(tz)
            sessions.append({
                'session': s.get('session'),
                'trigger_utc': s.get('trigger_utc'),
                'trigger_copenhagen': local.isoformat(),
            })
        out.append({'name': ev.get('name'), 'url': ev.get('url'), 'sessions': sessions})
    OUT.write_text(json.dumps(out, indent=2))
    print('Wrote', OUT)

if __name__ == '__main__':
    main()
