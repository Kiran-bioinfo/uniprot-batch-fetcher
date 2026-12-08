<p align="center">
  <img src="assets/banner.jpg" alt="uniprot-batch-fetcher banner" width="100%" />
</p>

<p align="center">
  <img src="assets/logo.png" alt="uniprot-batch-fetcher logo" width="84" />
</p>

<h1 align="center">uniprot-batch-fetcher</h1>

<p align="center">
  Turn a list of UniProtKB accession IDs into analysis-ready <code>proteins.fasta</code>, <code>metadata.csv</code>, and a reproducible <code>manifest.json</code>—via CLI or web UI.
</p>

<p align="center">
  <strong>Live Web App:</strong> <a href="https://uniprot-batch-fetcher.streamlit.app/">https://uniprot-batch-fetcher.streamlit.app/</a>
</p>

---

## Features

* **Two Ways to Run:** Use the **Streamlit Web UI** (`app.py`, no terminal needed) or the **CLI** (`fetch_uniprot.py`).
* **Smart Input Parsing:** Accepts `.txt` (one ID per line, `#` comments) or `.csv` (scans all cells, ignores gene symbols/headers).
* **Reproducible Audit Trail:** Records UniProt release version, CLI parameters, and SHA-256 hashes in `manifest.json`.
* **Resilient Fetching:** Automatic retries with exponential backoff and a `failed_ids.log` for any missed accessions.

---

## Quick Start

### 1. Install
```bash
pip install -r requirements.txt
```

### 2. Run the Web UI (Recommended for Beginners)
```bash
streamlit run app.py
```

### 3. Run from the Terminal
```bash
python fetch_uniprot.py --input examples/sample_ids.txt --out results/
```

---

## Outputs

| File | Description |
| :--- | :--- |
| `proteins.fasta` | Multi-FASTA sequences ready for BLAST, alignment, or docking |
| `metadata.csv` | Gene name, organism, length, reviewed status, function summary, and audit dates |
| `manifest.json` | UniProt release, timestamp, command parameters, and SHA-256 checksums |
| `failed_ids.log` | Failed accessions with reason codes (`not_found`, `http_error`, `network_error`) |

---

## Documentation

* [Setup & Installation](docs/SETUP.md)
* [API & CLI Reference](docs/API.md)
* [Architecture](docs/ARCHITECTURE.md) & [Design Notes](docs/DESIGN.md)
* [Testing & QA](docs/TESTING.md) (`pytest -q`)
* [Debugging & Troubleshooting](docs/DEBUGGING.md)

---

## License

[MIT](LICENSE)
