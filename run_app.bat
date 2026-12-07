@echo off
cd /d "%~dp0"
echo Starting UniProt Batch Fetcher...
python -m pip install -q -r requirements.txt
python -m streamlit run app.py
pause
