from pymongo import MongoClient
import os
import sys
import sys
from pathlib import Path as _Path
_repo_root = _Path(__file__).resolve().parents[1]
if str(_repo_root) not in sys.path:
    sys.path.insert(0, str(_repo_root))
from scripts.load_env import load_dotenv

# Ensure .env from repo root is loaded (if present)
load_dotenv()

uri = os.environ.get('MONGODB_URI')
if not uri:
    print('No MONGODB_URI found in environment. Please set it and rerun.')
    sys.exit(2)

print('Attempting to connect to MongoDB...')
try:
    client = MongoClient(uri)
    client.admin.command('ping')
    print('Connected: ping OK')
    # show server info minimal
    info = client.server_info()
    print('Server version:', info.get('version'))
except Exception as e:
    print('Connection failed:', repr(e))
    sys.exit(3)
