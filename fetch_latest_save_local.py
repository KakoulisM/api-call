import fastf1
import argparse
import os
import json
import pandas as pd
import requests
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

from pathlib import Path as _Path
from datetime import datetime, timezone

# Ensure fastf1 cache directory exists before enabling cache
_cache_dir = _Path('.fastf1cache')
_cache_dir.mkdir(parents=True, exist_ok=True)
fastf1.Cache.enable_cache(str(_cache_dir))


def ensure_dir(path: Path):
    path.mkdir(parents=True, exist_ok=True)


def session_folder(event, year, session_name):
    safe_event = event.replace(' ', '_')
    folder = Path('data') / f"{year}_{safe_event}_{session_name}"
    ensure_dir(folder)
    return folder


def save_df_as_csv(df: pd.DataFrame, path: Path):
    df.to_csv(path, index=False)


def save_json(obj, path: Path):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(obj, f, default=str, indent=2)


def fetch_and_save(year: int, event: str, session_name: str, fetch_telemetry: bool = False,
                   use_openf1: bool = False, openf1_session_key: str = None, save_all: bool = True,
                   telemetry_format: str = 'csv'):
    print(f"Fetching session: {year} {event} {session_name}")
    session = None
    if not use_openf1:
        try:
            session = fastf1.get_session(year, event, session_name)
            session.load(laps=True, telemetry=False, weather=False)
            print('Loaded via FastF1')
        except Exception as e:
            print('FastF1 load failed, will try OpenF1 fallback:', e)

    folder = session_folder(event, year, session_name)

    # If using OpenF1 or FastF1 failed, attempt OpenF1 endpoints
    if session is None and (use_openf1 or openf1_session_key):
        if openf1_session_key is None:
            print('OpenF1 session key required for OpenF1 fallback but not provided')
            return False
        print('Fetching metadata via OpenF1...')
        # Fetch drivers, laps, stints via OpenF1
        base = 'https://api.openf1.org/v1'
        try:
            drivers = requests.get(f"{base}/drivers?session_key={openf1_session_key}").json()
        except Exception as e:
            print('OpenF1 drivers fetch failed:', e)
            drivers = []
        try:
            laps = requests.get(f"{base}/laps?session_key={openf1_session_key}").json()
        except Exception as e:
            print('OpenF1 laps fetch failed:', e)
            laps = []
        try:
            stints = requests.get(f"{base}/stints?session_key={openf1_session_key}").json()
        except Exception as e:
            print('OpenF1 stints fetch failed:', e)
            stints = []

        # Save OpenF1 responses
        save_json({'year': year, 'event': event, 'session': session_name, 'source': 'openf1'}, folder / 'session_meta.json')
        save_json(drivers, folder / 'drivers.json')
        # Convert laps list to DataFrame and save CSV if not empty
        if laps:
            laps_df = pd.DataFrame(laps)
            if 'lap_duration' in laps_df.columns:
                laps_df['LapTimeSec'] = laps_df['lap_duration']
            save_df_as_csv(laps_df, folder / 'laps.csv')
        else:
            save_json([], folder / 'laps.csv')
        save_json(stints, folder / 'stints.json')

        # Save OpenF1 session object (query session by session_key) and meeting
        try:
            sess_obj = requests.get(f"{base}/sessions?session_key={openf1_session_key}", timeout=10).json()
            save_json(sess_obj, folder / 'openf1_session.json')
            # try to fetch meeting by meeting_key if present
            mk = None
            if isinstance(sess_obj, list) and len(sess_obj) > 0:
                mk = sess_obj[0].get('meeting_key')
            elif isinstance(sess_obj, dict):
                mk = sess_obj.get('meeting_key')
            if mk:
                try:
                    meeting_obj = requests.get(f"{base}/meetings?meeting_key={mk}", timeout=10).json()
                    save_json(meeting_obj, folder / 'openf1_meeting.json')
                    # try resources endpoint
                    try:
                        res = requests.get(f"{base}/meetings/{mk}/resources", timeout=10)
                        if res.status_code == 200:
                            save_json(res.json(), folder / 'openf1_meeting_resources.json')
                    except Exception:
                        pass
                except Exception:
                    pass
        except Exception:
            pass

        # Optionally fetch telemetry via OpenF1 (per driver last-lap). Use parallel requests.
        if fetch_telemetry and drivers:
            tel_folder = folder / 'telemetry'
            ensure_dir(tel_folder)
            def fetch_openf1_telemetry(driver_number):
                try:
                    url = f"{base}/car_data?session_key={openf1_session_key}&driver_number={driver_number}"
                    resp = requests.get(url, timeout=10)
                    resp.raise_for_status()
                    data = resp.json()
                    if not data:
                        return None, driver_number
                    df = pd.DataFrame(data)
                    # Save full as CSV or parquet according to telemetry_format
                    fname_csv = tel_folder / f"driver_{driver_number}_car_data.csv"
                    if telemetry_format == 'parquet':
                        try:
                            df.to_parquet(tel_folder / f"driver_{driver_number}_car_data.parquet", index=False)
                        except Exception:
                            # fallback to CSV if parquet fails
                            df.to_csv(fname_csv, index=False)
                    else:
                        df.to_csv(fname_csv, index=False)
                    # Save channel/column metadata
                    try:
                        meta = { 'columns': list(df.columns), 'dtypes': {c: str(dt) for c, dt in df.dtypes.items()} }
                        save_json(meta, tel_folder / f"driver_{driver_number}_car_data_meta.json")
                    except Exception:
                        pass
                    return True, driver_number
                except Exception as e:
                    return f'error: {e}', driver_number

            with ThreadPoolExecutor(max_workers=6) as exc:
                futures = {exc.submit(fetch_openf1_telemetry, d.get('driver_number')): d for d in drivers}
                for fut in as_completed(futures):
                    res, dn = fut.result()
                    if res is True:
                        print(f'Fetched telemetry for driver {dn}')
                    else:
                        print(f'Failed telemetry for driver {dn}: {res}')

        print(f"Saved OpenF1 session data to {folder}")
        return True

    # Save event/session metadata
    meta = {
        'year': year,
        'event': event,
        'session': session_name,
        'session_start_time': str(session.date)
    }
    save_json(meta, folder / 'session_meta.json')

    # Save a fuller dump of available session attributes from FastF1
    try:
        session_full = {}
        # event info
        try:
            e = session.event
            session_full['event'] = {
                'EventName': getattr(e, 'EventName', None),
                'Location': getattr(e, 'Location', None),
                'Country': getattr(e, 'Country', None),
                'year': getattr(e, 'year', None)
            }
        except Exception:
            pass
        # results and official classification
        try:
            if hasattr(session, 'results') and session.results is not None:
                session.results.to_csv(folder / 'results.csv', index=False)
                session_full['results'] = 'results.csv'
        except Exception:
            pass
        try:
            if hasattr(session, 'official_classification') and session.official_classification is not None:
                try:
                    session.official_classification.to_csv(folder / 'official_classification.csv', index=False)
                    session_full['official_classification'] = 'official_classification.csv'
                except Exception:
                    session_full['official_classification'] = str(session.official_classification)
        except Exception:
            pass
        # timing app and race control
        try:
            if hasattr(session, 'timing_app_data') and session.timing_app_data is not None:
                save_json(session.timing_app_data, folder / 'timing_app_data.json')
                session_full['timing_app_data'] = 'timing_app_data.json'
        except Exception:
            pass
        try:
            if hasattr(session, 'timing_app') and session.timing_app is not None:
                try:
                    session.timing_app.to_csv(folder / 'timing_app.csv', index=False)
                    session_full['timing_app'] = 'timing_app.csv'
                except Exception:
                    session_full['timing_app'] = str(session.timing_app)
        except Exception:
            pass
        try:
            if hasattr(session, 'race_control_messages') and session.race_control_messages is not None:
                save_json(session.race_control_messages, folder / 'race_control.json')
                session_full['race_control_messages'] = 'race_control.json'
        except Exception:
            pass

        # pitstops
        try:
            ps = None
            if hasattr(session, 'pitstops') and session.pitstops is not None:
                ps = session.pitstops
            elif hasattr(session, 'pit_stops') and session.pit_stops is not None:
                ps = session.pit_stops
            if ps is not None:
                try:
                    ps.to_csv(folder / 'pitstops.csv', index=False)
                    session_full['pitstops'] = 'pitstops.csv'
                except Exception:
                    session_full['pitstops'] = str(ps)
        except Exception:
            pass

        # track / flags / status
        try:
            session_full['track'] = getattr(session, 'track', None)
            session_full['track_length'] = getattr(session, 'track_length', None)
        except Exception:
            pass
        try:
            if hasattr(session, 'track_status') and session.track_status is not None:
                save_json(session.track_status, folder / 'track_status.json')
                session_full['track_status'] = 'track_status.json'
        except Exception:
            pass
        try:
            if hasattr(session, 'flag_history') and session.flag_history is not None:
                try:
                    session.flag_history.to_csv(folder / 'flag_history.csv', index=False)
                    session_full['flag_history'] = 'flag_history.csv'
                except Exception:
                    session_full['flag_history'] = str(session.flag_history)
        except Exception:
            pass

        save_json(session_full, folder / 'session_full.json')
    except Exception:
        pass

    # Save drivers list: prefer building from laps (more consistent)
    drivers = []
    if session is not None and session.laps is not None and not session.laps.empty:
        laps_df = session.laps
        # possible column names for number/team
        def pick_first(row, cols):
            for c in cols:
                if c in row and pd.notna(row[c]):
                    return row[c]
            return None

        num_cols = ['Number', 'DriverNumber', 'driver_number', 'CarNumber']
        team_cols = ['Team', 'team']

        for d in laps_df['Driver'].unique():
            dl = laps_df[laps_df['Driver'] == d]
            sample = dl.iloc[0]
            number = pick_first(sample, num_cols)
            team = pick_first(sample, team_cols)
            try:
                number = int(number) if pd.notna(number) else None
            except Exception:
                number = None
            drivers.append({'Driver': d, 'Team': team, 'Number': number})
    else:
        # Fallback to session.results if laps not present
        if hasattr(session, 'results') and session.results is not None:
            for _, r in session.results.iterrows():
                drivers.append({
                    'Driver': r.get('Driver'),
                    'Team': r.get('Team'),
                    'Number': int(r.get('Number')) if pd.notna(r.get('Number')) else None
                })

    save_json(drivers, folder / 'drivers.json')

    # Save laps
    laps = session.laps.copy()
    # Convert Timedelta to seconds for LapTime
    if 'LapTime' in laps.columns:
        laps['LapTimeSec'] = laps['LapTime'].dt.total_seconds()
    laps_csv_path = folder / 'laps.csv'
    save_df_as_csv(laps, laps_csv_path)

    # Save stints if available (FastF1 may not have explicit stints; infer from tyre compound changes)
    stints = []
    if 'Compound' in laps.columns:
        for driver in laps['Driver'].unique():
            dlaps = laps[laps['Driver'] == driver].sort_values('LapNumber')
            if dlaps.empty:
                continue
            current_comp = None
            stint_start = None
            for _, row in dlaps.iterrows():
                comp = row.get('Compound')
                if comp != current_comp:
                    if stint_start is not None:
                        stints.append({'Driver': driver, 'Compound': current_comp, 'LapStart': stint_start, 'LapEnd': prev_lap})
                    current_comp = comp
                    stint_start = int(row['LapNumber'])
                prev_lap = int(row['LapNumber'])
            # finalize
            if stint_start is not None:
                stints.append({'Driver': driver, 'Compound': current_comp, 'LapStart': stint_start, 'LapEnd': prev_lap})
    save_json(stints, folder / 'stints.json')

    # Save pitstops derived from laps if not present
    try:
        if not (folder / 'pitstops.csv').exists():
            # derive simple pitstop list from LapIn/LapOut or PitInTime/PitOutTime in laps
            if 'PitInTime' in laps.columns or 'PitOutTime' in laps.columns:
                pit_rows = []
                for _, r in laps.iterrows():
                    if pd.notna(r.get('PitInTime')) or pd.notna(r.get('PitOutTime')):
                        pit_rows.append(r.to_dict())
                if pit_rows:
                    pd.DataFrame(pit_rows).to_csv(folder / 'pitstops.csv', index=False)
    except Exception:
        pass

    # Optionally fetch telemetry per driver (use threads for parallelism).
    # If save_all is True, fetch all laps telemetry for every driver; else default to last lap when fetch_telemetry requested.
    if fetch_telemetry or save_all:
        tel_folder = folder / 'telemetry'
        ensure_dir(tel_folder)

        # Ensure session telemetry data is loaded for FastF1 before fetching per-driver telemetry
        if session is not None:
            try:
                print('Loading telemetry and weather data in session (this may take time)...')
                # load telemetry and weather to collect as much as possible
                session.load(telemetry=True, laps=False, weather=True)
            except Exception as e:
                print('Warning: failed to load full telemetry via FastF1:', e)

        def fetch_and_save_fastf1_tel(driver):
            try:
                # pick_drivers expects a list-like; wrap single driver to preserve behavior
                dlaps = session.laps.pick_drivers([driver])
                if dlaps.empty:
                    return f'no laps for {driver}'
                # If save_all: iterate all laps for driver, else only last lap
                saved_count = 0
                for _, lap in dlaps.iterrows():
                    lp = session.laps.loc[lap.name]
                    # per-lap telemetry
                    try:
                        tel = lp.get_telemetry().reset_index()
                    except Exception:
                        tel = None
                    # if session-level telemetry available, save that too (once)
                    try:
                        if 'session_level_saved' not in locals() or not locals().get('session_level_saved'):
                            sess_tel = None
                            if hasattr(session, 'telemetry') and session.telemetry is not None:
                                sess_tel = session.telemetry
                            else:
                                try:
                                    sess_tel = session.get_session_telemetry()
                                except Exception:
                                    sess_tel = None
                            if sess_tel is not None:
                                try:
                                    # save sample of session-level telemetry channels metadata
                                    sample = sess_tel.head(1) if hasattr(sess_tel, 'head') else None
                                    if sample is not None:
                                        meta = { 'columns': list(sess_tel.columns), 'dtypes': {c: str(dt) for c, dt in sess_tel.dtypes.items()} }
                                        save_json(meta, folder / 'telemetry_channels.json')
                                except Exception:
                                    pass
                            # mark saved in the folder by writing a small file
                            (folder / '.session_telemetry_saved').write_text('1')
                            locals()['session_level_saved'] = True
                    except Exception:
                        pass
                    safe_driver = str(driver).replace(' ', '_')
                    lapnum = int(lp['LapNumber']) if 'LapNumber' in lp else int(lp['lap_number']) if 'lap_number' in lp else 'NA'
                    fname = tel_folder / f"{safe_driver}_lap{lapnum}.{ 'parquet' if telemetry_format=='parquet' else 'csv' }"
                    try:
                        if tel is not None:
                            if telemetry_format == 'parquet':
                                tel.to_parquet(fname, index=False)
                            else:
                                tel.to_csv(fname, index=False)
                            # (previously saved a JSON version here; removed to restore original behavior)
                        saved_count += 1
                    except Exception:
                        # fallback to CSV if parquet not supported
                        if tel is not None:
                            tel.to_csv(str(fname).replace('.parquet', '.csv'), index=False)
                            # (removed JSON fallback write)
                        saved_count += 1
                return saved_count
            except Exception as e:
                return f'error: {e}'

        drivers_list = [d.get('Driver') if isinstance(d, dict) else d for d in drivers]
        with ThreadPoolExecutor(max_workers=6) as exc:
            futures = {exc.submit(fetch_and_save_fastf1_tel, d): d for d in drivers_list}
            for fut in as_completed(futures):
                res = fut.result()
                d = futures[fut]
                if isinstance(res, int) and res >= 0:
                    print(f'Fetched and saved {res} telemetry files for {d}')
                else:
                    print(f'Failed telemetry for {d}: {res}')

    # Save additional session resources when save_all is requested
    report = {'saved_files': []}
    try:
        # Save session results if present
        if hasattr(session, 'results') and session.results is not None:
            try:
                session.results.to_csv(folder / 'results.csv', index=False)
                report['saved_files'].append(str(folder / 'results.csv'))
            except Exception:
                pass
        # Save event metadata
        try:
            event_meta = {
                'EventName': session.event.EventName,
                'Location': session.event.Location,
                'Country': session.event.Country,
                'Year': session.event.year
            }
            save_json(event_meta, folder / 'event.json')
            report['saved_files'].append(str(folder / 'event.json'))
        except Exception:
            pass
        # Save weather if available
        try:
            if hasattr(session, 'weather') and session.weather is not None:
                save_json(session.weather, folder / 'weather.json')
                report['saved_files'].append(str(folder / 'weather.json'))
        except Exception:
            pass
        # Attempt to save timing_app_data and race control if available in cache attributes
        try:
            if hasattr(session, 'timing_app_data') and session.timing_app_data is not None:
                save_json(session.timing_app_data, folder / 'timing_app_data.json')
                report['saved_files'].append(str(folder / 'timing_app_data.json'))
        except Exception:
            pass
        try:
            if hasattr(session, 'race_control_messages') and session.race_control_messages is not None:
                save_json(session.race_control_messages, folder / 'race_control.json')
                report['saved_files'].append(str(folder / 'race_control.json'))
        except Exception:
            pass
    except Exception:
        pass

    # Save a small report
    save_json(report, folder / 'save_report.json')

    print(f"Saved session data to {folder}")
    return True


