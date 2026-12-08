"""Streamlit web UI for uniprot-batch-fetcher (no terminal required)."""

from __future__ import annotations

import csv
import html
import io
import json
import time
import zipfile

import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

from fetch_uniprot import (
    CSV_COLUMNS,
    USER_AGENT,
    entry_to_fasta,
    fetch_entry,
    parse_entry,
    parse_tokens,
)

from pathlib import Path

_ASSETS_DIR = Path(__file__).resolve().parent / "assets"
_LOGO_PATH = _ASSETS_DIR / "logo.png"

st.set_page_config(
    page_title="UniProt Batch Fetcher",
    page_icon=str(_LOGO_PATH) if _LOGO_PATH.exists() else "🧬",
    layout="wide",
)

st.markdown(
    """
    <style>
      /* Calm, lab-instrument UI: theme-compatible chrome with single teal accent */
      [data-testid="stDecoration"] {
        background-image: linear-gradient(90deg, #0f766e, #14b8a6) !important;
      }
      .block-container {
        max-width: 920px;
        padding-top: 4.5rem;
        padding-bottom: 3rem;
      }
      @media (max-width: 640px) {
        .block-container {
          padding-top: 4.25rem;
          padding-left: 0.9rem;
          padding-right: 0.9rem;
          padding-bottom: 2.25rem;
        }
      }
      .app-header {
        border-bottom: 1px solid rgba(128, 128, 128, 0.28);
        padding-bottom: 1rem;
        margin-bottom: 1.5rem;
        color: inherit;
      }
      .app-header h1 {
        margin: 0;
        font-size: 1.65rem;
        font-weight: 600;
        letter-spacing: -0.02em;
        color: inherit;
      }
      .app-header h1 a,
      .app-header [data-testid="stHeaderActionElements"] {
        display: none !important;
      }
      .app-header p {
        margin: 0.35rem 0 0;
        font-size: 0.9rem;
        color: inherit;
        opacity: 0.78;
      }
      .app-header code {
        background: rgba(15, 118, 110, 0.14);
        border: 1px solid rgba(15, 118, 110, 0.35);
        color: inherit;
        padding: 0.08rem 0.38rem;
        border-radius: 5px;
        font-size: 0.84em;
      }
      .stTextArea [data-baseweb="textarea"],
      .stTextArea textarea,
      .stFileUploader section {
        border-radius: 8px !important;
      }
      .stTextArea [data-baseweb="textarea"]:focus-within {
        border-color: #0f766e !important;
        box-shadow: 0 0 0 1px #0f766e !important;
      }
      .stFileUploader section:focus-within {
        border-color: #0f766e !important;
      }
      [data-testid="stFileUploaderFile"] {
        border-radius: 8px !important;
        border: 1px solid rgba(128, 128, 128, 0.28) !important;
      }
      .stApp [data-testid="stFileUploaderDropzoneInstructions"] small {
        color: light-dark(#475569, #cbd5e1) !important;
      }
      .stApp [data-testid="stProgress"] [role="progressbar"] > div > div {
        background-color: light-dark(rgba(15, 23, 42, 0.12), rgba(226, 232, 240, 0.18)) !important;
      }
      .stApp [data-testid="stProgress"] [role="progressbar"] > div > div > div {
        background-color: light-dark(#0f766e, #2dd4bf) !important;
      }
      .stApp [data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]),
      .stApp [role="alert"]:has([data-testid="stAlertContentWarning"]),
      .stApp [data-testid="stAlert"]:has([data-testid="stAlertContentWarning"]) [data-testid="stAlertContentWarning"],
      .stApp [role="alert"]:has([data-testid="stAlertContentWarning"]) svg {
        color: light-dark(#713f12, #fef08a) !important;
      }
      .stButton > button[kind="primary"]:not(:disabled) {
        background-color: #0f766e !important;
        color: #ffffff !important;
        border: 1px solid #0f766e !important;
        border-radius: 8px !important;
        padding: 0.5rem 1.25rem !important;
        font-weight: 500 !important;
      }
      .stButton > button[kind="primary"]:not(:disabled):hover {
        background-color: #0d5e58 !important;
        border-color: #0d5e58 !important;
      }
      .stButton > button[kind="primary"]:disabled {
        background-color: rgba(128, 128, 128, 0.22) !important;
        color: inherit !important;
        border: 1px solid rgba(128, 128, 128, 0.35) !important;
        border-radius: 8px !important;
        padding: 0.5rem 1.25rem !important;
        font-weight: 500 !important;
        opacity: 0.45 !important;
        cursor: not-allowed !important;
      }
      .stDownloadButton > button {
        border-radius: 8px !important;
      }
      .stButton > button[kind="secondary"]:hover,
      .stButton > button[kind="secondary"]:focus-visible,
      .stButton > button[kind="secondary"]:active,
      .stDownloadButton > button:hover,
      .stDownloadButton > button:focus-visible,
      .stDownloadButton > button:active,
      .stFileUploader section button:hover,
      .stFileUploader section button:focus-visible {
        border-color: #14b8a6 !important;
        color: inherit !important;
        box-shadow: 0 0 0 1px rgba(20, 184, 166, 0.35) !important;
      }
      .stTabs [data-baseweb="tab"] {
        font-weight: 500;
      }
      .stTabs [data-baseweb="tab"]:hover,
      .stTabs [data-baseweb="tab"]:focus-visible {
        color: inherit !important;
      }
      .stTabs [aria-selected="true"] {
        color: inherit !important;
        font-weight: 600 !important;
      }
      .stTabs [data-baseweb="tab-highlight"] {
        background-color: #14b8a6 !important;
      }
    </style>
    <div class="app-header">
      <h1>UniProt Batch Fetcher</h1>
      <p>Paste UniProt accession IDs or upload a <code>.txt</code> / <code>.csv</code> file to export FASTA sequences and metadata.</p>
    </div>
    """,
    unsafe_allow_html=True,
)


