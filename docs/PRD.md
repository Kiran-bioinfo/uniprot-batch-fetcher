# Product Requirements Document (PRD) — `uniprot-batch-fetcher`

## 1. Overview
`uniprot-batch-fetcher` is a lightweight, reproducible command-line tool that converts a list of UniProtKB accession IDs into analysis-ready sequence (`proteins.fasta`) and metadata (`metadata.csv`) files, accompanied by a provenance manifest (`manifest.json`) and failure log (`failed_ids.log`).

## 2. Problem Statement
Bioinformatics researchers frequently start with a list of UniProt accession IDs (from differential expression tables, literature, or pipelines) and need:
- A multi-FASTA file for downstream tools (BLAST, alignment, docking).
- Clean, tabular metadata (gene name, organism, length, reviewed status, function summary).
- A reproducible audit trail recording *which* UniProt release was queried and *which* IDs failed.

## 3. Goals & Non-Goals
### Goals
- Accept `.txt` (one ID per line, space/tab-separated, `#` comments) and `.csv` (scans all cells for accession-shaped tokens).
- Validate accession format locally before making network requests.
- Produce `proteins.fasta`, `metadata.csv`, `manifest.json`, and `failed_ids.log`.
- Exit with code `0` only when all valid IDs are fetched, making it safe for CI/pipelines.

### Non-Goals
- Full-text or keyword search against UniProt (use UniProt web/API search directly).
- Sequence alignment, structural analysis, or local database storage.
- Authentication/private data access (uses public UniProtKB REST API).

## 4. Functional Requirements
1. **Input Parsing**: Deduplicate IDs, preserve order, uppercase tokens, ignore non-accession tokens.
2. **Fetching**: Query `https://rest.uniprot.org/uniprotkb/{accession}.json` with configurable retries and timeout.
3. **Interfaces**:
   - **Web UI (`app.py`)**: Streamlit interface for pasting IDs or uploading `.txt`/`.csv` files, previewing results, and downloading `proteins.fasta`, `metadata.csv`, or a `.zip` bundle.
   - **CLI (`fetch_uniprot.py`)**: Supports flags (`--input`, `--out`, `--delay`, `--retries`, `--timeout`) as well as an interactive prompt when `--input` is omitted.
4. **Outputs**:
   - `proteins.fasta`: Standard multi-FASTA format.
   - `metadata.csv`: 6 core columns + 12 audit/provenance columns.
   - `manifest.json`: Timestamp, CLI args, UniProt release/date from headers, SHA-256 hashes of outputs.
   - `failed_ids.log`: Tab-separated `accession`, `reason_code`, `message`.
