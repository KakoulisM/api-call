import json
from pathlib import Path
from statistics import median
import argparse
import numpy as np
import pandas as pd


def load(p: Path):
    with open(p, 'r', encoding='utf-8') as f:
        return json.load(f)


def save(p: Path, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=2, ensure_ascii=False)


def numeric(v):
    try:
        return float(v)
    except Exception:
        return None


def parse_session_time_to_seconds(s):
    # reused simple parser when telemetry rows give SessionTime strings
    try:
        if s is None:
            return None
        if isinstance(s, (int, float)):
            return float(s)
        if 'days' in s:
            # rely on pandas to_timedelta for robust parsing
            return pd.to_timedelta(s).total_seconds()
        return float(s)
    except Exception:
        try:
            return float(str(s))
        except Exception:
            return None


def resample_rows(rows: list[dict], rate_hz: float) -> list[dict]:
    """Resample a list of telemetry rows (dicts) to `rate_hz` and compute accel/jerk.
    Returns list of dicts with numeric `st` (seconds) and sampled numeric fields.
    """
    if not rows or rate_hz is None or rate_hz <= 0:
        return []
    # Build DataFrame
    df = pd.DataFrame(rows)
    # Ensure columns are unique to avoid pandas dropping duplicated columns during operations
    def make_unique(cols):
        seen = {}
        out = []
        for c in cols:
            if c not in seen:
                seen[c] = 0
                out.append(c)
            else:
                seen[c] += 1
                out.append(f"{c}__dup{seen[c]}")
        return out
    df.columns = make_unique(df.columns.tolist())
    # determine time column
    time_cols = [c for c in df.columns if c.lower() in ('sessiontime', 'session time', 'time', 'st')]
    if not time_cols:
        return []
    tcol = time_cols[0]
    df['st'] = df[tcol].apply(parse_session_time_to_seconds)
    df = df.dropna(subset=['st']).sort_values('st')
    if df.empty:
        return []
    df = df.set_index('st')
    # Preprocess some known boolean-like or categorical fields so they can be
    # represented numerically where sensible (Brake -> 0/1). Leave others
    # (Date, Status, Source) as non-numeric and drop from interpolation.
    if 'Brake' in df.columns:
        def _brake_to_num(v):
            try:
                if v is None:
                    return np.nan
                if isinstance(v, (int, float)):
                    return 1.0 if v else 0.0
                s = str(v).strip().lower()
                if s in ('1', 'true', 'yes'):
                    return 1.0
                if s in ('0', 'false', 'no'):
                    return 0.0
            except Exception:
                pass
            return np.nan
        df['Brake'] = df['Brake'].apply(_brake_to_num)

    # select numeric columns to interpolate — only keep columns where conversion
    # to numeric yields at least one non-NaN value (avoid columns that are
    # entirely non-numeric like Date or Source)
    candidate_cols = [c for c in df.columns if c not in (tcol,)]
    numeric_cols = []
    for c in candidate_cols:
        try:
            conv = pd.to_numeric(df[c], errors='coerce')
            if conv.notna().any():
                numeric_cols.append(c)
        except Exception:
            continue
    if not numeric_cols:
        return []
    df_num = df[numeric_cols].apply(pd.to_numeric, errors='coerce')
    tmin = float(df_num.index.min())
    tmax = float(df_num.index.max())
    dt = 1.0 / float(rate_hz)
    new_idx = np.arange(tmin, tmax + dt / 2.0, dt)
    # reindex and interpolate
    df_interp = df_num.reindex(df_num.index.union(new_idx)).interpolate(method='linear').reindex(new_idx)
    # compute acceleration and jerk on Speed if present.
    # Convert Speed from km/h -> m/s for physical accel/jerk (if Speed looks
    # like km/h). We'll produce accel/jerk in m/s^2 and m/s^3 respectively.
    if 'Speed' in df_interp.columns:
        # operate on a copy so dtype checks below stay numeric
        tmp = df_interp.copy()
        tmp['Speed_ms'] = tmp['Speed'] / 3.6
        # only compute derivatives where there are at least 2 valid Speed_ms
        # neighbors; otherwise leave as NaN/None
        valid_mask = tmp['Speed_ms'].notna()
        if valid_mask.sum() >= 2:
            tmp['accel'] = tmp['Speed_ms'].diff() / dt
            tmp['jerk'] = tmp['accel'].diff() / dt
        else:
            tmp['accel'] = np.nan
            tmp['jerk'] = np.nan
        # copy accel/jerk back to df_interp
        df_interp['accel'] = tmp['accel']
        df_interp['jerk'] = tmp['jerk']
    else:
        df_interp['accel'] = np.nan
        df_interp['jerk'] = np.nan
    # reset index into list of dicts
    df_interp = df_interp.reset_index().rename(columns={'index': 'st'})
    # keep only numeric columns (st, numeric telemetry, accel, jerk). This
    # avoids propagating non-numeric fields (Date, Source) as NaN in the
    # resampled array and keeps output compact.
    numeric_mask = df_interp.dtypes.apply(lambda dt: np.issubdtype(dt, np.number))
    df_out = df_interp.loc[:, numeric_mask.index[numeric_mask].tolist()]
    # replace NaN with None so json.dump produces null
    # Ensure column names are unique to avoid pandas warning and dropped columns
    def _make_unique(cols):
        seen = {}
        out = []
        for c in cols:
            if c not in seen:
                seen[c] = 0
                out.append(c)
            else:
                seen[c] += 1
                out.append(f"{c}__dup{seen[c]}")
        return out
    df_out.columns = _make_unique(df_out.columns.tolist())
    out = df_out.where(pd.notnull(df_out), None).to_dict(orient='records')
    return out