def scan_sessions(year: int, event: str):
    # FastF1 doesn't provide a 'list sessions' API directly; we attempt common session names
    candidates = ['FP1', 'FP2', 'FP3', 'Qualifying', 'Race']
    available = []
    for s in candidates:
        try:
            sess = fastf1.get_session(year, event, s)
            available.append(s)
        except Exception:
            continue
    return available


def list_fastf1_schedule(year: int):
    try:
        schedule = fastf1.get_event_schedule(year)
        # schedule is a DataFrame-like list with events and sessions
        events = schedule[['EventName', 'Location']].drop_duplicates()
        return schedule
    except Exception as e:
        print('FastF1 schedule fetch failed:', e)
        return None


def list_openf1_meetings(year: int):
    base = 'https://api.openf1.org/v1'
    try:
        resp = requests.get(f"{base}/meetings?year={year}", timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        print('OpenF1 meetings fetch failed:', e)
        return []


def list_openf1_sessions_for_meeting(meeting_key: int):
    base = 'https://api.openf1.org/v1'
    try:
        resp = requests.get(f"{base}/sessions?meeting_key={meeting_key}", timeout=10)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        print('OpenF1 sessions fetch failed:', e)
        return []


def rebuild_drivers_from_laps(folder: Path):
    laps_csv = folder / 'laps.csv'
    if not laps_csv.exists():
        print('No laps.csv found in', folder)
        return False
    try:
        df = pd.read_csv(laps_csv)
    except Exception as e:
        print('Failed to read laps.csv:', e)
        return False
    drivers = []
    if 'Driver' in df.columns:
        for d in df['Driver'].unique():
            dl = df[df['Driver'] == d]
            sample = dl.iloc[0]
            number = sample.get('Number') if 'Number' in df.columns else None
            team = sample.get('Team') if 'Team' in df.columns else None
            try:
                number = int(number) if pd.notna(number) else None
            except Exception:
                number = None
            drivers.append({'Driver': d, 'Team': team, 'Number': number})
    save_json(drivers, folder / 'drivers.json')
    print('Rebuilt drivers.json in', folder)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--year', type=int, default=2025)
    parser.add_argument('--event', type=str, default='Australian Grand Prix')
    parser.add_argument('--fetch-telemetry', action='store_true')
    parser.add_argument('--use-openf1', action='store_true')
    parser.add_argument('--openf1-session-key', type=str, default=None)
    parser.add_argument('--rebuild-drivers', action='store_true', help='Rebuild drivers.json from existing laps.csv in data folder')
    parser.add_argument('--list-sessions', action='store_true', help='List available sessions for the event/year')
    parser.add_argument('--session', type=str, default=None, help='Session name to fetch (e.g., FP1, FP2, Qualifying)')
    parser.add_argument('--meeting-key', type=int, default=None, help='OpenF1 meeting_key to scope session listing')
    parser.add_argument('--no-save-all', action='store_true', help='Disable saving all session resources (opposite of save-all)')
    parser.add_argument('--telemetry-format', type=str, choices=['parquet', 'csv'], default='csv', help='Format for saving telemetry files')
    parser.add_argument('--latest', action='store_true', help='Auto-discover the latest meeting/session and fetch it')
    parser.add_argument('--force', action='store_true', help='Force fetch even if run marker exists')
    args = parser.parse_args()

    available = scan_sessions(args.year, args.event)
    print('Available sessions:', available)
    # Handle --latest: discover latest meeting and session
    if args.latest:
        # Try OpenF1 first to find latest meeting by date_start and prefer Race/Qualifying sessions
        try:
            meetings = list_openf1_meetings(args.year)
            if meetings:
                def _parse_dt(dt):
                    if not dt:
                        return datetime.min.replace(tzinfo=timezone.utc)
                    try:
                        # ensure ISO parsing handles Z
                        if dt.endswith('Z'):
                            dt = dt.replace('Z', '+00:00')
                        return datetime.fromisoformat(dt)
                    except Exception:
                        return datetime.min.replace(tzinfo=timezone.utc)

                # sort meetings by start date descending
                meetings_sorted = sorted(meetings, key=lambda m: _parse_dt(m.get('date_start')), reverse=True)
                m = meetings_sorted[0]
                meeting_name = m.get('meeting_official_name') or m.get('meeting_name') or m.get('meeting_official_name')
                print('Discovered latest meeting (OpenF1):', meeting_name)
                # list sessions for meeting
                sessions = list_openf1_sessions_for_meeting(m.get('meeting_key'))
                # prefer Race -> Qualifying -> FP3 -> FP2 -> FP1 -> Practice
                pref = ['race', 'qualifying', 'fp3', 'fp2', 'fp1', 'practice 3', 'practice 2', 'practice 1']
                sel = None
                for p in pref:
                    for s in sessions:
                        name = (s.get('session_name') or '') or (s.get('session_type') or '')
                        if name and p in name.lower():
                            sel = s.get('session_name') or s.get('session_type')
                            break
                    if sel:
                        break
                # fallback: pick the session with the latest date_start
                if sel is None and sessions:
                    sessions_sorted = sorted(sessions, key=lambda s: _parse_dt(s.get('date_start')), reverse=True)
                    sel = sessions_sorted[0].get('session_name') or sessions_sorted[0].get('session_type')
                # Override args
                args.event = meeting_name
                args.session = sel
                print(f"Auto-selected session: {args.event} - {args.session}")
        except Exception:
            # Fallback to FastF1 schedule
            print('OpenF1 latest lookup failed; falling back to FastF1 schedule')
            sched = list_fastf1_schedule(args.year)
            if sched is not None and not sched.empty:
                # take the last event
                last = sched.iloc[-1]
                args.event = last['EventName']
                # pick the last session name available for that event
                ev_sessions = sched[sched['EventName'] == args.event]
                if not ev_sessions.empty:
                    args.session = ev_sessions.iloc[-1]['SessionName']
                print(f"Auto-selected via FastF1: {args.event} - {args.session}")
    # If user requested a listing, show more detailed info
    if args.list_sessions:
        print('\nFastF1 quick-available sessions:', available)
        print('\nAttempting FastF1 full schedule...')
        sched = list_fastf1_schedule(args.year)
        if sched is not None:
            print(sched.head(50))
        print('\nOpenF1 meetings (fallback):')
        meetings = list_openf1_meetings(args.year)
        for m in meetings:
            print(f"meeting_key={m.get('meeting_key')}, meeting_name={m.get('meeting_name')}, date_start={m.get('date_start')}")
        if args.meeting_key:
            sessions = list_openf1_sessions_for_meeting(args.meeting_key)
            print('\nSessions for meeting_key', args.meeting_key)
            for s in sessions:
                print(s)
        return

    # Choose target session: explicit user selection wins
    target = args.session if args.session else None
    if target is None:
        # Assume it's Friday: prefer FP1 then FP2
        for pref in ['FP1', 'FP2', 'FP3']:
            if pref in available:
                target = pref
                break
    if target is None:
        print('No free practice sessions found. Available:', available)
        return

    folder = session_folder(args.event, args.year, target)

    # Idempotency: check fetch marker (separate from processed marker)
    runs_dir = Path('data') / 'runs'
    ensure_dir(runs_dir)
    # derive a fetch-specific marker name so it doesn't prevent full pipeline processing
    run_marker_name = f"fetched_{args.year}_{args.event.replace(' ', '_')}_{target}.done"
    run_marker = runs_dir / run_marker_name
    if args.rebuild_drivers:
        # Attempt to rebuild drivers.json from existing laps.csv
        if rebuild_drivers_from_laps(folder):
            return

    if run_marker.exists() and not args.force:
        print(f"Fetch marker {run_marker} exists — skipping fetch. Use --force to override.")
        return

    ok = fetch_and_save(args.year, args.event, target, fetch_telemetry=args.fetch_telemetry,
                   use_openf1=args.use_openf1, openf1_session_key=args.openf1_session_key,
                   save_all=(not args.no_save_all), telemetry_format=args.telemetry_format)

    if ok:
        # create fetch-specific run marker (do not conflate with pipeline processed markers)
        run_marker.write_text('done')
        print(f'Created fetch marker {run_marker}')


if __name__ == '__main__':
    main()
