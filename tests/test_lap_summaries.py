import json
from pathlib import Path
import pytest

DATA_DIR = Path("data_json") / "2025" / "2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race_test_full"
JSONL = DATA_DIR / "lap_summaries.jsonl"


def load_first_n(n=20):
    out = []
    with JSONL.open("r", encoding="utf-8") as f:
        for i, line in enumerate(f):
            if i >= n:
                break
            out.append(json.loads(line))
    return out


def test_record_count():
    assert JSONL.exists(), f"{JSONL} missing"
    # quick sanity: non-empty
    size = JSONL.stat().st_size
    assert size > 0


def test_sector_length_and_laptime_consistency():
    recs = load_first_n(50)
    for r in recs:
        # sectorTimes should be list of len 3 or null
        st = r.get("sectorTimes")
        if st is not None:
            assert isinstance(st, list) and len(st) == 3
        # if all sectors present and lapTimeSec present, they should approximately sum
        if st and r.get("lapTimeSec") is not None:
            if all([s is not None for s in st]):
                ssum = sum(st)
                assert abs(ssum - r["lapTimeSec"]) < 1.0, f"sector sum {ssum} vs lap {r['lapTimeSec']}"


def test_telemetry_aggregates_ranges():
    recs = load_first_n(100)
    for r in recs:
        if r.get("pctThrottle") is not None:
            assert 0.0 <= r["pctThrottle"] <= 1.0
        if r.get("pctBrake") is not None:
            assert 0.0 <= r["pctBrake"] <= 1.0
        if r.get("maxSpeed") is not None:
            assert r["maxSpeed"] >= 0