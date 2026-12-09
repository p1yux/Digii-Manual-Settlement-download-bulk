# Bulk Manual Settlement Export

## Run Commands

### 1. Check with Sample Payload (`sample/`)

```powershell
.\env\Scripts\Activate.ps1
python main.py sample\sample_payload.xlsx --dry-run
python main.py sample\sample_payload.xlsx
```

*(You can also test the CSV sample with `python main.py sample\sample_payload.csv`. Check `output/` for the generated CSV and status log.)*

### 2. Run with Actual Payload (`input/`)

Paste your Excel (`.xlsx`/`.xlsm`) or `.csv` / `.txt` file inside `input/` with columns `programme name`, `batch year`, `sequence` (and optional `department`), then run:

```powershell
.\env\Scripts\Activate.ps1
python main.py --dry-run
python main.py
```

*(To retry any failed or timed-out rows saved in `missing/`, run: `python main.py "missing\Missing Payload <timestamp>.xlsx"`.)*

---

## Overview

Automates downloading bulk manual settlement data from the portal APIs for hundreds of programme/batch/sequence records, combining all rows into one CSV, logging per-record status, and saving any timed-out or failed rows to `missing/` for easy retry.

## Folder Layout

```text
├── .env                  # Your DOMAIN and AUTH_TOKEN
├── main.py               # Run script
├── input/                # Paste your actual Excel (.xlsx) or CSV/TXT payload file here
├── sample/               # Sample payload files to test a run
├── output/               # Generated CSV + side-by-side status log file
├── missing/              # Generated payload file for any timed-out / failed records
├── Formats/              # Reference API JSON schemas
└── src/bulk_settlement/  # Core modules
```

## Generated Files

- **Terminal**: live per-record progress (`OK`, `EMPTY`, `MISSED`, `ERROR`) and final summary.
- **`output/<OUTPUT_PREFIX> <datetime>.csv`**: combined settlement rows (flushed incrementally after each record).
- **`output/<OUTPUT_PREFIX> <datetime> - Log.txt`**: detailed status log showing summary counts, missed/failed rows, and exact error messages.
- **`missing/Missing Payload <datetime>.xlsx` (or `.csv`)**: created whenever any request gets no response within 10 seconds (`DOWNLOAD_TIMEOUT=10`) or throws an error, using the exact same payload columns so you can re-run it directly.

## Configuration (`.env`)

```env
DOMAIN=https://portal.example.com
AUTH_TOKEN=your_auth_token_here
AUTH_HEADER_NAME=Auth-Token
OUTPUT_PREFIX=Manual Settlement
REQUEST_TIMEOUT=30
DOWNLOAD_TIMEOUT=10
MAX_RETRIES=3
INPUT_DIR=input
OUTPUT_DIR=output
MISSING_DIR=missing
```

## CLI Options

- `--dry-run`: validate input and resolve programme IDs via API 1 without downloading rows or writing files
- `--sheet "Sheet1"`: read a specific Excel worksheet
- `--fail-fast`: stop immediately on the first error instead of continuing and saving to `missing/`
- `--strict-duplicates`: error if a programme name matches multiple IDs across departments
- `-v` / `--verbose`: print debug logs
