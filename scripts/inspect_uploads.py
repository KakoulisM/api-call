#!/usr/bin/env python3
"""Inspect MongoDB for uploads created by this pipeline.

This script reads MONGODB_URI from the environment (or .env via python-dotenv if available)
and connects to the server. It lists databases whose names look like pipeline uploads
and prints collection names and document counts for quick verification.

If no MONGODB_URI is found, the script runs in dry-run mode and prints what it would do.
"""
from __future__ import annotations

import os
import sys
import json
import logging

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

MONGO_URI = os.environ.get('MONGODB_URI')

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

PIPELINE_DB_HINTS = ['track', 'tracks', 'lap', 'laps', 'summary', 'summaries', 'processing', 'lap_samples']

def looks_like_pipeline_db(name: str) -> bool:
    ln = name.lower()
    for h in PIPELINE_DB_HINTS:
        if h in ln:
            return True
    return False

def main():
    if not MONGO_URI:
        logging.info('No MONGODB_URI found in environment. Dry-run only: would connect and list DBs matching hints %s', PIPELINE_DB_HINTS)
        print('\nSample hint-based DB list to look for:')
        for h in PIPELINE_DB_HINTS:
            print(' - contains:', h)
        print('\nProvide MONGODB_URI in environment or .env to perform live inspection.')
        return

    try:
        from pymongo import MongoClient
    except Exception as e:
        logging.error('pymongo not available: %s', e)
        sys.exit(2)

    logging.info('Connecting to MongoDB...')
    client = MongoClient(MONGO_URI)
    try:
        # quick ping
        client.admin.command('ping')
    except Exception as e:
        logging.error('Failed to ping MongoDB: %s', e)
        sys.exit(3)

    dbs = client.list_database_names()
    # filter dbs by pipeline hints or user confirmation
    candidate = [d for d in dbs if looks_like_pipeline_db(d)]
    if not candidate:
        logging.info('No database names matched pipeline hints. Showing all DBs (small list)')
        candidate = dbs

    report = {}
    for dbn in sorted(candidate):
        try:
            db = client[dbn]
            cols = db.list_collection_names()
            report[dbn] = {}
            for c in sorted(cols):
                try:
                    cnt = db[c].estimated_document_count()
                except Exception:
                    try:
                        cnt = db[c].count_documents({})
                    except Exception:
                        cnt = None
                report[dbn][c] = cnt
        except Exception as e:
            logging.warning('Failed to inspect DB %s: %s', dbn, e)

    # Pretty print summary
    print(json.dumps(report, indent=2, sort_keys=True))

    # Also print a short human summary
    print('\nSummary:')
    for dbn, cols in report.items():
        total = sum(v for v in cols.values() if isinstance(v, int))
        print(f"- {dbn}: {len(cols)} collections, ~{total} documents (estimated)")

if __name__ == '__main__':
    main()
