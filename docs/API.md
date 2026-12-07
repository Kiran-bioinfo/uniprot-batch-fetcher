# API & CLI Reference — `uniprot-batch-fetcher`

## 1. UniProtKB REST API Integration
- **Base URL**: `https://rest.uniprot.org/uniprotkb/`
- **Endpoint**: `GET {BASE_URL}{accession}.json`
- **Headers**:
  - Request: `User-Agent: uniprot-batch-fetcher/<version>`
  - Response (captured for `manifest.json`): `X-UniProt-Release`, `X-UniProt-Release-Date`
- **Error Handling**:
  - `404`: Mapped to `not_found`
  - Other `4xx`/`5xx`: Mapped to `http_error` (with message extracted from JSON `messages` field)
  - `requests.RequestException`: Retried up to `--retries` times with capped exponential backoff (`min(2 ** attempt, 8)`s), then mapped to `network_error`.

## 2. CLI Interface
```bash
python fetch_uniprot.py --input <path> --out <dir> [--retries N] [--timeout N]
```
- `--input`: Path to `.txt` or `.csv` file containing UniProt accession IDs.
- `--out`: Output directory (created if it does not exist).
- `--retries`: Number of retry attempts for transient network errors.
- `--timeout`: HTTP request timeout in seconds.
