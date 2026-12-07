# Debugging & Troubleshooting — `uniprot-batch-fetcher`

## Common Issues

### 1. `ModuleNotFoundError: No module named 'fetch_uniprot'` when running `pytest`
- **Cause**: `pytest` was run from a parent directory instead of inside `uniprot-batch-fetcher/` (where `pyproject.toml` sets `pythonpath = ["."]`).
- **Fix**: `cd uniprot-batch-fetcher` and run `pytest -q`.

### 2. `failed_ids.log` Reason Codes
- `not_found`: UniProtKB returned HTTP 404 (obsolete, deleted, or non-existent accession).
- `http_error`: UniProtKB returned another 4xx/5xx status. Check the message column in `failed_ids.log`.
- `network_error`: Connection timeout, DNS failure, or SSL error after exhausting `--retries`. Try increasing `--timeout` or `--retries`.
- `invalid_format`: Token did not match UniProtKB accession format.

### 3. Empty `proteins.fasta` / `metadata.csv`
- Verify your input file contains valid 6- or 10-character UniProtKB accessions (e.g., `P04637`), not gene symbols (e.g., `TP53`).
