#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"
echo "Starting UniProt Batch Fetcher..."
python3 -m pip install -q -r requirements.txt
python3 -m streamlit run app.py
