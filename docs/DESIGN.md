# Design Notes — `uniprot-batch-fetcher`

> See also [DESIGN_NOTES.md](../DESIGN_NOTES.md) in the repository root for additional background.

## 1. Key Design Decisions
- **Core + Thin UI Separation**: `fetch_uniprot.py` holds all parsing, fetching, and formatting logic; `app.py` (Streamlit) imports and reuses those helpers directly without duplicating logic.
- **Packaging & Tooling (`pyproject.toml`)**: Configures `uniprot-fetch` CLI entry point, `pytest` (`pythonpath = ["."]`, `asyncio_default_fixture_loop_scope = "function"`), and `ruff`.
- **Clean Version Control (`.gitignore`)**: Excludes generated `results/` outputs, Python caches, and virtual environments.
- **Local Accession Validation (`ACCESSION_RE`)**: Matches 6-character and 10-character UniProtKB accession patterns before hitting the network, preventing wasted API calls on headers, gene symbols, or malformed tokens in `.csv` files.
- **Merged / Secondary Accession Handling**: Records both `accession` (canonical) and `requested_id` in `metadata.csv` so users can trace redirected/merged IDs.
- **Reproducibility First (`manifest.json`)**: Captures `X-UniProt-Release` / `X-UniProt-Release-Date` response headers, exact CLI parameters, and SHA-256 hashes of generated files.
- **Stable Failure Reason Codes**: `failed_ids.log` uses deterministic codes (`invalid_format`, `not_found`, `http_error`, `network_error`) for downstream automation.