def summarize_phase(rows):
    # rows: list of telemetry rows ordered by time
    if not rows:
        return {'speed': None, 'brake': None, 'throttle': None, 'gear': None}
    speeds = [numeric(r.get('Speed')) for r in rows if r.get('Speed') is not None]
    brakes_raw = [r.get('Brake') for r in rows if r.get('Brake') is not None]
    brakes = []
    for b in brakes_raw:
        if isinstance(b, (int, float)):
            brakes.append(1 if b else 0)
        else:
            s = str(b).strip().lower()
            brakes.append(1 if s in ('1', 'true', 'yes') else 0)
    throttles = [numeric(r.get('Throttle')) for r in rows if r.get('Throttle') is not None]
    gears = []
    for g in [r.get('nGear') for r in rows if r.get('nGear') is not None and str(r.get('nGear')).strip()!='']:
        try:
            ig = int(float(g))
            gears.append(ig)
        except Exception:
            pass
    return {
        'speed': median([s for s in speeds if s is not None]) if speeds else None,
        'brake_fraction': (sum(brakes) / len(brakes)) if brakes else None,
        'throttle': median([t for t in throttles if t is not None]) if throttles else None,
        'gear': int(median(gears)) if gears else None,
    }


def process_driver_file(in_path: Path, out_path: Path, resample_rate: float | None = 10.0, dry_run: bool = False):
    d = load(in_path)
    # gather session-level medians from all telemetry values available per-driver
    all_speeds = []
    all_throttles = []
    all_brake_fracs = []
    all_gears = []
    per_turn_stats = {}
    for lap in d.get('laps', []):
        tel = lap.get('telemetry') or {}
        # telemetry may be a dict keyed by turn names when full-turn files are present
        if isinstance(tel, dict):
            items = list(tel.items())
        else:
            # fallback: treat as a single telemetry block
            items = [("telemetry", tel)]
        for tname, rows in items:
            if not isinstance(rows, list):
                continue
            n = len(rows)
            if n == 0:
                continue
            speeds = [numeric(r.get('Speed')) for r in rows if r.get('Speed') is not None]
            if speeds:
                all_speeds.extend([s for s in speeds if s is not None])
            throttles = [numeric(r.get('Throttle')) for r in rows if r.get('Throttle') is not None]
            if throttles:
                all_throttles.extend([t for t in throttles if t is not None])
            brakes = []
            for r in rows:
                b = r.get('Brake')
                if b is None:
                    continue
                if isinstance(b, (int, float)):
                    brakes.append(1 if b else 0)
                else:
                    s = str(b).strip().lower()
                    brakes.append(1 if s in ('1', 'true', 'yes') else 0)
            if brakes:
                all_brake_fracs.append(sum(brakes) / len(brakes))
            # collect per-turn median stats
            gears = []
            for g in [r.get('nGear') for r in rows if r.get('nGear') is not None and str(r.get('nGear')).strip()!='']:
                try:
                    ig = int(float(g))
                    gears.append(ig)
                    all_gears.append(ig)
                except Exception:
                    pass
            tmed = {}
            if speeds:
                tmed['speed'] = median([s for s in speeds if s is not None])
            if throttles:
                tmed['throttle'] = median([t for t in throttles if t is not None])
            if brakes:
                tmed['brake_fraction'] = (sum(brakes) / len(brakes))
            if gears:
                tmed['gear'] = int(median(gears))
            if tmed:
                per_turn_stats.setdefault(tname, []).append(tmed)
            for g in [r.get('nGear') for r in rows if r.get('nGear') is not None and str(r.get('nGear')).strip()!='']:
                try:
                    all_gears.append(int(float(g)))
                except Exception:
                    pass

    session_median = {
        'speed': median(all_speeds) if all_speeds else None,
        'throttle': median(all_throttles) if all_throttles else None,
        'brake_fraction': median(all_brake_fracs) if all_brake_fracs else None,
        'gear': int(median(all_gears)) if all_gears else None,
    }
    # compute per-turn median across laps
    per_turn_median = {}
    for tname, entries in per_turn_stats.items():
        vals_speed = [e['speed'] for e in entries if 'speed' in e]
        vals_th = [e['throttle'] for e in entries if 'throttle' in e]
        vals_br = [e['brake_fraction'] for e in entries if 'brake_fraction' in e]
        vals_g = [e['gear'] for e in entries if 'gear' in e]
        per_turn_median[tname] = {
            'speed': median(vals_speed) if vals_speed else session_median['speed'],
            'throttle': median(vals_th) if vals_th else session_median['throttle'],
            'brake_fraction': median(vals_br) if vals_br else session_median['brake_fraction'],
            'gear': int(median(vals_g)) if vals_g else session_median['gear'],
        }

    # process each lap: summarize phases and fill missing values from session median
    for lap in d.get('laps', []):
        tel = lap.get('telemetry') or {}
        new_tel = {}
        # handle dict or list telemetry as above
        if isinstance(tel, dict):
            items = list(tel.items())
        else:
            items = [("telemetry", tel)]
        for tname, rows in items:
            if not isinstance(rows, list):
                new_tel[tname] = rows
                continue
            n = len(rows)
            if n == 0:
                new_tel[tname] = {'entering': {}, 'middle': {}, 'exit': {}, 'raw_telemetry': []}
                continue
            e_end = max(1, int(n * 0.2))
            x_start = max(e_end, n - e_end)
            entering = rows[:e_end]
            middle = rows[e_end:x_start]
            exitp = rows[x_start:]
            ent = summarize_phase(entering)
            mid = summarize_phase(middle)
            ex = summarize_phase(exitp)
            # fill nulls from session medians
            # prefer per-turn median when available
            turn_med = per_turn_median.get(tname, session_median)
            for phase in (ent, mid, ex):
                if phase.get('speed') is None:
                    phase['speed'] = turn_med.get('speed')
                if phase.get('throttle') is None:
                    phase['throttle'] = turn_med.get('throttle')
                if phase.get('brake_fraction') is None:
                    phase['brake_fraction'] = turn_med.get('brake_fraction')
                if phase.get('gear') is None:
                    phase['gear'] = turn_med.get('gear')
            # resample and compute derived series if requested
            resampled = None
            try:
                if resample_rate and resample_rate > 0:
                    resampled = resample_rows(rows, resample_rate)
            except Exception:
                resampled = None
            new_tel[tname] = {
                'entering': ent,
                'middle': mid,
                'exit': ex,
                'raw_telemetry': rows[:5],  # keep a tiny sample for debugging
            }
            if resampled:
                new_tel[tname]['resampled'] = resampled
        # detect pit stop: look for lap.PitOutTime or large gap/zero-speed sustained
        pit = None
        # prefer explicit lap flags
        if lap.get('PitOutTime') or lap.get('PitInTime'):
            pit = {'in': lap.get('PitInTime'), 'out': lap.get('PitOutTime')}
        else:
            # scan combined telemetry for sustained low speed near lap boundaries
            combined = []
            for v in new_tel.values():
                combined.extend(v.get('raw_telemetry', []))
            # look for any interval where speed <= 5 for >= 3 samples
            pit_indices = []
            for i, r in enumerate(combined):
                s = numeric(r.get('Speed'))
                if s is not None and s <= 5:
                    pit_indices.append(i)
            if pit_indices:
                # if there are consecutive sequences, pick first seq start and end times
                # map indices to sessiontime string if present
                times = [combined[i].get('SessionTime') for i in pit_indices if combined[i].get('SessionTime')]
                if times:
                    pit = {'detected': True, 'samples': len(pit_indices), 'time_samples': times[:3]}
        # also detect from tyre compound/FreshTyre/TyreLife change compared to previous lap
        try:
            prev = None
            # find previous lap in d.laps with earlier LapNumber
            cur_num = float(lap.get('LapNumber') or 0)
            if cur_num > 1:
                for pl in d.get('laps', []):
                    if float(pl.get('LapNumber') or 0) == cur_num - 1:
                        prev = pl
                        break
            if prev:
                comp_now = (lap.get('Compound') or '').strip()
                comp_prev = (prev.get('Compound') or '').strip()
                tyre_life_now = float(lap.get('TyreLife') or 0)
                tyre_life_prev = float(prev.get('TyreLife') or 0)
                fresh_now = (lap.get('FreshTyre') or '').strip().lower() in ('true','1')
                fresh_prev = (prev.get('FreshTyre') or '').strip().lower() in ('true','1')
                # if compound changed or fresh tyre toggled or tyre life reset, mark pit
                if comp_now and comp_prev and comp_now != comp_prev:
                    pit = pit or {}
                    pit['tyre_change'] = {'from': comp_prev, 'to': comp_now}
                if fresh_now and not fresh_prev:
                    pit = pit or {}
                    pit['fresh_tyre_detected'] = True
                if tyre_life_now < tyre_life_prev:
                    pit = pit or {}
                    pit['tyre_life_reset'] = {'prev': tyre_life_prev, 'now': tyre_life_now}
        except Exception:
            pass
        lap['telemetry'] = new_tel
        if pit:
            lap['pit'] = pit
    save(out_path, d)


def main():
    src = Path('data_json_turns_full')
    out = Path('data_json_turns_summaries')
    for p in src.rglob('*.json'):
        rel = p.relative_to(src)
        process_driver_file(p, out / rel)
    print('Wrote summaries to', out)


if __name__ == '__main__':
    main()
