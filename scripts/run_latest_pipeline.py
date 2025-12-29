import subprocess
import sys
import argparse
from pathlib import Path
import sys
from pathlib import Path as _Path
_repo_root = _Path(__file__).resolve().parents[1]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
from scripts.load_env import load_dotenv  # loads repo .env into environment when available
load_dotenv()


def run(cmd, cwd, desc=None):
    if desc:
        print('==>', desc)
    print('Running:', ' '.join(cmd), 'in', str(cwd))
    res = subprocess.run(cmd, shell=False, cwd=str(cwd))
    if res.returncode != 0:
        print('Command failed with code', res.returncode)
        sys.exit(res.returncode)


def main():
    p = argparse.ArgumentParser(description='Run full pipeline')
    p.add_argument('--no-upload', action='store_true', help='Skip uploading summaries to MongoDB')
    p.add_argument('--mongo-uri', type=str, default=None, help='MongoDB connection string to pass to uploader')
    p.add_argument('--split-laps', action='store_true', help='Split driver JSONs into per-lap JSON files after summaries')
    p.add_argument('--upload-laps', action='store_true', help='Upload per-lap JSONs to MongoDB after splitting (requires MONGODB_URI or --mongo-uri)')
    args = p.parse_args()

    repo_root = Path(__file__).resolve().parents[1]

    # 1) Fetch latest session and save telemetry
    run(['python', 'fetch_latest_save_local.py', '--latest', '--fetch-telemetry'], repo_root, 'Fetch latest session via FastF1/OpenF1')

    # 2) Consolidate raw data into per-driver JSONs
    run(['python', 'scripts/consolidate_to_json.py'], repo_root, 'Consolidate telemetry CSVs into data_json')

    # 3) Assign turns (kmeans or FastF1) to per-driver JSONs
    run(['python', 'scripts/add_turn_checkpoints.py'], repo_root, 'Assign telemetry rows to track turns')

    # 3.5) Normalize turn files to the expected shape for downstream steps
    run(['python', 'scripts/normalize_driver_files.py'], repo_root, 'Normalize driver files to data_json_turns_normalized')

    # 4) Build full per-turn files from telemetry CSVs (if script exists)
    full_script = repo_root / 'scripts' / 'write_full_turn_files.py'
    if full_script.exists():
        run(['python', str(full_script)], repo_root, 'Embed full per-turn telemetry using local CSVs')

    # 5) Generate entering/middle/exit summaries
    run(['python', 'scripts/generate_turn_summaries.py'], repo_root, 'Generate per-turn entering/middle/exit summaries')

    print('\nPipeline completed. Summaries are under data_json_turns_summaries')

    # Optional: split driver JSONs into lap JSONs organized by session/driver
    if args.split_laps:
        splitter = repo_root / 'scripts' / 'split_driver_into_lap_jsons.py'
        if splitter.exists():
            # target the entire summaries root
            run(['python', str(splitter), 'data_json_turns_summaries'], repo_root, 'Split driver JSONs into lap JSONs under data/lap_jsons')
        else:
            print('Splitter script not found, skipping lap splitting')

        # optionally upload the lap jsons to MongoDB
        if args.upload_laps:
            uploader_laps = repo_root / 'scripts' / 'upload_lap_jsons_to_mongo.py'
            if uploader_laps.exists():
                cmd2 = ['python', str(uploader_laps), '--path', 'data/lap_jsons']
                if args.mongo_uri:
                    cmd2 += ['--mongo-uri', args.mongo_uri]
                else:
                    env_mongo = __import__('os').environ.get('MONGODB_URI')
                    if env_mongo:
                        cmd2 += ['--mongo-uri', env_mongo]
                run(cmd2, repo_root, 'Upload lap JSONs to MongoDB')
            else:
                print('Lap uploader script not found, skipping lap upload')

    if not args.no_upload:
        uploader = repo_root / 'scripts' / 'upload_summaries_to_mongo.py'
        if uploader.exists():
            cmd = ['python', str(uploader), '--upsert', '--path', 'data_json_turns_summaries', '--dry-run']
            # prefer explicit CLI arg, otherwise fallback to env var
            if args.mongo_uri:
                cmd += ['--mongo-uri', args.mongo_uri]
            else:
                env_mongo = None
                try:
                    env_mongo = __import__('os').environ.get('MONGODB_URI')
                except Exception:
                    env_mongo = None
                if env_mongo:
                    # if an env var exists, allow it but still default to dry-run
                    cmd += ['--mongo-uri', env_mongo]

            # run uploader and ensure errors propagate
            run(cmd, repo_root, 'Upload turn summaries to MongoDB (dry-run by default)')
        else:
            print('Uploader script not found, skipping upload')


if __name__ == '__main__':
    main()
