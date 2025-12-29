#!/usr/bin/env python3
"""Upload a single JSON file into MongoDB as a document in a specified collection.

Usage: python upload_file_to_mongo.py --file path/to/stints.json --db <db> --collection stints --upsert --dry-run
"""
from __future__ import annotations
import argparse
import os
import json
import sys
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--file', required=True)
    p.add_argument('--mongo-uri', default=None)
    p.add_argument('--db', default=None)
    p.add_argument('--collection', default='files')
    p.add_argument('--upsert', action='store_true')
    p.add_argument('--dry-run', action='store_true')
    args = p.parse_args()

    fp = Path(args.file)
    if not fp.exists():
        print('File not found:', fp)
        return 2
    try:
        raw = json.loads(fp.read_text(encoding='utf-8'))
    except Exception as e:
        print('Failed to read JSON file:', e)
        return 3
    # If the JSON root is a list, wrap into a single document to store as one record
    if isinstance(raw, list):
        doc = {'items': raw}
    elif isinstance(raw, dict):
        doc = raw
    else:
        doc = {'value': raw}

    mongo_uri = args.mongo_uri or os.environ.get('MONGODB_URI')
    if not mongo_uri and not args.dry_run:
        print('MONGODB_URI required via env or --mongo-uri')
        return 4

    # Build a simple _id from filename unless one exists
    if '_id' not in doc:
        doc['_id'] = fp.stem.replace(' ', '_')
    # attach provenance
    doc['_uploaded_from'] = str(fp)

    if args.dry_run:
        print('(dry-run) Would upsert file', fp.name, 'into', f'{args.db}.{args.collection}', '_id=', doc.get('_id'))
        return 0

    try:
        from pymongo import MongoClient
    except Exception as e:
        print('pymongo not available:', e)
        return 5

    client = MongoClient(mongo_uri)
    # choose db name
    dbname = args.db or fp.parent.name
    db = client[dbname]
    coll = db[args.collection]
    try:
        if args.upsert:
            coll.replace_one({'_id': doc.get('_id')}, doc, upsert=True)
            print('Upserted', fp.name, '->', f'{dbname}.{args.collection}')
        else:
            coll.insert_one(doc)
            print('Inserted', fp.name, '->', f'{dbname}.{args.collection}')
    except Exception as e:
        print('Failed to write file to MongoDB:', e)
        return 6
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
