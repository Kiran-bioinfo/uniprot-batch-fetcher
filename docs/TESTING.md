# Testing & QA — `uniprot-batch-fetcher`

## Running Tests
Tests are located in [tests/test_fetch_uniprot.py](../tests/test_fetch_uniprot.py) and use `pytest`.

Run from inside the `uniprot-batch-fetcher` repository root (where `pyproject.toml` configures `pythonpath = ["."]`):
```bash
pytest -q
```

## Test Coverage
The test suite covers:
- Input parsing for `.txt` (comments, whitespace, deduplication) and `.csv` (mixed columns, non-accession tokens).
- Accession regex validation (`ACCESSION_RE`).
- Mocked API responses (`ok`, `not_found`, `http_error`, `network_error`, retries).
- Output generation (`proteins.fasta`, `metadata.csv`, `manifest.json`, `failed_ids.log`).

## QA Checklist Before Release
- Run `python -m pytest -q` and confirm all tests pass.
- Run a smoke test against `examples/sample_ids.txt` and `examples/broken_ids.txt` to verify live UniProtKB API compatibility.
