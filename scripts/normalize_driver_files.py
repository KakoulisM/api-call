import json
from pathlib import Path


def load(p: Path):
    with open(p, 'r', encoding='utf-8') as f:
        return json.load(f)


def save(p: Path, d):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=2, ensure_ascii=False)


def normalize_all(src_root: Path, out_root: Path):
    for p in src_root.rglob('*.json'):
        rel = p.relative_to(src_root)
        d = load(p)
        changed = False
        for lap in d.get('laps', []):
            turns = lap.get('turns')
            if turns:
                # move turns into telemetry mapping
                lap['telemetry'] = turns
                # remove old keys if present
                if 'telemetry_sector1' in lap: del lap['telemetry_sector1']
                if 'telemetry_sector2' in lap: del lap['telemetry_sector2']
                if 'telemetry_sector3' in lap: del lap['telemetry_sector3']
                if 'turns' in lap: del lap['turns']
                changed = True
        outp = out_root / rel
        if changed:
            save(outp, d)
        else:
            # copy as-is
            save(outp, d)


def main():
    src = Path('data_json_turns')
    out = Path('data_json_turns_normalized')
    normalize_all(src, out)
    print('Wrote normalized files to', out)


if __name__ == '__main__':
    main()
