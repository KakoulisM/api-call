#!/usr/bin/env python3
"""Compute lap summaries from lap_jsons, laps.csv and telemetry CSVs.

Writes JSONL and Parquet outputs with a canonical `lap_summary` per lap.

Usage:
    python scripts/compute_lap_summaries.py --data-root data --lap-jsons-root data/lap_jsons --event <event_name> --out-dir data_json/<year>/<event> [--single VER:9]
"""
from __future__ import annotations

import argparse
import json
import os
import glob
from pathlib import Path
from datetime import datetime, timezone
from json import JSONDecodeError
try:
    import jsonschema
    from jsonschema import Draft7Validator
    JSONSCHEMA_AVAILABLE = True
except Exception:
    JSONSCHEMA_AVAILABLE = False
import pandas as pd


def load_laps_df(event_dir: Path, laps_filename: str = "laps.csv") -> pd.DataFrame:
    laps_csv = event_dir / laps_filename
    if not laps_csv.exists():
        raise FileNotFoundError(f"laps.csv not found at {laps_csv}")
    df = pd.read_csv(laps_csv)
    # Ensure numeric lap time seconds
    if "LapTimeSec" in df.columns:
        df["LapTimeSec"] = pd.to_numeric(df["LapTimeSec"], errors="coerce")
    return df


def find_lap_jsons(lap_jsons_root: Path, event: str) -> list[Path]:
    base = lap_jsons_root / event
    if not base.exists():
        raise FileNotFoundError(f"lap_jsons directory not found: {base}")
    return sorted(base.rglob("*.json"))


def read_json(p: Path) -> dict:
    with p.open("r", encoding="utf-8") as f:
        return json.load(f)


def read_telemetry_csv(event_dir: Path, driver_code: str, lap_number: int, telemetry_dir_name: str = "telemetry") -> pd.DataFrame | None:
    # Telemetry files live under event_dir/<telemetry_dir_name> and are named DRIVER_lap{n}.csv
    telemetry_dir = event_dir / telemetry_dir_name
    if not telemetry_dir.exists():
        return None
    pattern = f"{driver_code}_lap{lap_number}.csv"
    candidates = list(telemetry_dir.glob(pattern))
    if not candidates:
        # Accept other naming conventions
        candidates = list(telemetry_dir.glob(f"{driver_code}_lap*.csv"))
        candidates = [p for p in candidates if f"lap{lap_number}" in p.name]
    if not candidates:
        return None
    try:
        return pd.read_csv(candidates[0])
    except Exception:
        return None


