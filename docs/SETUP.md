# Setup & Installation — `uniprot-batch-fetcher`

## Prerequisites
- Python 3.9+
- `pip`

## Installation
1. Clone the repository and enter the directory:
   ```bash
   git clone <repo-url>
   cd uniprot-batch-fetcher
   ```
2. (Recommended) Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   # Windows (PowerShell):
   .venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   ```
3. Install runtime dependencies (or install as an editable package):
   ```bash
   pip install -r requirements.txt
   # or:
   pip install -e .
   ```
4. (Optional) Install development/test dependencies:
   ```bash
   pip install -r requirements-dev.txt
   ```

## Quick Start
- **Web UI (Beginner-Friendly)**: Double-click `run_app.bat` (Windows) or run `./run_app.sh` (macOS/Linux), or run:
  ```bash
  python -m streamlit run app.py
  ```
- **CLI**:
  ```bash
  python fetch_uniprot.py --input examples/sample_ids.txt --out results/
  ```
- **Interactive Prompt**:
  ```bash
  python fetch_uniprot.py
  ```
