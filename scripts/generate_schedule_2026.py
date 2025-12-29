#!/usr/bin/env python3
"""Generate a schedule JSON for 2026 with timezone-aware end timestamps.

This script contains a curated list of 2026 events (start/end dates and country),
maps each country to an IANA timezone where possible, and writes a JSON file
with event metadata and UTC end timestamps (end of day 23:59 local time).

Run: python scripts/generate_schedule_2026.py
"""
from datetime import datetime, time, timezone, timedelta
import json
from pathlib import Path
import zoneinfo

events = [
    {"name": "Australian Grand Prix", "start": "2026-03-06", "end": "2026-03-08", "country": "Australia", "url": "https://www.formula1.com/en/racing/2026/australia", "tz": "Australia/Sydney"},
    {"name": "Chinese Grand Prix", "start": "2026-03-13", "end": "2026-03-15", "country": "China", "url": "https://www.formula1.com/en/racing/2026/china", "tz": "Asia/Shanghai"},
    {"name": "Japanese Grand Prix", "start": "2026-03-27", "end": "2026-03-29", "country": "Japan", "url": "https://www.formula1.com/en/racing/2026/japan", "tz": "Asia/Tokyo"},
    {"name": "Bahrain Grand Prix", "start": "2026-04-10", "end": "2026-04-12", "country": "Bahrain", "url": "https://www.formula1.com/en/racing/2026/bahrain", "tz": "Asia/Bahrain"},
    {"name": "Saudi Arabian Grand Prix", "start": "2026-04-17", "end": "2026-04-19", "country": "Saudi Arabia", "url": "https://www.formula1.com/en/racing/2026/saudi-arabia", "tz": "Asia/Riyadh"},
    {"name": "Miami Grand Prix", "start": "2026-05-01", "end": "2026-05-03", "country": "USA", "url": "https://www.formula1.com/en/racing/2026/miami", "tz": "America/New_York"},
    {"name": "Canadian Grand Prix", "start": "2026-05-22", "end": "2026-05-24", "country": "Canada", "url": "https://www.formula1.com/en/racing/2026/canada", "tz": "America/Toronto"},
    {"name": "Monaco Grand Prix", "start": "2026-06-05", "end": "2026-06-07", "country": "Monaco", "url": "https://www.formula1.com/en/racing/2026/monaco", "tz": "Europe/Monaco"},
    {"name": "Barcelona-Catalunya", "start": "2026-06-12", "end": "2026-06-14", "country": "Spain", "url": "https://www.formula1.com/en/racing/2026/barcelona-catalunya", "tz": "Europe/Madrid"},
    {"name": "Austrian Grand Prix", "start": "2026-06-26", "end": "2026-06-28", "country": "Austria", "url": "https://www.formula1.com/en/racing/2026/austria", "tz": "Europe/Vienna"},
    {"name": "British Grand Prix", "start": "2026-07-03", "end": "2026-07-05", "country": "UK", "url": "https://www.formula1.com/en/racing/2026/great-britain", "tz": "Europe/London"},
    {"name": "Belgian Grand Prix", "start": "2026-07-17", "end": "2026-07-19", "country": "Belgium", "url": "https://www.formula1.com/en/racing/2026/belgium", "tz": "Europe/Brussels"},
    {"name": "Hungarian Grand Prix", "start": "2026-07-24", "end": "2026-07-26", "country": "Hungary", "url": "https://www.formula1.com/en/racing/2026/hungary", "tz": "Europe/Budapest"},
    {"name": "Dutch Grand Prix", "start": "2026-08-21", "end": "2026-08-23", "country": "Netherlands", "url": "https://www.formula1.com/en/racing/2026/netherlands", "tz": "Europe/Amsterdam"},
    {"name": "Italian Grand Prix", "start": "2026-09-04", "end": "2026-09-06", "country": "Italy", "url": "https://www.formula1.com/en/racing/2026/italy", "tz": "Europe/Rome"},
    {"name": "Spanish Grand Prix", "start": "2026-09-11", "end": "2026-09-13", "country": "Spain", "url": "https://www.formula1.com/en/racing/2026/spain", "tz": "Europe/Madrid"},
    {"name": "Azerbaijan Grand Prix", "start": "2026-09-24", "end": "2026-09-26", "country": "Azerbaijan", "url": "https://www.formula1.com/en/racing/2026/azerbaijan", "tz": "Asia/Baku"},
    {"name": "Singapore Grand Prix", "start": "2026-10-09", "end": "2026-10-11", "country": "Singapore", "url": "https://www.formula1.com/en/racing/2026/singapore", "tz": "Asia/Singapore"},
    {"name": "United States Grand Prix", "start": "2026-10-23", "end": "2026-10-25", "country": "USA", "url": "https://www.formula1.com/en/racing/2026/united-states", "tz": "America/Chicago"},
    {"name": "Mexico City Grand Prix", "start": "2026-10-30", "end": "2026-11-01", "country": "Mexico", "url": "https://www.formula1.com/en/racing/2026/mexico", "tz": "America/Mexico_City"},
    {"name": "São Paulo Grand Prix", "start": "2026-11-06", "end": "2026-11-08", "country": "Brazil", "url": "https://www.formula1.com/en/racing/2026/brazil", "tz": "America/Sao_Paulo"},
    {"name": "Las Vegas Grand Prix", "start": "2026-11-19", "end": "2026-11-21", "country": "USA", "url": "https://www.formula1.com/en/racing/2026/las-vegas", "tz": "America/Los_Angeles"},
    {"name": "Qatar Grand Prix", "start": "2026-11-27", "end": "2026-11-29", "country": "Qatar", "url": "https://www.formula1.com/en/racing/2026/qatar", "tz": "Asia/Qatar"},
    {"name": "Abu Dhabi Grand Prix", "start": "2026-12-04", "end": "2026-12-06", "country": "UAE", "url": "https://www.formula1.com/en/racing/2026/united-arab-emirates", "tz": "Asia/Dubai"},
]


def parse_date(dstr: str):
    return datetime.fromisoformat(dstr).date()


out = []
for ev in events:
    start_date = parse_date(ev['start'])
    end_date = parse_date(ev['end'])
    tzname = ev.get('tz') or 'UTC'
    try:
        tz = zoneinfo.ZoneInfo(tzname)
    except Exception:
        tz = timezone.utc
    # define local end timestamp as end_date 23:59:00 local
    local_end = datetime.combine(end_date, time(23, 59, 0))
    local_end = local_end.replace(tzinfo=tz)
    # convert to UTC
    utc_end = local_end.astimezone(timezone.utc)

    out.append({
        'name': ev['name'],
        'country': ev['country'],
        'start_date': ev['start'],
        'end_date': ev['end'],
        'end_timestamp_utc': utc_end.isoformat(),
        'url': ev.get('url'),
        'tz': tzname,
    })

dest = Path('data') / 'schedule_2026.json'
dest.parent.mkdir(parents=True, exist_ok=True)
dest.write_text(json.dumps(out, indent=2))
print('Wrote', dest)
