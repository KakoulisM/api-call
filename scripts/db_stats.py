#!/usr/bin/env python3
"""Print MongoDB database and collection stats to help locate large collections."""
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
if not MONGO_URI:
    print('MONGODB_URI not set in environment or .env. Aborting.')
    raise SystemExit(2)

try:
    from pymongo import MongoClient
except Exception as e:
    print('pymongo not available:', e)
    raise SystemExit(3)

client = MongoClient(MONGO_URI)

def human(n: int) -> str:
    for unit in ['B','KB','MB','GB','TB']:
        if n < 1024.0:
            return f"{n:.2f}{unit}"
        n /= 1024.0
    return f"{n:.2f}PB"

def main():
    try:
        client.admin.command('ping')
    except Exception as e:
        print('Failed to ping MongoDB:', e)
        raise SystemExit(4)

    dbs = client.list_database_names()
    summary = {}
    for dbn in sorted(dbs):
        try:
            db = client[dbn]
            stats = db.command('dbstats')
            coll_stats = {}
            for coll in db.list_collection_names():
                try:
                    coll_info = db.command('collStats', coll)
                    coll_stats[coll] = {
                        'count': int(coll_info.get('count', 0)),
                        'size': int(coll_info.get('size', 0)),
                        'storageSize': int(coll_info.get('storageSize', 0)),
                        'avgObjSize': int(coll_info.get('avgObjSize') or 0),
                    }
                except Exception as e:
                    coll_stats[coll] = {'error': str(e)}
            summary[dbn] = {
                'dbSize': int(stats.get('dataSize', 0)),
                'storageSize': int(stats.get('storageSize', 0)),
                'collections': coll_stats,
            }
        except Exception as e:
            summary[dbn] = {'error': str(e)}

    # print concise human-readable report
    for dbn, info in summary.items():
        if 'error' in info:
            print(f"DB {dbn}: error: {info['error']}")
            continue
        print(f"DB {dbn}: dataSize={human(info['dbSize'])} storageSize={human(info['storageSize'])}")
        # sort collections by storageSize desc
        coll_items = []
        for c,ci in info['collections'].items():
            if 'error' in ci:
                coll_items.append((c, -1, ci))
            else:
                coll_items.append((c, ci.get('storageSize',0), ci))
        coll_items.sort(key=lambda x: x[1] if isinstance(x[1], int) else -1, reverse=True)
        for c,size,ci in coll_items[:20]:
            if size == -1:
                print(f"  - {c}: error: {ci.get('error')}")
            else:
                print(f"  - {c}: count={ci.get('count')} size={human(ci.get('size'))} storage={human(ci.get('storageSize'))} avg={human(ci.get('avgObjSize'))}")

if __name__ == '__main__':
    main()
