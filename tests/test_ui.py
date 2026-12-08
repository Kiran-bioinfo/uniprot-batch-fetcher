"""Automated UI, AppTest, and live Playwright Chrome tests for app.py.

Covers:
1. Pure unit tests for ``build_failure_tree_html`` and ``render_failure_tree``.
2. Offline Streamlit ``AppTest`` checks (Streamlit 1.45.1-supported APIs only).
3. Live Playwright Chrome end-to-end checks against a deterministic local mock
   UniProt HTTP server across Custom Theme, Light, and Dark modes at desktop
   (1440x900) and mobile (375x812) viewports.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
APP_PATH = REPO_ROOT / "app.py"

SAMPLE_P04637 = {
    "primaryAccession": "P04637",
    "uniProtkbId": "P53_HUMAN",
    "entryType": "UniProtKB reviewed (Swiss-Prot)",
    "organism": {
        "scientificName": "Homo sapiens",
        "taxonId": 9606,
        "lineage": ["Eukaryota", "Metazoa"],
    },
    "genes": [{"geneName": {"value": "TP53"}, "synonyms": [{"value": "P53"}]}],
    "proteinDescription": {
        "recommendedName": {"fullName": {"value": "Cellular tumor antigen p53"}}
    },
    "proteinExistence": "1: Evidence at protein level",
    "entryAudit": {
        "firstPublicDate": "1987-08-13",
        "lastAnnotationUpdateDate": "2026-11-04",
        "entryVersion": 316,
        "sequenceVersion": 4,
    },
    "comments": [
        {
            "commentType": "FUNCTION",
            "texts": [{"value": "Acts as a tumor suppressor in many tumor types."}],
        }
    ],
    "sequence": {"length": 393, "value": "MEEPQSDPSV" * 12},
    "secondaryAccessions": ["Q15086"],
}

SAMPLE_P00533 = {
    "primaryAccession": "P00533",
    "uniProtkbId": "EGFR_HUMAN",
    "entryType": "UniProtKB reviewed (Swiss-Prot)",
    "organism": {
        "scientificName": "Homo sapiens",
        "taxonId": 9606,
        "lineage": ["Eukaryota", "Metazoa"],
    },
    "genes": [{"geneName": {"value": "EGFR"}}],
    "proteinDescription": {
        "recommendedName": {"fullName": {"value": "Epidermal growth factor receptor"}}
    },
    "proteinExistence": "1: Evidence at protein level",
    "entryAudit": {
        "firstPublicDate": "1987-08-13",
        "lastAnnotationUpdateDate": "2026-11-04",
        "entryVersion": 290,
        "sequenceVersion": 2,
    },
    "comments": [
        {
            "commentType": "FUNCTION",
            "texts": [{"value": "Receptor tyrosine kinase binding ligands of the EGF family."}],
        }
    ],
    "sequence": {"length": 1210, "value": "MRPSGTAGAA" * 15},
    "secondaryAccessions": [],
}

LONG_NOT_FOUND_DETAIL = (
    "Resource not found for accession Q00000 in UniProtKB primary or secondary "
    "accession index after canonical lookup across reviewed Swiss-Prot and "
    "unreviewed TrEMBL partitions; verify accession formatting or archive history."
)


def _import_app_module():
    """Import app.py with noisy bare-mode Streamlit logger silenced."""
    for logger_name in (
        "streamlit",
        "streamlit.runtime.scriptrunner_utils.script_run_context",
        "streamlit.runtime.state.session_state_proxy",
    ):
        logging.getLogger(logger_name).setLevel(logging.ERROR)
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    import app  # noqa: E402

    return app


# --------------------------------------------------------------------------- #
#  1. Pure unit tests for build_failure_tree_html / render_failure_tree       #
# --------------------------------------------------------------------------- #
def test_build_failure_tree_html_empty():
    app = _import_app_module()
    assert app.build_failure_tree_html([]) == ""


def test_render_failure_tree_empty_skips_components(monkeypatch):
    app = _import_app_module()
    called = []
    monkeypatch.setattr(app.components, "html", lambda *a, **kw: called.append((a, kw)))
    app.render_failure_tree([])
    assert called == []


def test_build_failure_tree_html_grouping_escaping_and_structure():
    app = _import_app_module()
    failures = [
        {
            "ID": 'P04637"</script><script>alert(1)</script>',
            "Reason": "not_found",
            "Details": "Missing & <broken> entry " + ("x" * 180),
        },
        {
            "ID": "O00000",
            "Reason": "not_found",
            "Details": "Resource not found",
        },
        {
            "ID": "B0B000",
            "Reason": "http_error",
            "Details": "HTTP 500: Internal server error",
        },
    ]
    doc = app.build_failure_tree_html(failures)

    assert "Failed Accessions Tree (3 failed)" in doc
    assert doc.count('<details class="tree-group" open>') == 2
    assert "not_found" in doc
    assert "http_error" in doc
    assert '<span class="count-pill">2</span>' in doc
    assert '<span class="count-pill">1</span>' in doc

    # HTML markup escaping
    assert "<script>alert(1)</script>" not in doc
    assert "&lt;broken&gt;" in doc

    # JS payload uses json.dumps + </script> breakout prevention (<\/)
    raw_ids = "\n".join(item["ID"] for item in failures)
    expected_js_payload = json.dumps(raw_ids).replace("</", r"<\/")
    assert expected_js_payload in doc
    # Only the genuine closing </script> tag at the end of the component is allowed
    assert doc.lower().count("</script>") == 1


def test_build_failure_tree_html_theme_layout_and_copy_fallback():
    app = _import_app_module()
    doc = app.build_failure_tree_html(
        [{"ID": "O00000", "Reason": "not_found", "Details": LONG_NOT_FOUND_DETAIL}]
    )
    compact = re.sub(r"\s+", " ", doc)

    # Bounded iframe height & internal scroll so bottom border is never sliced
    assert re.search(r"html,\s*body\s*\{[^}]*height:\s*100%", compact)
    assert "overflow-y: auto" in doc

    # Wrapping rules for long details & mobile header/summary
    assert "overflow-wrap: anywhere" in doc
    assert "flex-wrap: wrap" in doc
    assert "text-overflow: ellipsis" not in doc

    # Adaptive theme CSS & safe parent/localStorage observer
    assert 'data-theme="dark"' in doc
    assert "try {" in doc and "catch" in doc
    assert "MutationObserver" in doc
    assert "subtree: true" in doc

    # Clipboard fallback & double-click label protection
    assert "navigator.clipboard" in doc
    assert 'execCommand("copy")' in doc or "execCommand('copy')" in doc
    assert "origLabel" in doc or "clearTimeout" in doc


# --------------------------------------------------------------------------- #
#  2. Offline Streamlit AppTest checks (Streamlit 1.45.1 APIs only)           #
# --------------------------------------------------------------------------- #
def _get_paste_fetch_button(at):
    for btn in at.button:
        if btn.key == "fetch_paste":
            return btn
    return at.tabs[0].button[0]


def _get_upload_fetch_button(at):
    for btn in at.button:
        if btn.key == "fetch_upload":
            return btn
    return at.tabs[1].button[0]


def test_apptest_initial_disabled_state():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    assert not at.exception
    assert len(at.tabs) == 2
    assert _get_paste_fetch_button(at).disabled is True
    assert _get_upload_fetch_button(at).disabled is True
    assert len(at.info) == 0
    assert len(at.warning) == 0
    assert len(at.success) == 0
    assert len(at.dataframe) == 0


def test_apptest_invalid_only_input_and_pluralization():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP_PATH), default_timeout=15).run()

    # Invalid-only tokens -> warning + disabled button
    at.tabs[0].text_area[0].set_value("TP53\nP0463X").run()
    assert not at.exception
    assert _get_paste_fetch_button(at).disabled is True
    assert len(at.info) == 0
    assert len(at.warning) >= 1
    assert "ignored" in at.warning[0].value.lower()

    # Singular ignored token text
    at.tabs[0].text_area[0].set_value("P04637 TP53").run()
    assert _get_paste_fetch_button(at).disabled is False
    assert len(at.info) == 1
    assert "1 non-accession token ignored" in at.info[0].value
    assert "1 non-accession tokens" not in at.info[0].value

    # Plural ignored token text
    at.tabs[0].text_area[0].set_value("P04637 TP53 BRCA1").run()
    assert "2 non-accession tokens ignored" in at.info[0].value


def test_apptest_mocked_partial_fetch_and_rerun_persistence(monkeypatch):
    from streamlit.testing.v1 import AppTest

    def fake_fetch_entry(session, acc, retries, timeout):
        meta = {"release": "2026_04", "release_date": "2026-04-01"}
        if acc == "P04637":
            return "ok", SAMPLE_P04637, meta
        return "not_found", "Resource not found", meta

    monkeypatch.setattr("fetch_uniprot.fetch_entry", fake_fetch_entry)
    monkeypatch.setattr("time.sleep", lambda _sec: None)

    at = AppTest.from_file(str(APP_PATH), default_timeout=15).run()
    at.tabs[0].text_area[0].set_value("P04637\nO00000").run()
    assert _get_paste_fetch_button(at).disabled is False

    _get_paste_fetch_button(at).click().run()
    assert not at.exception

    assert "fetch_results" in at.session_state
    res = at.session_state["fetch_results"]
    assert res["source_label"] == "Paste IDs"
    assert len(res["rows"]) == 1
    assert res["rows"][0]["accession"] == "P04637"
    assert len(res["failures"]) == 1
    assert res["failures"][0]["ID"] == "O00000"
    assert ">sp|P04637|" in res["fasta_text"]
    assert "P04637" in res["csv_text"]
    assert isinstance(res["zip_bytes"], (bytes, bytearray)) and len(res["zip_bytes"]) > 0

    assert len(at.success) == 1 and "1" in at.success[0].value
    assert len(at.warning) >= 1 and "1" in at.warning[0].value
    assert any("Paste IDs" in cap.value for cap in at.caption)
    assert len(at.dataframe) == 1
    assert len(at.dataframe[0].value) == 1

    # Subsequent rerun (e.g. theme change or download interaction) preserves results
    at.run()
    assert not at.exception
    assert "fetch_results" in at.session_state
    assert len(at.dataframe) == 1
    assert len(at.dataframe[0].value) == 1
    assert len(at.success) == 1
    assert len(at.warning) >= 1
    assert any("Paste IDs" in cap.value for cap in at.caption)


# --------------------------------------------------------------------------- #
#  3. Live Playwright Chrome tests against local mock UniProt server          #
# --------------------------------------------------------------------------- #
class _MockUniProtHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        path = self.path.split("?", 1)[0]
        acc = path.rsplit("/", 1)[-1].removesuffix(".json").upper()

        if acc == "P04637":
            body = json.dumps(SAMPLE_P04637).encode("utf-8")
            self._send(200, body, extra_headers={"X-UniProt-Release": "2026_04"})
        elif acc == "P00533":
            # Tiny delay so st.progress renders visibly long enough for DOM checks
            time.sleep(0.15)
            body = json.dumps(SAMPLE_P00533).encode("utf-8")
            self._send(200, body, extra_headers={"X-UniProt-Release": "2026_04"})
        elif acc == "O00000":
            self._send(404, json.dumps({"messages": ["Resource not found"]}).encode("utf-8"))
        elif acc == "Q00000":
            self._send(404, json.dumps({"messages": [LONG_NOT_FOUND_DETAIL]}).encode("utf-8"))
        elif acc == "A0A000":
            self._send(
                400,
                json.dumps({"messages": ["The 'accession' value has invalid format"]}).encode("utf-8"),
            )
        elif acc == "B0B000":
            self._send(
                500,
                json.dumps({"messages": ["Internal server error"]}).encode("utf-8"),
                extra_headers={"Retry-After": "0"},
            )
        else:
            self._send(404, json.dumps({"messages": ["Unknown test accession"]}).encode("utf-8"))

    def _send(self, code: int, body: bytes, extra_headers: dict[str, str] | None = None):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture(scope="module")
def mock_uniprot_base_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockUniProtHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://localhost:{port}/uniprotkb/"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def streamlit_server_url(mock_uniprot_base_url: str):
    port = _free_port()
    env = os.environ.copy()
    for proxy_var in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
    ):
        env.pop(proxy_var, None)
    env["NO_PROXY"] = "127.0.0.1,localhost"
    env["no_proxy"] = "127.0.0.1,localhost"

    runner = (
        "import sys, fetch_uniprot; "
        "from streamlit.web import cli as stcli; "
        "fetch_uniprot.BASE_URL = sys.argv[1]; "
        "sys.argv = ['streamlit', 'run', sys.argv[2], "
        "'--server.port', sys.argv[3], "
        "'--server.address', '127.0.0.1', "
        "'--server.headless', 'true', "
        "'--browser.gatherUsageStats', 'false']; "
        "sys.exit(stcli.main())"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", runner, mock_uniprot_base_url, str(APP_PATH), str(port)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )

    base_url = f"http://localhost:{port}"
    health_url = f"{base_url}/_stcore/health"
    deadline = time.monotonic() + 30.0
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            output = proc.stdout.read() if proc.stdout else ""
            pytest.fail(f"Streamlit server exited early ({proc.returncode}): {output}")
        try:
            resp = requests.get(
                health_url,
                proxies={"http": None, "https": None},
                timeout=1.5,
            )
            if resp.status_code == 200:
                ready = True
                break
        except requests.RequestException:
            pass
        time.sleep(0.25)

    if not ready:
        proc.terminate()
        proc.wait(timeout=5)
        pytest.fail("Timed out waiting for Streamlit health endpoint.")

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


@pytest.fixture(scope="module")
def chrome_browser():
    playwright_sync = pytest.importorskip("playwright.sync_api")
    with playwright_sync.sync_playwright() as p:
        try:
            browser = p.chromium.launch(channel="chrome", headless=True)
        except Exception as exc:
            pytest.skip(f"Playwright Chrome unavailable: {exc}")
        try:
            yield browser
        finally:
            browser.close()


_CONTRAST_JS = """
(() => {
  function parseColor(str) {
    if (!str || str === 'transparent') return [0, 0, 0, 0];
    const m = str.match(/rgba?\\(([^)]+)\\)/i);
    if (!m) return [0, 0, 0, 0];
    const parts = m[1].split(',').map(s => parseFloat(s.trim()));
    return [parts[0], parts[1], parts[2], parts.length > 3 ? parts[3] : 1];
  }
  function blend(fg, bg) {
    const a = fg[3];
    return [
      fg[0] * a + bg[0] * (1 - a),
      fg[1] * a + bg[1] * (1 - a),
      fg[2] * a + bg[2] * (1 - a),
      1,
    ];
  }
  function effectiveBg(el) {
    const layers = [];
    let cur = el;
    while (cur) {
      const c = parseColor(getComputedStyle(cur).backgroundColor);
      if (c[3] > 0) layers.push(c);
      cur = cur.parentElement;
    }
    const rootDark = (getComputedStyle(document.documentElement).colorScheme || '').includes('dark');
    let bg = rootDark ? [14, 17, 23, 1] : [255, 255, 255, 1];
    for (let i = layers.length - 1; i >= 0; i--) {
      bg = blend(layers[i], bg);
    }
    return bg;
  }
  function relLum(rgb) {
    const srgb = rgb.slice(0, 3).map(v => {
      const c = v / 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * srgb[0] + 0.7152 * srgb[1] + 0.0722 * srgb[2];
  }
  function contrast(fg, bg) {
    const l1 = relLum(fg);
    const l2 = relLum(bg);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  function checkEl(el, pseudo) {
    if (!el) return null;
    const style = pseudo ? getComputedStyle(el, pseudo) : getComputedStyle(el);
    const bg = effectiveBg(el);
    let fg = parseColor(style.color);
    if (fg[3] < 1) fg = blend(fg, bg);
    return {
      ratio: Number(contrast(fg, bg).toFixed(2)),
      fg: fg.slice(0, 3).map(Math.round),
      bg: bg.slice(0, 3).map(Math.round),
      opacity: parseFloat(getComputedStyle(el).opacity),
      text: (el.innerText || el.textContent || '').trim().slice(0, 40),
    };
  }
  window.__uiAudit = { parseColor, blend, effectiveBg, contrast, checkEl };
})()
"""


def _switch_theme(page, theme_name: str) -> None:
    page.locator('[data-testid="stMainMenu"] button').click()
    page.get_by_text("Settings", exact=True).first.click()
    dialog = page.locator('[role="dialog"]')
    dialog.wait_for(state="visible", timeout=5000)
    dialog.locator('[data-baseweb="select"]').click()
    page.locator('[role="option"]', has_text=theme_name).first.click()
    close_btn = dialog.locator('button[aria-label="Close"]')
    if close_btn.count():
        close_btn.first.click()
    else:
        page.keyboard.press("Escape")
    dialog.wait_for(state="hidden", timeout=5000)
    page.wait_for_timeout(350)


def _assert_no_horizontal_overflow(page, context_label: str) -> None:
    overflow = page.evaluate(
        "() => ({sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth})"
    )
    assert overflow["sw"] <= overflow["cw"], (
        f"Horizontal overflow on page ({context_label}): "
        f"scrollWidth={overflow['sw']} > clientWidth={overflow['cw']}"
    )


def _audit_page_contrasts(page, theme_name: str, state_label: str) -> None:
    page.evaluate(_CONTRAST_JS)
    results = page.evaluate(
        """() => {
          const A = window.__uiAudit;
          const out = {};
          const vis = sel => Array.from(document.querySelectorAll(sel)).filter(el => {
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
          });

          out.headerH1 = A.checkEl(document.querySelector('.app-header h1'));
          out.headerSub = A.checkEl(document.querySelector('.app-header p'));
          out.headerCode = vis('.app-header code').map(el => A.checkEl(el));
          out.headerBtns = vis('[data-testid="stHeader"] button').map(el => A.checkEl(el));
          out.tabs = vis('[data-baseweb="tab"]').map(el => ({
            selected: el.getAttribute('aria-selected'),
            ...A.checkEl(el),
          }));

          out.textAreaLabels = vis('.stTextArea label').map(el => A.checkEl(el));
          out.textAreaInputs = vis('.stTextArea textarea').map(el => A.checkEl(el));
          out.textAreaPlaceholders = vis('.stTextArea textarea').map(el => A.checkEl(el, '::placeholder'));

          out.primaryBtns = vis('button[kind="primary"]').map(el => ({
            disabled: el.disabled,
            cursor: getComputedStyle(el).cursor,
            ...A.checkEl(el),
          }));

          out.uploaderLabels = vis('[data-testid="stFileUploader"] label').map(el => A.checkEl(el));
          out.uploaderDropzone = vis('[data-testid="stFileUploaderDropzone"]').map(el => A.checkEl(el));
          out.uploaderBrowseBtn = vis('[data-testid="stFileUploaderDropzone"] button').map(el => A.checkEl(el));
          out.uploaderInstructions = vis('[data-testid="stFileUploaderDropzoneInstructions"] small, [data-testid="stFileUploaderDropzoneInstructions"] span')
            .filter(el => (el.innerText || '').trim().length > 0)
            .map(el => A.checkEl(el));
          out.uploaderChips = vis('[data-testid="stFileUploaderFile"]').map(el => A.checkEl(el));

          out.alerts = vis('[role="alert"]').map(el => A.checkEl(el));
          out.downloadBtns = vis('[data-testid="stDownloadButton"] button').map(el => A.checkEl(el));
          return out;
        }"""
    )

    tag = f"{theme_name} / {state_label}"
    assert results["headerH1"] and results["headerH1"]["ratio"] >= 4.5, (tag, results["headerH1"])
    assert results["headerSub"] and results["headerSub"]["ratio"] >= 4.5, (tag, results["headerSub"])
    for chip in results["headerCode"]:
        assert chip["ratio"] >= 4.5, (tag, "headerCode", chip)
    for hbtn in results["headerBtns"]:
        assert hbtn["ratio"] >= 3.0, (tag, "headerBtn", hbtn)

    assert len(results["tabs"]) == 2, (tag, results["tabs"])
    for tab in results["tabs"]:
        assert tab["ratio"] >= 4.5, (tag, "tab", tab)

    for lbl in results["textAreaLabels"]:
        assert lbl["ratio"] >= 4.5, (tag, "textAreaLabel", lbl)
    for ta in results["textAreaInputs"]:
        assert ta["ratio"] >= 4.5, (tag, "textAreaInput", ta)
    for ph in results["textAreaPlaceholders"]:
        assert ph["ratio"] >= 3.0, (tag, "textAreaPlaceholder", ph)

    for btn in results["primaryBtns"]:
        if btn["disabled"]:
            assert btn["opacity"] < 0.8 or btn["ratio"] >= 2.0, (tag, "disabledBtn", btn)
        else:
            assert btn["ratio"] >= 4.5, (tag, "enabledBtn", btn)

    for lbl in results["uploaderLabels"]:
        assert lbl["ratio"] >= 4.5, (tag, "uploaderLabel", lbl)
    for dz in results["uploaderDropzone"]:
        assert dz["ratio"] >= 4.5, (tag, "uploaderDropzone", dz)
    for bbtn in results["uploaderBrowseBtn"]:
        assert bbtn["ratio"] >= 4.5, (tag, "uploaderBrowseBtn", bbtn)
    for instr in results["uploaderInstructions"]:
        assert instr["ratio"] >= 4.5, (tag, "uploaderInstructions", instr)
    for uchip in results["uploaderChips"]:
        assert uchip["ratio"] >= 4.5, (tag, "uploaderChip", uchip)

    for alert in results["alerts"]:
        assert alert["ratio"] >= 4.5, (tag, "alert", alert)
    for dbtn in results["downloadBtns"]:
        assert dbtn["ratio"] >= 4.5, (tag, "downloadBtn", dbtn)


def _audit_failure_tree_iframe(page, theme_name: str, viewport_label: str) -> None:
    iframe_handle = page.locator("iframe").first.element_handle()
    assert iframe_handle is not None, "Expected failure tree iframe to be rendered"
    frame = iframe_handle.content_frame()
    assert frame is not None

    frame.wait_for_selector(".card", state="visible", timeout=5000)
    frame.evaluate(_CONTRAST_JS)
    report = frame.evaluate(
        """() => {
          const A = window.__uiAudit;
          const card = document.querySelector('.card');
          const cardRect = card.getBoundingClientRect();
          const sw = document.documentElement.scrollWidth;
          const cw = document.documentElement.clientWidth;
          const dataTheme = document.documentElement.getAttribute('data-theme') || '';
          const cardBg = A.parseColor(getComputedStyle(card).backgroundColor);

          const checks = {};
          const sels = [
            '.header-title', '.copy-btn', '.reason-title', '.count-pill',
            '.host-tag', '.acc-id', '.badge', '.leaf-detail'
          ];
          for (const sel of sels) {
            checks[sel] = Array.from(document.querySelectorAll(sel)).map(el => A.checkEl(el));
          }
          const detailText = Array.from(document.querySelectorAll('.leaf-detail'))
            .map(el => el.textContent.trim());
          return {
            sw, cw,
            cardBottom: cardRect.bottom,
            innerHeight: window.innerHeight,
            dataTheme,
            cardBg,
            checks,
            detailText,
          };
        }"""
    )

    tag = f"{theme_name} / {viewport_label}"
    assert report["sw"] <= report["cw"], f"Iframe horizontal overflow ({tag}): {report['sw']} > {report['cw']}"
    assert report["cardBottom"] <= report["innerHeight"] + 1, (
        f"Failure tree card bottom sliced ({tag}): {report['cardBottom']} > {report['innerHeight']}"
    )

    if theme_name == "Dark":
        assert report["dataTheme"] == "dark", (tag, report["dataTheme"])
        assert report["cardBg"][0] < 60 and report["cardBg"][1] < 60, (tag, report["cardBg"])
    else:
        assert report["dataTheme"] != "dark", (tag, report["dataTheme"])
        assert report["cardBg"][0] > 200, (tag, report["cardBg"])

    for sel, items in report["checks"].items():
        assert items, f"Missing elements for {sel} ({tag})"
        for item in items:
            assert item["ratio"] >= 4.5, (tag, sel, item)

    assert any(LONG_NOT_FOUND_DETAIL in txt for txt in report["detailText"]), (
        tag,
        report["detailText"],
    )


def test_playwright_ui_end_to_end(chrome_browser, streamlit_server_url: str):
    context = chrome_browser.new_context(
        viewport={"width": 1440, "height": 900},
        accept_downloads=True,
    )
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    page = context.new_page()

    page_errors: list[str] = []
    console_errors: list[str] = []
    page.on("pageerror", lambda exc: page_errors.append(str(exc)))
    page.on(
        "console",
        lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
    )

    try:
        page.goto(streamlit_server_url, wait_until="networkidle")
        page.wait_for_selector(".app-header", timeout=15000)

        # 1. Initial empty view across Custom Theme, Light, Dark at desktop & mobile
        for theme in ("Custom Theme", "Light", "Dark"):
            if theme != "Custom Theme":
                _switch_theme(page, theme)
            for vp_name, vp in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 375, "height": 812})):
                page.set_viewport_size(vp)
                page.wait_for_timeout(150)
                _assert_no_horizontal_overflow(page, f"initial {theme} {vp_name}")
                _audit_page_contrasts(page, theme, f"initial-{vp_name}")
                btn = page.locator('button[kind="primary"]:visible').first
                assert btn.is_disabled(), f"Expected primary button initially disabled ({theme} {vp_name})"

        # Reset to desktop + Custom Theme for interactive flows
        page.set_viewport_size({"width": 1440, "height": 900})
        _switch_theme(page, "Custom Theme")

        # 2. Invalid-only input warning on Paste IDs
        textarea = page.locator(".stTextArea textarea").first
        textarea.fill("TP53\nP0463X")
        textarea.press("Control+Enter")
        page.wait_for_selector('[role="alert"]', timeout=5000)
        page.wait_for_timeout(350)
        assert page.locator('button[kind="primary"]:visible').first.is_disabled()
        _audit_page_contrasts(page, "Custom Theme", "invalid-only-warning")

        # 3. Cross-tab isolation: populate Paste IDs with 6 IDs, then switch to Upload tab
        textarea.fill("P04637\nP00533\nO00000\nQ00000\nA0A000\nB0B000")
        textarea.press("Control+Enter")
        page.wait_for_timeout(300)

        page.locator('[data-baseweb="tab"]', has_text="Upload File").click()
        page.wait_for_selector('[data-testid="stFileUploaderDropzone"]', timeout=5000)
        _audit_page_contrasts(page, "Custom Theme", "upload-empty")

        csv_payload = b"gene,uniprot_id\nTP53,P04637\nEGFR,P00533\n"
        page.locator('[data-testid="stFileUploaderDropzone"] input[type="file"]').set_input_files(
            [{"name": "sample_panel.csv", "mimeType": "text/csv", "buffer": csv_payload}]
        )
        page.wait_for_selector('[data-testid="stFileUploaderFile"]', timeout=5000)
        page.wait_for_timeout(300)

        # Upload tab must show ONLY 2 IDs from sample_panel.csv (no bleed from 6 pasted IDs)
        upload_panel = page.locator('[role="tabpanel"]:visible').first
        assert "2" in upload_panel.locator('[data-testid="stAlert"], [role="alert"]').first.inner_text()
        for theme in ("Custom Theme", "Dark", "Light"):
            _switch_theme(page, theme)
            _audit_page_contrasts(page, theme, "upload-populated")
        _switch_theme(page, "Custom Theme")

        upload_panel.locator('button[kind="primary"]').click()
        page.wait_for_selector('[data-testid="stDataFrame"]', timeout=15000)
        assert "sample_panel.csv" in page.locator('[data-testid="stCaptionContainer"]').inner_text()
        assert page.locator("iframe").count() == 0

        # 4. Paste IDs fetch (2 ok + 4 failures across 3 failure groups) + st.progress check
        page.locator('[data-baseweb="tab"]', has_text="Paste IDs").click()
        page.wait_for_timeout(250)
        paste_panel = page.locator('[role="tabpanel"]:visible').first
        paste_panel.locator('button[kind="primary"]').click()

        # Verify st.progress bar contrast while fetching
        progress_el = page.locator('[data-testid="stProgress"] [role="progressbar"]')
        progress_el.wait_for(state="visible", timeout=5000)
        page.evaluate(_CONTRAST_JS)
        prog_contrast = page.evaluate(
            """() => {
              const A = window.__uiAudit;
              const bar = document.querySelector('[data-testid="stProgress"] [role="progressbar"]');
              if (!bar) return null;
              const trackBg = A.effectiveBg(bar);
              const divs = Array.from(bar.querySelectorAll('div'));
              for (const d of divs.reverse()) {
                const fillBg = A.parseColor(getComputedStyle(d).backgroundColor);
                if (fillBg[3] > 0) {
                  const blendedFill = fillBg[3] < 1 ? A.blend(fillBg, trackBg) : fillBg;
                  return Number(A.contrast(blendedFill, trackBg).toFixed(2));
                }
              }
              return null;
            }"""
        )
        if prog_contrast is not None:
            assert prog_contrast >= 3.0, f"Low st.progress contrast: {prog_contrast}"

        page.locator('[data-testid="stCaptionContainer"]').filter(has_text="Paste IDs").wait_for(
            state="visible", timeout=20000
        )
        page.wait_for_selector('[data-testid="stDataFrame"]', timeout=20000)
        page.wait_for_selector("iframe", timeout=10000)

        # Desktop download buttons should have uniform widths
        dl_widths = page.evaluate(
            """() => Array.from(document.querySelectorAll('[data-testid="stDownloadButton"] button'))
                .map(b => Math.round(b.getBoundingClientRect().width))"""
        )
        assert len(dl_widths) == 3
        assert max(dl_widths) - min(dl_widths) <= 4, f"Uneven download button widths: {dl_widths}"

        # 5. Verify results + failure tree across Custom Theme, Light, Dark & both viewports
        for theme in ("Custom Theme", "Light", "Dark"):
            _switch_theme(page, theme)
            for vp_name, vp in (("desktop", {"width": 1440, "height": 900}), ("mobile", {"width": 375, "height": 812})):
                page.set_viewport_size(vp)
                page.wait_for_timeout(200)
                _assert_no_horizontal_overflow(page, f"results {theme} {vp_name}")
                _audit_page_contrasts(page, theme, f"results-{vp_name}")
                _audit_failure_tree_iframe(page, theme, vp_name)

        # 6. Failure tree <details> collapse/expand & Copy Failed IDs (incl. double-click)
        page.set_viewport_size({"width": 1440, "height": 900})
        frame = page.locator("iframe").first.element_handle().content_frame()
        assert frame is not None

        first_group = frame.locator("details.tree-group").first
        assert first_group.get_attribute("open") is not None
        first_group.locator("summary").click()
        assert first_group.get_attribute("open") is None
        first_group.locator("summary").click()
        assert first_group.get_attribute("open") is not None

        copy_btn = frame.locator(".copy-btn")
        assert copy_btn.inner_text().strip() == "Copy Failed IDs"
        copy_btn.click()
        frame.wait_for_function(
            "() => document.querySelector('.copy-btn')?.textContent.trim() === 'Copied!'",
            timeout=3000,
        )
        # Rapid double-click must still restore back to original label
        copy_btn.dblclick()
        frame.wait_for_function(
            "() => document.querySelector('.copy-btn')?.textContent.trim() === 'Copy Failed IDs'",
            timeout=4000,
        )

        # 7. Post-download rerun persistence
        with page.expect_download() as dl_info:
            page.get_by_role("button", name="Download proteins.fasta").click()
        download = dl_info.value
        dl_path = download.path()
        assert dl_path is not None
        fasta_content = Path(dl_path).read_text(encoding="utf-8")
        assert ">sp|P04637|" in fasta_content and ">sp|P00533|" in fasta_content

        page.wait_for_timeout(400)
        assert page.locator('[data-testid="stDataFrame"]').is_visible()
        assert page.locator('[data-testid="stDownloadButton"] button').count() == 3
        assert page.locator("iframe").first.is_visible()

        assert page_errors == [], f"Uncaught page errors: {page_errors}"
        assert console_errors == [], f"JS console errors: {console_errors}"
    finally:
        context.close()