def build_failure_tree_html(failures: list[dict]) -> str:
    """Build standalone HTML/CSS/JS for the interactive failed-accessions tree."""
    if not failures:
        return ""

    grouped: dict[str, list[dict]] = {}
    for item in failures:
        grouped.setdefault(item["Reason"], []).append(item)

    failed_ids_json = json.dumps("\n".join(str(f["ID"]) for f in failures)).replace(
        "</", "<\\/"
    )
    groups_html = []
    for reason, items in grouped.items():
        safe_reason = html.escape(str(reason))
        rows_html = "".join(
            f"""
            <div class="tree-leaf">
              <div class="leaf-left">
                <span class="dot"></span>
                <span class="acc-id">{html.escape(str(it["ID"]))}</span>
                <span class="badge">{safe_reason}</span>
              </div>
              <div class="leaf-detail">{html.escape(str(it["Details"]))}</div>
            </div>
            """
            for it in items
        )
        groups_html.append(
            f"""
            <details class="tree-group" open>
              <summary class="tree-summary">
                <span class="summary-left">
                  <span class="chevron">▾</span>
                  <span class="reason-title">{safe_reason}</span>
                  <span class="count-pill">{len(items)}</span>
                </span>
                <span class="host-tag">rest.uniprot.org:443</span>
              </summary>
              <div class="tree-leaves">{rows_html}</div>
            </details>
            """
        )

    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8" />
  <style>
    :root {{
      --card-bg: #ffffff;
      --header-bg: #f7f9f8;
      --text-primary: #111c18;
      --text-muted: #52635c;
      --border: #dce3df;
      --leaf-border: #eef2f0;
      --leaf-hover: #f7f9f8;
      --dot-color: #dc2626;
      --count-bg: #fef2f2;
      --count-text: #b91c1c;
      --count-border: #fecaca;
      --badge-bg: #fef3c7;
      --badge-text: #92400e;
      --badge-border: #fde68a;
      --btn-bg: #0f766e;
      --btn-hover: #0d5e58;
      --btn-text: #ffffff;
    }}
    :root[data-theme="dark"] {{
      --card-bg: #161b22;
      --header-bg: #1f2630;
      --text-primary: #e6edf3;
      --text-muted: #9fb0c0;
      --border: #30363d;
      --leaf-border: #262c36;
      --leaf-hover: #1c222b;
      --dot-color: #f85149;
      --count-bg: #3d1a1e;
      --count-text: #ffa198;
      --count-border: #6e2b31;
      --badge-bg: #342712;
      --badge-text: #f2cc60;
      --badge-border: #63491d;
      --btn-bg: #0f766e;
      --btn-hover: #0d5e58;
      --btn-text: #ffffff;
    }}
    * {{
      box-sizing: border-box;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }}
    html, body {{
      height: 100%;
      margin: 0;
    }}
    body {{
      padding: 4px 0;
      background: transparent;
      color: var(--text-primary);
      overflow: hidden;
    }}
    .card {{
      border: 1px solid var(--border);
      border-radius: 10px;
      background: var(--card-bg);
      overflow: hidden;
      max-height: 100%;
      display: flex;
      flex-direction: column;
    }}
    .card-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px;
      flex-shrink: 0;
      padding: 12px 16px;
      border-bottom: 1px solid var(--border);
      background: var(--header-bg);
    }}
    .header-title {{
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 14px;
      font-weight: 600;
      color: var(--text-primary);
      min-width: 0;
    }}
    .pulse-dot {{
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--dot-color);
      flex-shrink: 0;
    }}
    .copy-btn {{
      background: var(--btn-bg);
      color: var(--btn-text);
      border: none;
      border-radius: 6px;
      padding: 6px 12px;
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
      transition: background 150ms ease;
      flex-shrink: 0;
    }}
    .copy-btn:hover {{ background: var(--btn-hover); }}
    .tree-wrap {{
      padding: 12px;
      display: flex;
      flex-direction: column;
      gap: 10px;
      flex: 1 1 auto;
      min-height: 0;
      overflow-y: auto;
      overflow-x: hidden;
    }}
    .tree-group {{
      border: 1px solid var(--border);
      border-radius: 8px;
      background: var(--card-bg);
      overflow: hidden;
      flex-shrink: 0;
    }}
    .tree-summary {{
      list-style: none;
      display: flex;
      align-items: center;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 6px;
      padding: 10px 14px;
      cursor: pointer;
      background: var(--header-bg);
      user-select: none;
      min-width: 0;
    }}
    .tree-summary::-webkit-details-marker {{ display: none; }}
    .summary-left {{
      display: flex;
      align-items: center;
      gap: 8px;
      min-width: 0;
      flex-wrap: wrap;
    }}
    .chevron {{
      display: inline-block;
      transition: transform 180ms ease;
      color: var(--text-muted);
    }}
    details:not([open]) .chevron {{ transform: rotate(-90deg); }}
    .reason-title {{
      font-size: 13px;
      font-weight: 600;
      color: var(--text-primary);
    }}
    .count-pill {{
      font-size: 11px;
      font-weight: 600;
      padding: 1px 7px;
      border-radius: 999px;
      background: var(--count-bg);
      color: var(--count-text);
      border: 1px solid var(--count-border);
    }}
    .host-tag {{
      font-size: 11px;
      color: var(--text-muted);
      font-family: monospace;
    }}
    .tree-leaves {{ border-top: 1px solid var(--border); }}
    .tree-leaf {{
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 8px 12px;
      padding: 9px 14px 9px 22px;
      border-bottom: 1px solid var(--leaf-border);
      transition: background 140ms ease;
      min-width: 0;
    }}
    .tree-leaf:last-child {{ border-bottom: none; }}
    .tree-leaf:hover {{ background: var(--leaf-hover); }}
    .leaf-left {{
      display: flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
      flex-wrap: wrap;
      min-width: 0;
    }}
    .dot {{
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--dot-color);
      flex-shrink: 0;
    }}
    .acc-id {{
      font-family: monospace;
      font-size: 12.5px;
      font-weight: 600;
      color: var(--text-primary);
    }}
    .badge {{
      font-size: 11px;
      font-weight: 500;
      padding: 2px 6px;
      border-radius: 6px;
      background: var(--badge-bg);
      color: var(--badge-text);
      border: 1px solid var(--badge-border);
    }}
    .leaf-detail {{
      font-size: 12px;
      line-height: 1.45;
      color: var(--text-muted);
      flex: 1 1 240px;
      min-width: 0;
      white-space: normal;
      overflow-wrap: anywhere;
      word-break: break-word;
      text-align: left;
    }}
    @media (max-width: 560px) {{
      .card-header {{ padding: 10px 12px; }}
      .tree-wrap {{ padding: 10px; }}
      .tree-summary {{ padding: 9px 12px; }}
      .tree-leaf {{
        flex-direction: column;
        align-items: flex-start;
        gap: 4px;
        padding: 9px 12px;
      }}
      .leaf-detail {{
        flex: none;
        width: 100%;
      }}
    }}
  </style>
