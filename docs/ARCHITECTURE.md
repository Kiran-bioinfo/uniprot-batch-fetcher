# Architecture — `uniprot-batch-fetcher`

## 1. High-Level Data Flow
```
Input (.txt / .csv)
   │
   ▼
read_ids() ──► Regex validation (ACCESSION_RE) & deduplication
   │
   ▼
fetch_entry() ──► HTTP GET https://rest.uniprot.org/uniprotkb/{ID}.json
   │                 (retries + exponential backoff on transient errors)
   ├──► ok ──────────► parse_entry() ──► proteins.fasta + metadata.csv
   └──► error ───────► failed_ids.log (invalid_format | not_found | http_error | network_error)
   │
   ▼
write_manifest() ──► manifest.json (CLI args, UniProt release, SHA-256 hashes)
```

## 2. Module Responsibilities
- **`fetch_uniprot.py`** (Core & CLI):
  - **Input Layer (`read_ids`)**: Reads `.txt` or `.csv`, strips comments/whitespace, filters tokens against `ACCESSION_RE`, and preserves insertion order.
  - **Network Layer (`fetch_entry`, `api_message`)**: Uses `requests.Session` with a custom `User-Agent` and capped exponential backoff (`min(2 ** attempt, 8)` seconds).
  - **Transformation Layer**: Extracts sequence, gene name, organism, lineage, function summary, and audit dates from UniProt JSON into `CSV_COLUMNS` and FASTA records.
  - **Output & Provenance Layer**: Writes `proteins.fasta`, `metadata.csv`, `failed_ids.log` (if any failures), and `manifest.json` with SHA-256 checksums.
- **`app.py`** (Streamlit Web UI):
  - Reuses `ACCESSION_RE`, `CSV_COLUMNS`, `fetch_entry`, `parse_entry`, and `entry_to_fasta` from `fetch_uniprot.py` to provide a browser-based interface with `.zip` download support.

## 3. Exit Codes
- `0`: All valid accession IDs were fetched successfully.
- Non-zero: One or more IDs failed to fetch, or an input/runtime error occurred.
