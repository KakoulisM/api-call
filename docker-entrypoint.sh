#!/usr/bin/env bash
set -euo pipefail

# Default behaviour: run the scheduler which will trigger pipeline runs at session times.
# Passing any args will run that command instead (useful for debugging).
if [ "$#" -eq 0 ]; then
  echo "Running scheduler: python scripts/scheduler.py"
  exec python scripts/scheduler.py
else
  echo "Running custom command: $@"
  exec "$@"
fi