</head>
<body>
  <div class="card">
    <div class="card-header">
      <div class="header-title">
        <span class="pulse-dot"></span>
        <span>Failed Accessions Tree ({len(failures)} failed)</span>
      </div>
      <button type="button" class="copy-btn" onclick="copyFailed(this)">Copy Failed IDs</button>
    </div>
    <div class="tree-wrap">
      {''.join(groups_html)}
    </div>
  </div>
  <script>
    const FAILED_IDS_TEXT = {failed_ids_json};

    function parseRgbColor(colorStr) {{
      if (!colorStr || colorStr === "transparent") return null;
      const m = colorStr.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
      if (!m) return null;
      const alpha = m[4] !== undefined ? parseFloat(m[4]) : 1;
      if (alpha <= 0) return null;
      return [parseInt(m[1], 10), parseInt(m[2], 10), parseInt(m[3], 10)];
    }}

    function isDarkBackground(el, win) {{
      if (!el || !win) return null;
      const style = win.getComputedStyle(el);
      const rgb = parseRgbColor(style.backgroundColor);
      if (rgb) {{
        const lum = 0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2];
        return lum < 128;
      }}
      if (style.colorScheme === "dark") return true;
      if (style.colorScheme === "light") return false;
      return null;
    }}

    function detectDarkMode() {{
      try {{
        const pWin = window.parent;
        const pDoc = pWin && pWin.document;
        if (pDoc) {{
          const targets = [
            pDoc.querySelector(".stApp"),
            pDoc.querySelector('[data-testid="stAppViewContainer"]'),
            pDoc.querySelector('[data-testid="stHeader"]'),
            pDoc.body,
          ];
          for (const el of targets) {{
            const dark = isDarkBackground(el, pWin);
            if (dark !== null) return dark;
          }}
        }}
      }} catch (_) {{}}

      try {{
        const raw = window.localStorage.getItem("stActiveTheme-/-v1");
        if (raw) {{
          const parsed = JSON.parse(raw);
          const name = (parsed && parsed.name) || "";
          if (name === "Dark") return true;
          if (name === "Light" || name === "Custom Theme") {{
            return parsed.base === "dark";
          }}
        }}
      }} catch (_) {{}}

      try {{
        if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {{
          return true;
        }}
      }} catch (_) {{}}

      return false;
    }}

    function syncTheme() {{
      const isDark = detectDarkMode();
      document.documentElement.setAttribute("data-theme", isDark ? "dark" : "light");
    }}

    syncTheme();

    try {{
      const pDoc = window.parent && window.parent.document;
      if (pDoc && pDoc.body) {{
        const bodyObserver = new MutationObserver(syncTheme);
        bodyObserver.observe(pDoc.body, {{
          attributes: true,
          subtree: true,
          attributeFilter: ["class", "style"],
        }});
      }}
      if (pDoc && pDoc.head) {{
        const headObserver = new MutationObserver(syncTheme);
        headObserver.observe(pDoc.head, {{
          childList: true,
          subtree: true,
          characterData: true,
        }});
      }}
    }} catch (_) {{}}

    try {{
      window.addEventListener("storage", syncTheme);
    }} catch (_) {{}}

    try {{
      if (window.matchMedia) {{
        window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", syncTheme);
      }}
    }} catch (_) {{}}

    function showCopyFeedback(btn, label) {{
      if (!btn.dataset.origLabel) {{
        btn.dataset.origLabel = btn.textContent;
      }}
      if (btn._copyTimer) {{
        clearTimeout(btn._copyTimer);
      }}
      btn.textContent = label;
      btn._copyTimer = setTimeout(() => {{
        btn.textContent = btn.dataset.origLabel;
        btn._copyTimer = null;
      }}, 1400);
    }}

    function fallbackCopy(text) {{
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.top = "-9999px";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, text.length);
      let ok = false;
      try {{
        ok = document.execCommand("copy");
      }} catch (_) {{
        ok = false;
      }}
      document.body.removeChild(ta);
      return ok;
    }}

    function copyFailed(btn) {{
      if (navigator.clipboard && window.isSecureContext) {{
        navigator.clipboard.writeText(FAILED_IDS_TEXT).then(
          () => showCopyFeedback(btn, "Copied!"),
          () => {{
            const ok = fallbackCopy(FAILED_IDS_TEXT);
            showCopyFeedback(btn, ok ? "Copied!" : "Copy failed");
          }}
        );
        return;
      }}
      const ok = fallbackCopy(FAILED_IDS_TEXT);
      showCopyFeedback(btn, ok ? "Copied!" : "Copy failed");
    }}
  </script>
