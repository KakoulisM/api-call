import json
from pathlib import Path
import argparse


def split_file(path: Path, out_dir: Path):
    text = path.read_text(encoding='utf-8')
    doc = json.loads(text)
    driver = doc.get('driver_code') or doc.get('driver', {}).get('code') or path.stem
    laps = doc.get('laps') or []
    # default base folder: data/lap_jsons/<session>/ next to repository root when possible
    if out_dir:
        base_out = out_dir
    else:
        session_name = doc.get('session') or ''
        if session_name:
            # put all lap jsons under data/lap_jsons/<session>/
            base_out = Path('data') / 'lap_jsons' / session_name
        else:
            base_out = path.parent / 'lap_jsons'
    # create a driver-named subfolder for easier lookup
    driver_folder = (base_out / driver).resolve()
    driver_folder.mkdir(parents=True, exist_ok=True)
    written = 0
    for i, lap in enumerate(laps, start=1):
        lap_num = lap.get('LapNumber') or lap.get('lap_number') or lap.get('LapNumber') or i
        # normalize lap number to int when possible
        try:
            ln = int(float(lap_num))
        except Exception:
            ln = i
        out_name = f"{driver}_lap{ln}.json"
        out_path = driver_folder / out_name
        # include session/driver metadata for context
        out_doc = {
            'year': doc.get('year'),
            'event': doc.get('event'),
            'session': doc.get('session'),
            'driver_code': driver,
            'lap_index': i,
            'lap_number': ln,
            'lap': lap,
        }
        out_path.write_text(json.dumps(out_doc, ensure_ascii=False, indent=2), encoding='utf-8')
        written += 1
    return written, driver_folder


def main():
    p = argparse.ArgumentParser()
    p.add_argument('path', nargs='?', default='data_json_turns_summaries', help='Path to driver json (e.g. ALB.json) or folder with driver jsons (default: data_json_turns_summaries)')
    p.add_argument('--out', help='Output folder (optional)')
    args = p.parse_args()

    pth = Path(args.path)
    if not pth.exists():
        print('Path not found:', pth)
        raise SystemExit(2)

    files = []
    if pth.is_dir():
        # search recursively for driver json files
        files = [f for f in pth.rglob('*.json') if 'lap_jsons' not in f.parts and 'lap_jsons' not in str(f)]
    else:
        files = [pth]

    print('Discovered', len(files), 'driver JSON files to process')

    total = 0
    out_base = Path(args.out) if args.out else None
    per_driver_counts = {}
    for f in files:
        try:
            n, driver_folder = split_file(f, out_base)
            driver = Path(f).stem
            per_driver_counts[driver] = per_driver_counts.get(driver, 0) + n
            print(f'Wrote {n} lap files for {f.name} -> {driver_folder}')
            total += n
        except Exception as e:
            print('Error processing', f, e)

    for drv, cnt in per_driver_counts.items():
        print(f'Driver {drv}: wrote {cnt} lap files')

    print('Total lap files written:', total)


if __name__ == '__main__':
    main()
