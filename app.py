"""Streamlit web UI for uniprot-batch-fetcher (no terminal required)."""

from __future__ import annotations

import csv
import io
import time
import zipfile

import pandas as pd
import requests
import streamlit as st

from fetch_uniprot import (
    ACCESSION_RE,
    CSV_COLUMNS,
    USER_AGENT,
    entry_to_fasta,
    fetch_entry,
    parse_entry,
)

st.set_page_config(page_title="UniProt Batch Fetcher", page_icon="🧬", layout="wide")
st.title("🧬 UniProt Batch Fetcher")
st.caption("Paste UniProt accession IDs or upload a `.txt` / `.csv` file to download FASTA sequences and metadata.")

tab_paste, tab_upload = st.tabs(["Paste IDs", "Upload File (.txt / .csv)"])

raw_tokens: list[str] = []
with tab_paste:
    pasted = st.text_area(
        "UniProt Accession IDs (one per line, or separated by spaces/commas)",
        placeholder="P04637\nP38398\nQ9Y261",
        height=160,
    )
    if pasted.strip():
        for line in pasted.splitlines():
            line = line.split("#", 1)[0]
            raw_tokens.extend(line.replace(",", " ").split())

with tab_upload:
    uploaded = st.file_uploader("Choose a .txt or .csv file", type=["txt", "csv"])
    if uploaded is not None:
        text = uploaded.getvalue().decode("utf-8-sig", errors="replace")
        if uploaded.name.lower().endswith(".csv"):
            for row in csv.reader(io.StringIO(text)):
                raw_tokens.extend(cell.strip() for cell in row)
        else:
            for line in text.splitlines():
                line = line.split("#", 1)[0]
                raw_tokens.extend(line.split())

# Deduplicate & validate using the same ACCESSION_RE as the CLI
seen: set[str] = set()
valid_ids: list[str] = []
ignored_count = 0
for tok in raw_tokens:
    tok = tok.strip().upper()
    if not tok:
        continue
    if not ACCESSION_RE.match(tok):
        ignored_count += 1
        continue
    if tok not in seen:
        seen.add(tok)
        valid_ids.append(tok)

if valid_ids:
    st.info(f"Found **{len(valid_ids)}** unique UniProt ID(s)" + (f" ({ignored_count} non-accession tokens ignored)." if ignored_count else "."))

if st.button("Fetch Proteins", type="primary", disabled=not valid_ids):
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    rows: list[dict] = []
    entries: list[dict] = []
    failures: list[dict] = []

    progress = st.progress(0, text="Starting fetch...")
    for i, acc in enumerate(valid_ids, 1):
        progress.progress(i / len(valid_ids), text=f"Fetching {acc} ({i}/{len(valid_ids)})...")
        status, payload, _ = fetch_entry(session, acc, retries=3, timeout=30)
        if status == "ok":
            rows.append(parse_entry(payload, acc))
            entries.append(payload)
        else:
            failures.append({"ID": acc, "Reason": status, "Details": str(payload)})
        if i < len(valid_ids):
            time.sleep(0.2)
    progress.empty()

    if rows:
        df = pd.DataFrame(rows, columns=CSV_COLUMNS)
        fasta_text = "".join(entry_to_fasta(e) for e in entries)
        csv_text = df.to_csv(index=False)

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("proteins.fasta", fasta_text)
            zf.writestr("metadata.csv", csv_text)

        st.success(f"Fetched **{len(rows)}** protein(s) successfully.")
        col1, col2, col3 = st.columns(3)
        col1.download_button("Download proteins.fasta", fasta_text, file_name="proteins.fasta", mime="text/plain")
        col2.download_button("Download metadata.csv", csv_text, file_name="metadata.csv", mime="text/csv")
        col3.download_button("Download All (.zip)", zip_buf.getvalue(), file_name="uniprot_results.zip", mime="application/zip")

        st.dataframe(df, use_container_width=True)

    if failures:
        st.warning(f"{len(failures)} ID(s) could not be fetched:")
        st.dataframe(pd.DataFrame(failures), use_container_width=True)
