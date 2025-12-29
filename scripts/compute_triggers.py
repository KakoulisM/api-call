#!/usr/bin/env python3
"""Compute UTC trigger timestamps for every session in 2026 events.

Reads data/event_sessions_2026.json (session times scraped) and
data/schedule_2026.json (event dates and timezones), then attempts to
assign a local datetime for each session, converts to UTC and adds a
15-minute offset for the trigger. Writes data/triggers_2026.json.
"""
import json
from pathlib import Path
from datetime import datetime, time, timedelta
import zoneinfo

EVENTS = Path('data/schedule_2026.json')
SESSIONS = Path('data/event_sessions_2026.json')
OUT = Path('data/triggers_2026.json')

DEFAULT_ORDER = ['Practice 1', 'Practice 2', 'Practice 3', 'Qualifying', 'Race', 'FP1', 'FP2', 'FP3']


def load_json(p):
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else []


def pick_time_for_session(ev, sess_name, sess_info):
    """Pick a local time (HH:MM) for a session using scraped data.

    sess_info: dict containing 'sessions' and 'iso_samples'
    """
    sessions = sess_info.get('sessions', {})
    iso_samples = sess_info.get('iso_samples', [])

    # Prefer exact session times scraped
    candidates = sessions.get(sess_name) or sessions.get(sess_name.replace('Practice', 'FP')) or []
    if candidates:
        return candidates[0]

    # fallback: if iso_samples contain a time on the event dates, pick the latest
    # iso like '2026-03-08T04:00:00'
    event_start = ev['start_date']
    event_end = ev['end_date']
    picks = [s for s in iso_samples if s.startswith(event_start) or s.startswith(event_end)]
    if picks:
        # extract HH:MM
        hhmm = picks[0].split('T')[1][:5]
        return hhmm

    return None


def assign_session_date(ev, sess_name, chosen_time):
    """Assign a date for the session based on typical ordering.

    Strategy: map Practice 1 to start_date, Practice 2 to start_date or start_date+1,
    Qualifying -> end_date-1 or end_date, Race -> end_date.
    This is heuristic; event-specific pages are preferred for accuracy.
    """
    start = datetime.fromisoformat(ev['start_date']).date()
    end = datetime.fromisoformat(ev['end_date']).date()
    if 'Race' in sess_name:
        return end
    if 'Qual' in sess_name:
        return end
    if 'Practice 3' in sess_name or 'FP3' in sess_name:
        return end
    if 'Practice 2' in sess_name or 'FP2' in sess_name:
        # map to start or start+1 depending on range
        return start if (end - start).days == 0 else start
    # default: Practice 1 -> start
    return start


def main():
    evs = {e['name']: e for e in load_json(EVENTS)}
    sess_infos = {s['name']: s for s in load_json(SESSIONS)}

    out = []
    for name, ev in evs.items():
        info = sess_infos.get(name, {})
        tzname = ev.get('tz') or 'UTC'
        try:
            tz = zoneinfo.ZoneInfo(tzname)
        except Exception:
            tz = zoneinfo.ZoneInfo('UTC')

        sessions = info.get('sessions', {})
        # gather all session keys
        keys = list(sessions.keys()) or DEFAULT_ORDER
        sess_out = []
        for k in keys:
            chosen = pick_time_for_session(ev, k, info)
            if not chosen:
                continue
            # chosen is HH:MM
            hh, mm = map(int, chosen.split(':'))
            sess_date = assign_session_date(ev, k, chosen)
            local_dt = datetime(sess_date.year, sess_date.month, sess_date.day, hh, mm, tzinfo=tz)
            utc_dt = local_dt.astimezone(zoneinfo.ZoneInfo('UTC'))
            trigger = utc_dt + timedelta(minutes=15)
            sess_out.append({
                'session': k,
                'local_time': f"{sess_date.isoformat()}T{chosen}",
                'local_tz': tzname,
                'utc_time': utc_dt.isoformat(),
                'trigger_utc': trigger.isoformat(),
            })

        out.append({'name': name, 'url': ev.get('url'), 'sessions': sess_out})

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2))
    print('Wrote', OUT)


if __name__ == '__main__':
    main()
