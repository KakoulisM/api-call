#!/usr/bin/env python3
"""Fetch session timestamps (FP1/FP2/Qualifying/Race) for each 2026 event.

This is a best-effort scraper that visits each event URL and extracts
session names and times. Output is written to `data/event_sessions_2026.json`.

Run: python scripts/fetch_event_sessions.py
"""
import requests
from bs4 import BeautifulSoup
import re
import json
from datetime import datetime
from pathlib import Path
import zoneinfo

EVENTS_FILE = Path('data/schedule_2026.json')
OUT_FILE = Path('data/event_sessions_2026.json')

def parse_event_page(url):
    try:
        r = requests.get(url, timeout=15)
        r.raise_for_status()
    except Exception as e:
        print('Failed to fetch', url, e)
        return None
    soup = BeautifulSoup(r.text, 'html.parser')

    # Look for time strings like 'Sun 15:00 Local' or 'Race: Sun 15:00' or structured data
    text = soup.get_text(separator=' ')

    # Common sessions: Practice, Qualifying, Race
    sessions = {}
    # Try to find patterns 'Practice 1 — Fri 11:30' or 'FP1 — Fri 11:30'
    pattern = re.compile(r'(FP1|Practice 1|Practice 2|FP2|Practice 3|FP3|Qualifying|Race)\s*[:\-–—]?\s*([A-Za-z]{3,9})?\s*(\d{1,2}:\d{2})')
    for m in pattern.finditer(text):
        name = m.group(1)
        time_str = m.group(3)
        sessions.setdefault(name, []).append(time_str)

    # If we found nothing, attempt to find ISO timestamps in the page
    iso_pattern = re.compile(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})')
    iso_matches = iso_pattern.findall(r.text)

    result = {
        'url': url,
        'sessions': sessions,
        'iso_samples': iso_matches[:10]
    }
    return result


def main():
    if not EVENTS_FILE.exists():
        print('events file not found:', EVENTS_FILE)
        return
    events = json.loads(EVENTS_FILE.read_text(encoding='utf-8'))
    out = []
    for ev in events:
        url = ev.get('url')
        if not url:
            continue
        print('Fetching', ev['name'], url)
        info = parse_event_page(url)
        if info is None:
            continue
        info.update({'name': ev['name'], 'start_date': ev['start_date'], 'end_date': ev['end_date'], 'tz': ev.get('tz')})
        out.append(info)

    OUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    OUT_FILE.write_text(json.dumps(out, indent=2))
    print('Wrote', OUT_FILE)


if __name__ == '__main__':
    main()
