"""Small helper to percent-encode MongoDB username/password and print an SRV URI.

Usage:
    python scripts/encode_mongo_uri.py --user myUser --password 'P@ss/word#1' --cluster mongocluster.ob8h9qb.mongodb.net

This prints a safe mongodb+srv:// URI you can copy into PowerShell.
"""
from urllib.parse import quote_plus
import argparse

p = argparse.ArgumentParser()
p.add_argument('--user', required=True)
p.add_argument('--password', required=True)
p.add_argument('--cluster', required=True, help='cluster host like mongocluster.ob8h9qb.mongodb.net')
p.add_argument('--params', default='?appName=MongoCluster')
args = p.parse_args()

user = args.user
pw = args.password
cluster = args.cluster
params = args.params
pw_enc = quote_plus(pw)
uri = f"mongodb+srv://{user}:{pw_enc}@{cluster}/{params}"
print(uri)
