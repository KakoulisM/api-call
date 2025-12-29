import os
import argparse
from pymongo import MongoClient

import sys
from pathlib import Path as _Path
_repo_root = _Path(__file__).resolve().parents[1]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
from scripts.load_env import load_dotenv
load_dotenv()


def run(args):
    mongo_uri = args.mongo_uri or os.environ.get('MONGODB_URI')
    if not mongo_uri:
        print('MongoDB URI required via --mongo-uri or MONGODB_URI env var')
        return 2
    client = MongoClient(mongo_uri)
    db = client[args.db]
    # Ensure unique index on _id is present by default (Mongo creates it)
    # Create some recommended indexes
    # lap_samples: index on lap_id + idx
    samples = db.get_collection('lap_samples')
    print('Creating index lap_samples: (lap_id, idx)')
    samples.create_index([('lap_id', 1), ('idx', 1)])
    # lap collections (per-driver): recommend index on driver/session fields if stored
    # processing_reports collection: index on event, run_ts
    reports = db.get_collection('processing_reports')
    print('Creating index processing_reports: (event, run_ts)')
    reports.create_index([('event', 1), ('run_ts', -1)])
    print('Indexes created in', args.db)
    return 0


def parse_args():
    p = argparse.ArgumentParser(description='Create recommended MongoDB indexes for telemetry DB')
    p.add_argument('--mongo-uri', type=str, default=None)
    p.add_argument('--db', type=str, required=True)
    return p.parse_args()


if __name__ == '__main__':
    args = parse_args()
    raise SystemExit(run(args))