def compute_from_lap_json(j: dict, telemetry_df: pd.DataFrame | None) -> dict:
    lap = j.get("lap", {})
    driver = j.get("driver_code") or lap.get("Driver")
    lap_number = int(j.get("lap_number") or lap.get("LapNumber") or 0)

    lapTimeSec = None
    try:
        lapTimeSec = float(lap.get("LapTimeSec"))
    except Exception:
        lapTimeSec = None

    # sector times
    sectorTimes = []
    for s in ("Sector1Time", "Sector2Time", "Sector3Time"):
        v = lap.get(s)
        if v and isinstance(v, str) and "days" in v:
            # convert '0 days 00:00:38.123000' to seconds
            try:
                td = pd.to_timedelta(v)
                sectorTimes.append(td.total_seconds())
            except Exception:
                sectorTimes.append(None)
        else:
            sectorTimes.append(None)

    # telemetry aggregates. Prefer resampled block inside lap JSON when telemetry_df is None
    maxSpeed = None
    avgSpeed = None
    pctThrottle = None
    pctBrake = None
    maxRPM = None
    # prefer resampled telemetry inside j if telemetry_df is None
    if (telemetry_df is None or telemetry_df.empty) and isinstance(j.get('telemetry'), dict):
        # find a resampled block if present
        for v in j.get('telemetry', {}).values():
            if isinstance(v, dict) and 'resampled' in v and isinstance(v['resampled'], list) and v['resampled']:
                try:
                    telemetry_df = pd.DataFrame(v['resampled'])
                except Exception:
                    telemetry_df = None
                break
    if telemetry_df is not None and not telemetry_df.empty:
        if "Speed" in telemetry_df.columns:
            maxSpeed = float(pd.to_numeric(telemetry_df["Speed"], errors="coerce").max())
            avgSpeed = float(pd.to_numeric(telemetry_df["Speed"], errors="coerce").mean())
        if "Throttle" in telemetry_df.columns:
            th = pd.to_numeric(telemetry_df["Throttle"], errors="coerce").fillna(0)
            pctThrottle = float((th > 0).mean())
        if "Brake" in telemetry_df.columns:
            br = telemetry_df["Brake"]
            # Brake is often boolean stored as True/False or strings
            br_bool = br.apply(lambda x: str(x).lower() in ("true", "1", "t", "yes") )
            pctBrake = float(br_bool.mean())
        if "RPM" in telemetry_df.columns:
            maxRPM = float(pd.to_numeric(telemetry_df["RPM"], errors="coerce").max())

    # per-turn aggregates from lap JSON as fallback
    turn_speeds = []
    telemetry_obj = j.get("telemetry", {})
    for turn, val in (telemetry_obj or {}).items():
        if isinstance(val, dict):
            for k in ("entering", "middle", "exit"):
                entry = val.get(k)
                if entry and isinstance(entry, dict) and entry.get("speed") is not None:
                    turn_speeds.append(float(entry.get("speed")))
    if maxSpeed is None and turn_speeds:
        maxSpeed = max(turn_speeds)
    if avgSpeed is None and turn_speeds:
        avgSpeed = sum(turn_speeds) / len(turn_speeds)

    missingTelemetry = False
    # define missing as no telemetry_df and no turn speed aggregates
    if (telemetry_df is None or telemetry_df.empty) and not turn_speeds:
        missingTelemetry = True

    summary = {
        "season": j.get("year"),
        "event": j.get("event"),
        "session": j.get("session"),
        "driverId": driver,
        "lapNumber": lap_number,
        "stint": lap.get("Stint"),
        "lapTimeSec": lapTimeSec,
        "sectorTimes": sectorTimes,
        "isValid": lap.get("IsAccurate") in (True, "True", "true") and lap.get("Deleted") not in (True, "True", "true"),
        "missingTelemetry": missingTelemetry,
        "compound": lap.get("Compound"),
        "tyreLife": lap.get("TyreLife"),
        "lapsSincePit": None,
        "maxSpeed": maxSpeed,
        "avgSpeed": avgSpeed,
        "pctThrottle": pctThrottle,
        "pctBrake": pctBrake,
        "maxRPM": maxRPM,
        "sourceFile": None,
        "fetchTimestamp": datetime.now(timezone.utc).isoformat(),
    }
    return summary


