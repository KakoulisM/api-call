import csv
import json
import os
from pathlib import Path
from collections import defaultdict


def safe_read_json(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def read_csv_rows(path):
    with open(path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        return list(reader)


def parse_session_time_to_seconds(session_time_str):
    # Examples: '0 days 01:12:25.590000' or '0 days 00:00:00'
    try:
        if not session_time_str:
            return None
        # split off '0 days '
        if 'days' in session_time_str:
            parts = session_time_str.split('days', 1)[1].strip()
        else:
            parts = session_time_str
        # parts like '01:12:25.590000' or '00:00:00'
        time_part = parts
        h, m, s = time_part.split(':')
        seconds = int(h) * 3600 + int(m) * 60 + float(s)
        return seconds
    except Exception:
        # try to parse as float
        try:
            return float(session_time_str)
        except Exception:
            return None


def consolidate_session(session_path: Path, out_root: Path):
    # session_path is like data/<session_folder>
    session_name = session_path.name
    # attempt to infer year and event from folder name
    # folder format: YEAR_<EVENT>__Session
    # we'll look for leading 4-digit year
    parts = session_name.split('_')
    year = None
    if parts and parts[0].isdigit() and len(parts[0]) == 4:
        year = parts[0]
    else:
        # fallback to current folder name prefix
        year = 'unknown_year'

    # try to read drivers.json and session_meta
    drivers = safe_read_json(session_path / 'drivers.json') or []
    session_meta = safe_read_json(session_path / 'session_meta.json') or {}
    event = session_meta.get('eventName') or session_meta.get('EventName') or session_name

    # collect telemetry files: filenames like AAA_lap1.csv
    telemetry_dir = session_path / 'telemetry'
    # per_driver_laps will map driver_code -> list of {file, rows, lap_number}
    per_driver_laps = defaultdict(list)
    if telemetry_dir.exists():
        for p in sorted(telemetry_dir.iterdir()):
            if p.suffix.lower() != '.csv':
                continue
            name = p.stem  # e.g. ALO_lap1
            driver_code = name
            lap_number = None
            # try to parse formats like CODE_lap1 or CODE_lap_1
            if '_lap' in name:
                try:
                    driver_code, lap_part = name.split('_lap', 1)
                    # lap_part may be like '1' or '1_2' etc; keep numeric prefix
                    lap_number = ''.join(ch for ch in lap_part if ch.isdigit())
                except Exception:
                    driver_code = name
                    lap_number = None
            elif '_' in name:
                driver_code, lap = name.split('_', 1)
                # try to extract digits from lap
                lap_number = ''.join(ch for ch in lap if ch.isdigit())
            rows = read_csv_rows(p)
            per_driver_laps[driver_code].append({
                'file': p.name,
                'rows': rows,
                'lap_number': int(lap_number) if lap_number and lap_number.isdigit() else None,
            })

    # read laps.csv and results.csv to attach lap times / positions
    laps = []
    laps_csv = session_path / 'laps.csv'
    if laps_csv.exists():
        try:
            laps = read_csv_rows(laps_csv)
        except Exception:
            laps = []

    # read pitstops.csv into a lookup keyed by (Driver, LapNumber)
    pit_lookup = {}
    pit_csv = session_path / 'pitstops.csv'
    if pit_csv.exists():
        try:
            pit_rows = read_csv_rows(pit_csv)
            for pr in pit_rows:
                drv = pr.get('Driver') or pr.get('driver')
                lapn = pr.get('LapNumber') or pr.get('Lap') or pr.get('LapNum') or pr.get('lap')
                try:
                    lapn_int = int(float(lapn)) if lapn not in (None, '', 'NA') else None
                except Exception:
                    lapn_int = None
                key = (drv, lapn_int)
                pit_lookup.setdefault(key, []).append(pr)
        except Exception:
            pit_lookup = {}

    results = []
    results_csv = session_path / 'results.csv'
    if results_csv.exists():
        try:
            results = read_csv_rows(results_csv)
        except Exception:
            results = []

    # map drivers by code and by driverId (if available)
    driver_meta_by_code = {}
    for d in drivers:
        code = d.get('code') or d.get('driverCode') or d.get('DriverCode') or d.get('abbr')
        if not code:
            # try shortName or familyName
            code = (d.get('shortName') or d.get('familyName') or '').upper()
        if not code:
            continue
        driver_meta_by_code[code] = d

    # output per-driver JSONs
    for code, laps_list in per_driver_laps.items():
        driver_meta = driver_meta_by_code.get(code) or {}

        # combine all telemetry rows for this driver into a single pool
        all_telem_rows = []
        for lap_chunk in laps_list:
            all_telem_rows.extend(lap_chunk['rows'])

        # parse SessionTime for each telemetry row once
        telem_with_times = []
        for r in all_telem_rows:
            st = r.get('SessionTime') or r.get('Session time') or r.get('Session') or r.get('Time')
            st_seconds = parse_session_time_to_seconds(st)
            telem_with_times.append({'row': r, 'st': st_seconds})

        assigned = [False] * len(telem_with_times)

        # Build laps list: attach telemetry to matching lap entries using SessionTime boundaries
        driver_laps = []
        # Precompute lap boundaries for this driver
        lap_boundaries = []  # tuples (lap_record, lap_start_sec, lap_end_sec)
        for l in laps:
            if l.get('Driver') == code or l.get('driver') == code:
                lap_start = parse_session_time_to_seconds(l.get('LapStartTime') or l.get('LapStartDate') or l.get('Time'))
                s3 = parse_session_time_to_seconds(l.get('Sector3SessionTime'))
                lap_time_sec = None
                try:
                    lap_time_sec = float(str(l.get('LapTimeSec') or '').strip()) if l.get('LapTimeSec') else None
                except Exception:
                    lap_time_sec = None

                if s3 is not None:
                    lap_end = s3
                elif lap_start is not None and lap_time_sec is not None:
                    lap_end = lap_start + lap_time_sec
                else:
                    lap_end = None

                lap_boundaries.append((l, lap_start, lap_end))

            # convert laps list to mapping by lap number for easier assignment of pit info
            laps_by_number = {}
            for l in laps:
                ln = l.get('LapNumber') or l.get('lap') or l.get('Lap')
                try:
                    lnum = int(float(ln)) if ln not in (None, '', 'NA') else None
                except Exception:
                    lnum = None
                if lnum is not None and (l.get('Driver') == code or l.get('driver') == code):
                    laps_by_number[lnum] = l

        # Assign telemetry rows to laps based on SessionTime falling into [lap_start, lap_end]
        for l, lap_start, lap_end in lap_boundaries:
            matched_rows = []
            for idx, tw in enumerate(telem_with_times):
                if assigned[idx]:
                    continue
                st = tw['st']
                if st is None:
                    # skip unknown-time rows for now
                    continue
                in_range = False
                # allow small tolerance for floating rounding
                tol = 1e-3
                if lap_start is not None and lap_end is not None:
                    if (lap_start - tol) <= st <= (lap_end + tol):
                        in_range = True
                elif lap_start is not None and lap_end is None:
                    if st >= (lap_start - tol):
                        in_range = True
                elif lap_start is None and lap_end is not None:
                    if st <= (lap_end + tol):
                        in_range = True

                if in_range:
                    matched_rows.append(tw['row'])
                    assigned[idx] = True

            # split matched_rows into sectors using sector session times
            s1 = parse_session_time_to_seconds(l.get('Sector1SessionTime'))
            s2 = parse_session_time_to_seconds(l.get('Sector2SessionTime'))
            s3 = parse_session_time_to_seconds(l.get('Sector3SessionTime'))

            parsed_rows = []
            for r in matched_rows:
                st = r.get('SessionTime') or r.get('Session time') or r.get('Session') or r.get('Time')
                st_seconds = parse_session_time_to_seconds(st)
                parsed_rows.append((st_seconds, r))

            parsed_rows.sort(key=lambda x: (x[0] is None, x[0]))

            sector1 = []
            sector2 = []
            sector3 = []
            full_telem = []
            for st_seconds, r in parsed_rows:
                full_telem.append(r)
                if st_seconds is None:
                    continue
                if s1 is not None and st_seconds <= s1:
                    sector1.append(r)
                elif s2 is not None and s1 is not None and s1 < st_seconds <= s2:
                    sector2.append(r)
                else:
                    sector3.append(r)

            l = dict(l)
            l['telemetry'] = full_telem
            l['telemetry_sector1'] = sector1
            l['telemetry_sector2'] = sector2
            l['telemetry_sector3'] = sector3
            driver_laps.append(l)

        # attach pitstop info from pit_lookup into driver_laps where available
        for dl in driver_laps:
            ln = dl.get('LapNumber') or dl.get('lap') or dl.get('Lap')
            try:
                lnum = int(float(ln)) if ln not in (None, '', 'NA') else None
            except Exception:
                lnum = None
            key = (code, lnum)
            if key in pit_lookup:
                # attach the list of pit entries (usually one) as 'pitstops' for the lap
                dl['pitstops'] = pit_lookup.get(key)

        # Any telemetry rows not assigned to a lap are considered unmatched
        unmatched = []
        for idx, tw in enumerate(telem_with_times):
            if not assigned[idx]:
                unmatched.append(tw['row'])


        out_dir = out_root / year / sanitize_filename(event) / sanitize_filename(session_name)
        out_dir.mkdir(parents=True, exist_ok=True)
        out_file = out_dir / f"{code}.json"

        combined = {
            'year': year,
            'event': event,
            'session': session_name,
            'driver_code': code,
            'driver': driver_meta,
            'laps': driver_laps,
            'results': [r for r in results if r.get('Driver') == code or r.get('driver') == code],
        }
        if unmatched:
            combined['extra_telemetry'] = unmatched

        with open(out_file, 'w', encoding='utf-8') as f:
            json.dump(combined, f, indent=2, ensure_ascii=False)

        print(f"Wrote {out_file}")


def sanitize_filename(s: str) -> str:
    # replace problematic characters
    return ''.join(c if c.isalnum() or c in (' ', '-', '_') else '_' for c in s).strip().replace(' ', '_')


def main():
    root = Path(__file__).resolve().parents[1] / 'data'
    out_root = Path(__file__).resolve().parents[1] / 'data_json'
    # find session folders: immediate children that are directories and not 'runs'
    for child in sorted(root.iterdir()):
        if child.name.lower() == 'runs':
            continue
        if child.is_dir():
            print(f"Processing session folder: {child.name}")
            consolidate_session(child, out_root)


if __name__ == '__main__':
    main()