</body>
</html>
"""


def render_failure_tree(failures: list[dict]) -> None:
    """Render an interactive, styled HTML/CSS/JS tree for failed UniProt fetches."""
    if not failures:
        return

    grouped_count = len({item["Reason"] for item in failures})
    detail_height = sum(
        80 if len(str(it.get("Details", ""))) > 80 else 54 for it in failures
    )
    height = min(540, max(220, 110 + grouped_count * 56 + detail_height))
    component_html = build_failure_tree_html(failures)
    components.html(component_html, height=height, scrolling=True)


def _render_token_feedback(valid_ids: list[str], ignored_count: int) -> None:
    """Display parsed accession count or guidance when only non-accession tokens exist."""
    token_word = "token" if ignored_count == 1 else "tokens"
    if valid_ids:
        suffix = (
            f" ({ignored_count} non-accession {token_word} ignored)."
            if ignored_count
            else "."
        )
        st.info(f"Found **{len(valid_ids)}** unique UniProt ID(s){suffix}")
    elif ignored_count > 0:
        st.warning(
            f"No valid UniProt accession IDs found ({ignored_count} non-accession {token_word} ignored). "
            "Enter valid UniProt accessions such as `P04637`, `P38398`, or `A0A1B0GTW7`."
        )


def _run_fetch(valid_ids: list[str], source_label: str) -> None:
    """Fetch all validated UniProt IDs and persist results into session_state."""
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    rows: list[dict] = []
    entries: list[dict] = []
    failures: list[dict] = []

    progress = st.progress(0, text="Starting fetch...")
    for i, acc in enumerate(valid_ids, 1):
        progress.progress(
            i / len(valid_ids), text=f"Fetching {acc} ({i}/{len(valid_ids)})..."
        )
        status, payload, _ = fetch_entry(session, acc, retries=3, timeout=30)
        if status == "ok":
            rows.append(parse_entry(payload, acc))
            entries.append(payload)
        else:
            failures.append({"ID": acc, "Reason": status, "Details": str(payload)})
        if i < len(valid_ids):
            time.sleep(0.2)
    progress.empty()

    fasta_text = ""
    csv_text = ""
    zip_bytes = b""
    if rows:
        df = pd.DataFrame(rows, columns=CSV_COLUMNS)
        fasta_text = "".join(entry_to_fasta(e) for e in entries)
        csv_text = df.to_csv(index=False)

        zip_buf = io.BytesIO()
        with zipfile.ZipFile(zip_buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("proteins.fasta", fasta_text)
            zf.writestr("metadata.csv", csv_text)
        zip_bytes = zip_buf.getvalue()

    st.session_state["fetch_results"] = {
        "rows": rows,
        "fasta_text": fasta_text,
        "csv_text": csv_text,
        "zip_bytes": zip_bytes,
        "failures": failures,
        "source_label": source_label,
    }


tab_paste, tab_upload = st.tabs(["Paste IDs", "Upload File (.txt / .csv)"])

pending_fetch: tuple[list[str], str] | None = None

with tab_paste:
    pasted = st.text_area(
        "UniProt Accession IDs (one per line, or separated by spaces/commas)",
        placeholder="P04637\nP38398\nQ9Y261",
        height=160,
        key="paste_input",
    )
    paste_raw_tokens: list[str] = []
    if pasted.strip():
        for line in pasted.splitlines():
            line = line.split("#", 1)[0]
            paste_raw_tokens.extend(line.replace(",", " ").split())

    paste_valid_ids, _, paste_ignored = parse_tokens(paste_raw_tokens)
    _render_token_feedback(paste_valid_ids, paste_ignored)

    if st.button(
        "Fetch Proteins",
        type="primary",
        disabled=not paste_valid_ids,
        key="fetch_paste",
    ):
        pending_fetch = (paste_valid_ids, "Paste IDs")

with tab_upload:
    uploaded = st.file_uploader(
        "Choose a .txt or .csv file", type=["txt", "csv"], key="upload_file"
    )
    upload_raw_tokens: list[str] = []
    if uploaded is not None:
        text = uploaded.getvalue().decode("utf-8-sig", errors="replace")
        if uploaded.name.lower().endswith(".csv"):
            for row in csv.reader(io.StringIO(text)):
                upload_raw_tokens.extend(cell.strip() for cell in row)
        else:
            for line in text.splitlines():
                line = line.split("#", 1)[0]
                upload_raw_tokens.extend(line.split())

    upload_valid_ids, _, upload_ignored = parse_tokens(upload_raw_tokens)
    _render_token_feedback(upload_valid_ids, upload_ignored)

    if st.button(
        "Fetch Proteins",
        type="primary",
        disabled=not upload_valid_ids,
        key="fetch_upload",
    ):
        pending_fetch = (
            upload_valid_ids,
            uploaded.name if uploaded is not None else "Upload File",
        )

if pending_fetch is not None:
    _run_fetch(*pending_fetch)

results = st.session_state.get("fetch_results")
if results:
    rows = results["rows"]
    failures = results["failures"]

    meta_col, clear_col = st.columns([4, 1])
    meta_col.caption(f"Showing results from: {results['source_label']}")
    if clear_col.button("Clear results", key="clear_results", use_container_width=True):
        st.session_state.pop("fetch_results", None)
        st.rerun()

    if rows and failures:
        st.success(f"Fetched **{len(rows)}** protein(s) successfully.")
        st.warning(
            f"**{len(failures)}** accession(s) failed to fetch — see Failed Accessions Tree below."
        )
    elif rows:
        st.success(f"Fetched **{len(rows)}** protein(s) successfully.")
    elif failures:
        st.warning(
            f"All **{len(failures)}** requested ID(s) failed to fetch. See details below."
        )

    if rows:
        df = pd.DataFrame(rows, columns=CSV_COLUMNS)
        col1, col2, col3 = st.columns(3)
        col1.download_button(
            "Download proteins.fasta",
            results["fasta_text"],
            file_name="proteins.fasta",
            mime="text/plain",
            use_container_width=True,
        )
        col2.download_button(
            "Download metadata.csv",
            results["csv_text"],
            file_name="metadata.csv",
            mime="text/csv",
            use_container_width=True,
        )
        col3.download_button(
            "Download All (.zip)",
            results["zip_bytes"],
            file_name="uniprot_results.zip",
            mime="application/zip",
            use_container_width=True,
        )

        st.dataframe(df, use_container_width=True)

    if failures:
        render_failure_tree(failures)
