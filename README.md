# FastF1 Replay Prototype

This small prototype replays the 2025 Australian Grand Prix session (simulated) and provides plotting utilities for telemetry analysis.

Files:
- `replay_prototype_notebook.ipynb`: Jupyter notebook with fetch + plotting utilities.
- `requirements.txt`: Python dependencies.

Quick start:

1. Create and activate a Python environment (recommended):

```powershell
# FastF1 Replay Prototype

This repository contains a prototype for discovering, fetching, saving and replaying motorsport session data (telemetry, laps, results and metadata). The project includes a fetch script, a PowerShell wrapper and a notebook with plotting examples.

This README explains how to set up the environment, run the fetcher, where data is stored, and how to schedule automated runs on Windows.

**Repository layout**
- `fetch_latest_save_local.py`: Main script to discover and fetch the latest session data and save it to `data/`.
- `run_fetch_latest.ps1`: PowerShell wrapper that activates a virtual environment and runs the fetch script with supplied args.
- `requirements.txt`: Python dependencies required by the scripts and notebook.
- `replay_prototype_notebook.ipynb`: Notebook demonstrating loading and plotting saved session data.
- `data/`: Directory where fetched sessions are saved; includes telemetry CSVs and metadata JSONs.

Example `data/` layout (one saved session):

```
data/
	2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race/
		drivers.json
		event.json
		laps.csv
		results.csv
		session_meta.json
		stints.json
		race_control.json
		telemetry/
			ALO_lap1.csv
			ALO_lap2.csv
			...
	runs/
		2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race.done
```

Getting started
---------------

Prerequisites:
- Windows OS (instructions assume PowerShell).
- Python 3.9+ installed and on PATH.

1) Create and activate a virtual environment (recommended):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt
```

2) Run the fetcher manually

```powershell
# Fetch the latest discovered session and save locally
python fetch_latest_save_local.py --latest

# Example: force refetch and verbose logging
python fetch_latest_save_local.py --latest --force --verbose
```

Or use the PowerShell wrapper which handles venv activation for you:

```powershell
.\run_fetch_latest.ps1 -Year 2025
```

Script flags and behavior
-------------------------
- `--latest` (default): Discover and fetch the latest available session.
- `--year <YYYY>`: Restrict discovery to a single year.
- `--event <EVENT_NAME>` / `--session <SESSION_NAME>`: Fetch a specific event/session when supported by the discovery logic.
- `--force`: Re-fetch even if a run marker exists.
- `--verbose`: Increase logging output for debugging.

Run markers and idempotency
---------------------------
After a successful fetch the script writes a run marker file under `data/runs/` named like:

```
2025_FORMULA_1_ETIHAD_AIRWAYS_ABU_DHABI_GRAND_PRIX_2025__Race.done
```

When a run marker exists the default behavior is to skip fetching that session. Use `--force` to override.

Notebook and replay
-------------------
Open `replay_prototype_notebook.ipynb` in Jupyter or VS Code. The notebook demonstrates loading saved CSV/JSON files from `data/` and plotting telemetry using `matplotlib` (and optionally `fastf1` if installed and configured).

Environment variables and external APIs
--------------------------------------
The fetcher may use upstream services (for example, FastF1/OpenF1 endpoints). If a remote API requires credentials, set the following environment variable before running the script:

- `OPENF1_SESSION_KEY` — API token used by the fetch utilities (name may differ depending on integration).

If you do not have an API key the script will attempt to use local cache and saved `data/` files, but some telemetry may not be available.

Scheduling on Windows (Task Scheduler)
-------------------------------------
To fetch periodically during an event, configure a Scheduled Task to run the PowerShell wrapper every 5 minutes during event hours. Example action settings:

- Program/script: `powershell.exe`
- Add arguments:

```
-ExecutionPolicy Bypass -File "C:\repositories\api call\run_fetch_latest.ps1" -Year 2025
```

Tips:
- Use a start time and end time covering the event day and set the task to repeat every 5 minutes for the desired duration.
- Ensure the task runs under an account with access to the repository path and to any credentials/environment variables required.

Troubleshooting
---------------
- No files created: run with `--verbose` to see discovery and fetch logs.
- Virtual environment issues: ensure `.venv` exists and you activated it or use the wrapper to auto-activate.
- Missing telemetry: check network access, API keys (`OPENF1_SESSION_KEY`) and upstream service availability.

Further work / Contributing
--------------------------
- Add fallback OpenF1 endpoints and robust retry behavior.
- Add a lightweight REST API to serve saved session files.
- Add ingestion into a database (MongoDB or other) for querying historical data.

Need help?
-----------
If you'd like me to add a Task Scheduler XML export, wrap this as a Windows Service, or add CI automation (GitHub Actions), tell me which and I'll implement it.
JSON output (consolidated per-driver)
-----------------------------------
A helper script is included to consolidate scattered telemetry CSVs and session files into per-driver JSON files for easier analysis. The script writes files to `data_json/<year>/<event>/<session>/<driver>.json` and contains the driver metadata, lap-level metadata and a concatenated telemetry timeline.

To run the consolidation script:

```powershell
python scripts/consolidate_to_json.py
```

The output directory will be `data_json/`. Each driver JSON is structured so you can easily query what happened to a driver at any time (lap metadata + per-sample telemetry rows).

Docker
------

You can run the fetcher inside a Docker container. Two examples are provided: a `Dockerfile` for building an image and a `docker-compose.yml` for easy local runs with the `data/` directory mounted.

Build the image (from repository root):

```powershell
docker build -t api-fetcher:latest .
```

Run the container and mount local `data/` so results are written back to your host:

```powershell
docker run --rm -v ${PWD}/data:C:/app/data -w C:/app api-fetcher:latest
```

Using Docker Compose (recommended for development):

```powershell
docker-compose up --build
```

Triggering runs from inside the container
---------------------------------------
You can override the container command to trigger specific fetcher options. Example: run the latest fetch with verbose logging:

```powershell
docker run --rm -v ${PWD}/data:C:/app/data -w C:/app api-fetcher:latest python fetch_latest_save_local.py --latest --verbose
```

Scheduling and automation
-------------------------
- Use a host scheduler (Windows Task Scheduler) to run `docker run` commands on a schedule.
- For a container-native scheduler, use a small sidecar that sleeps and invokes the script on interval or configure a Kubernetes CronJob.

GitHub Actions: Run pipeline in container
----------------------------------------

A GitHub Actions workflow is provided to build the Docker image and run the full pipeline inside the container. Trigger it manually from the Actions tab and optionally set `no_upload` to `true` to skip uploading to MongoDB.

Run locally with Docker
-----------------------

To build and run the pipeline locally inside the same image used in CI:

```powershell
docker build -t api-fetcher:latest .

# Run the full pipeline (will mount ./data so outputs are persisted)
docker run --rm -v ${PWD}/data:C:/app/data -w C:/app api-fetcher:latest python scripts/run_latest_pipeline.py

# Skip upload to MongoDB
docker run --rm -v ${PWD}/data:C:/app/data -w C:/app api-fetcher:latest python scripts/run_latest_pipeline.py --no-upload
```

Notes
-----
- The `Dockerfile` uses Python 3.11-slim and installs dependencies from `requirements.txt`. If you need system libraries, add them to the `apt-get install` line.
- The `docker-compose.yml` binds `./data` into `/app/data` so fetched files persist on the host.