def compute_lap_summaries(event_dir: Path, out_dir: Path, lap_jsons_root: Path, single: str | None = None, laps_filename: str = "laps.csv", telemetry_dir_name: str = "telemetry") -> list[dict]:
    df_laps = load_laps_df(event_dir, laps_filename=laps_filename)
    # session best per session
    best_time = df_laps["LapTimeSec"].min()

    # map driver -> list of pit laps
    pit_laps = {}
    for _, r in df_laps.iterrows():
        driver = r.get("Driver")
        try:
            lapnum = int(float(r.get("LapNumber")))
        except Exception:
            continue
        if pd.notna(r.get("PitInTime")) and str(r.get("PitInTime")).strip():
            pit_laps.setdefault(driver, []).append(lapnum)

    # locate lap jsons
    event = event_dir.name
    json_files = []
    try:
        json_files = find_lap_jsons(lap_jsons_root, event)
    except FileNotFoundError:
        # try fallback to lap_jsons_root root
        json_files = list(lap_jsons_root.rglob("*.json"))
    results = []
    for p in sorted(json_files):
        j = read_json(p)
        driver = j.get("driver_code") or j.get("lap", {}).get("Driver")
        lapnum = int(j.get("lap_number") or j.get("lap", {}).get("LapNumber") or 0)
        if single:
            # single is like VER:9 or VER
            if ":" in single:
                dcode, ln = single.split(":", 1)
                if driver != dcode or str(lapnum) != ln:
                    continue
            else:
                if driver != single:
                    continue

        telemetry_df = read_telemetry_csv(event_dir, driver, lapnum, telemetry_dir_name=telemetry_dir_name)
        s = compute_from_lap_json(j, telemetry_df)
        s["sourceFile"] = str(p)
        # lapsSincePit: find last pit lap < current lap
        last_pits = pit_laps.get(driver, [])
        last_pit = max([lp for lp in last_pits if lp <= lapnum], default=0)
        s["lapsSincePit"] = None if last_pit == 0 else lapnum - last_pit
        # delta to session best
        if s["lapTimeSec"] is not None and pd.notna(best_time):
            s["deltaToSessionBest"] = float(s["lapTimeSec"] - best_time)
        else:
            s["deltaToSessionBest"] = None
        results.append(s)

    # write outputs
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / "lap_summaries.jsonl"
    parquet_path = out_dir / "lap_summaries.parquet"
    # Validate against JSON Schema if available
    schema_path = Path("schemas") / "lap_summary.schema.json"
    invalid_path = out_dir / "lap_summaries_invalid.jsonl"
    validator = None
    schema = None
    if JSONSCHEMA_AVAILABLE and schema_path.exists():
        with schema_path.open("r", encoding="utf-8") as sf:
            try:
                schema = json.load(sf)
                validator = Draft7Validator(schema)
            except JSONDecodeError:
                print("Warning: failed to parse JSON Schema at", schema_path)

    with jsonl_path.open("w", encoding="utf-8") as f, invalid_path.open("w", encoding="utf-8") as finv:
        for r in results:
            # validate
            is_valid = True
            errors = []
            if validator is not None:
                for e in validator.iter_errors(r):
                    is_valid = False
                    errors.append({"message": e.message, "path": list(e.path)})
            # write canonical record
            f.write(json.dumps(r) + "\n")
            if not is_valid:
                # attach validation errors for inspection
                out = {"record": r, "validation_errors": errors}
                finv.write(json.dumps(out) + "\n")

    # write parquet via pandas
    try:
        df = pd.DataFrame(results)
        # normalize lists into separate columns for sectors
        if "sectorTimes" in df.columns:
            secs = pd.DataFrame(df["sectorTimes"].tolist(), columns=["s1", "s2", "s3"])
            df = pd.concat([df.drop(columns=["sectorTimes"]), secs], axis=1)
        df.to_parquet(parquet_path, index=False)
    except Exception as e:
        print("Warning: failed to write parquet:", e)

    return results


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data-root", default="data", help="Root folder for raw data (default: data)")
    p.add_argument("--lap-jsons-root", default="data/lap_jsons", help="Root folder for lap jsons")
    p.add_argument("--event", required=True, help="Event folder name under --data-root to process")
    p.add_argument("--out-dir", default=None, help="Output directory for lap summaries")
    p.add_argument("--dry-run", action='store_true', help='Compute summaries but skip writing parquet or validation outputs')
    p.add_argument("--single", default=None, help="Optional single filter like VER:9 or VER")
    p.add_argument("--laps-filename", default="laps.csv", help="Filename for laps CSV under event folder")
    p.add_argument("--telemetry-dirname", default="telemetry", help="Telemetry subfolder name under event folder")
    args = p.parse_args()
    data_root = Path(args.data_root)
    lap_jsons_root = Path(args.lap_jsons_root)
    event_dir = data_root / args.event
    if args.out_dir:
        out_dir = Path(args.out_dir)
    else:
        # try to extract year token from event folder name
        year = None
        parts = args.event.split('_')
        if parts and parts[0].isdigit():
            year = parts[0]
        out_dir = Path("data_json") / (year or "unknown") / args.event

    print(f"Computing lap summaries for {event_dir} -> {out_dir}")
    results = compute_lap_summaries(event_dir, out_dir, lap_jsons_root, single=args.single, laps_filename=args.laps_filename, telemetry_dir_name=args.telemetry_dirname)
    print(f"Computed {len(results)} lap summaries")
    if args.dry_run:
        print('Dry-run specified, skipping writing parquet and validation files')
        return
    print(f"Wrote {len(results)} lap summaries to {out_dir}")


if __name__ == "__main__":
    main()
