"""Independent Gate 2 regression & boundary UI tests for uniprot-batch-fetcher.

Reproduces the Custom Theme `st.warning` WCAG AA contrast defect (4.47:1 < 4.5:1)
and verifies boundary inputs, BOM uploads, all-failed runs, CSV/ZIP downloads,
Clear results, and adversarial failure-tree payloads in live Chrome.
"""

from __future__ import annotations

import csv
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
import zipfile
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
    "organism": {"scientificName": "Homo sapiens", "taxonId": 9606, "lineage": ["Eukaryota"]},
    "genes": [{"geneName": {"value": "TP53"}}],
    "proteinDescription": {"recommendedName": {"fullName": {"value": "Cellular tumor antigen p53"}}},
    "proteinExistence": "1: Evidence at protein level",
    "entryAudit": {
        "firstPublicDate": "1987-08-13",
        "lastAnnotationUpdateDate": "2026-11-04",
        "entryVersion": 316,
        "sequenceVersion": 4,
    },
    "comments": [{"commentType": "FUNCTION", "texts": [{"value": "Tumor suppressor."}]}],
    "sequence": {"length": 393, "value": "MEEPQSDPSV" * 12},
    "secondaryAccessions": [],
}

LONG_SPECIAL_ERR = (
    'Long detail (>200 chars): </script><script>window.__xss=1</script> "double" '
    "'single' \\backslash\\path & <tag> " + ("A123456789" * 18)
)


class _RegMockHandler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        acc = self.path.split("?", 1)[0].rsplit("/", 1)[-1].removesuffix(".json").upper()
        if acc == "P04637":
            self._send(200, json.dumps(SAMPLE_P04637).encode("utf-8"))
        elif acc == "P00533":
            time.sleep(0.5)
            self._send(200, json.dumps(SAMPLE_P04637).encode("utf-8"))
        elif acc == "Q00000":
            self._send(404, json.dumps({"messages": [LONG_SPECIAL_ERR]}).encode("utf-8"))
        elif acc == "A0A000":
            self._send(400, json.dumps({"messages": ["Malformed accession 'A0A000'"]}).encode("utf-8"))
        elif acc == "B0B000":
            self._send(
                500,
                json.dumps({"messages": ["Internal server error"]}).encode("utf-8"),
                extra_headers={"Retry-After": "0"},
            )
        else:
            self._send(404, json.dumps({"messages": ["Resource not found"]}).encode("utf-8"))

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
def reg_mock_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RegMockHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://localhost:{server.server_address[1]}/uniprotkb/"
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture(scope="module")
def reg_streamlit_url(reg_mock_url: str):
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
        [sys.executable, "-c", runner, reg_mock_url, str(APP_PATH), str(port)],
        cwd=str(REPO_ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base_url = f"http://localhost:{port}"
    deadline = time.monotonic() + 30.0
    ready = False
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            output = proc.stdout.read() if proc.stdout else ""
            pytest.fail(f"Streamlit exited early ({proc.returncode}): {output}")
        try:
            resp = requests.get(
                f"{base_url}/_stcore/health",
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
def reg_chrome_browser():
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


_CONTRAST_HELPER_JS = """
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
    return [fg[0]*a + bg[0]*(1-a), fg[1]*a + bg[1]*(1-a), fg[2]*a + bg[2]*(1-a), 1];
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
    for (let i = layers.length - 1; i >= 0; i--) bg = blend(layers[i], bg);
    return bg;
  }
  function relLum(rgb) {
    const s = rgb.slice(0, 3).map(v => {
      const c = v / 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * s[0] + 0.7152 * s[1] + 0.0722 * s[2];
  }
  function contrast(fg, bg) {
    const l1 = relLum(fg), l2 = relLum(bg);
    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
  }
  window.__regCheckEl = el => {
    const style = getComputedStyle(el);
    const bg = effectiveBg(el);
    let fg = parseColor(style.color);
    if (fg[3] < 1) fg = blend(fg, bg);
    return {
      ratio: Number(contrast(fg, bg).toFixed(2)),
      fg: fg.slice(0, 3).map(Math.round),
      bg: bg.slice(0, 3).map(Math.round),
      opacity: parseFloat(style.opacity),
      text: (el.innerText || '').trim().slice(0, 60),
    };
  };
})()
"""


def test_regression_boundary_downloads_and_adversarial_tree(reg_chrome_browser, reg_streamlit_url: str):
    """Verify comment-only input, BOM uploads, all-failed run, CSV/ZIP downloads, Clear results, and XSS safety."""
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    import app as app_mod

    # Adversarial IDs + Details with </script>, quotes, backslashes in live Chrome
    adv_failures = [
        {"ID": 'P04637"</script><script>window.__xss=1</script>', "Reason": "not_found", "Details": LONG_SPECIAL_ERR},
        {"ID": r"C:\path\id'\"\\", "Reason": "http_error", "Details": r"HTTP 500 \ ' \" </script>"},
    ]
    adv_html = app_mod.build_failure_tree_html(adv_failures)

    ctx = reg_chrome_browser.new_context(viewport={"width": 1280, "height": 800}, accept_downloads=True)
    ctx.grant_permissions(["clipboard-read", "clipboard-write"])
    try:
        # Standalone adversarial iframe payload check
        adv_page = ctx.new_page()
        adv_page.set_content(adv_html)
        adv_page.wait_for_selector(".card", timeout=5000)
        assert adv_page.evaluate("() => window.__xss || 0") == 0
        assert adv_page.evaluate("() => FAILED_IDS_TEXT") == "\n".join(f["ID"] for f in adv_failures)
        adv_page.locator(".copy-btn").dblclick()
        adv_page.wait_for_function("() => document.querySelector('.copy-btn').textContent.trim() === 'Copied!'", timeout=3000)
        adv_page.wait_for_function("() => document.querySelector('.copy-btn').textContent.trim() === 'Copy Failed IDs'", timeout=3500)
        adv_page.close()

        page = ctx.new_page()
        page.goto(reg_streamlit_url, wait_until="networkidle")
        page.wait_for_selector(".app-header", timeout=15000)

        # Comment-only input keeps button disabled and shows no alert
        ta = page.locator(".stTextArea textarea").first
        ta.fill("# comment line 1\n  # comment line 2\n")
        ta.press("Control+Enter")
        page.wait_for_timeout(350)
        assert page.locator('button[kind="primary"]:visible').first.is_disabled()
        assert page.locator('[role="alert"]').count() == 0

        # BOM UTF-8 .txt upload
        page.locator('[data-baseweb="tab"]', has_text="Upload File").click()
        page.wait_for_selector('[data-testid="stFileUploaderDropzone"]', timeout=5000)
        bom_txt = "\ufeff# comment\nP04637 # inline comment\nO00000\n".encode("utf-8")
        page.locator('[data-testid="stFileUploaderDropzone"] input[type="file"]').set_input_files(
            [{"name": "bom_ids.txt", "mimeType": "text/plain", "buffer": bom_txt}]
        )
        page.wait_for_selector('[data-testid="stFileUploaderFile"]', timeout=5000)
        page.wait_for_timeout(400)
        upload_panel = page.locator('[role="tabpanel"]:visible').first
        assert "2 unique UniProt ID(s)." in upload_panel.locator('[role="alert"]').first.inner_text()

        # Fetch from BOM upload and verify .fasta, .csv, .zip parity + persistence
        upload_panel.locator('button[kind="primary"]').click()
        page.wait_for_selector('[data-testid="stDataFrame"]', timeout=15000)
        page.wait_for_selector("iframe", timeout=10000)

        with page.expect_download() as dl_fasta:
            page.get_by_role("button", name="Download proteins.fasta").click()
        fasta_bytes = Path(dl_fasta.value.path()).read_bytes()
        assert b">sp|P04637|P53_HUMAN" in fasta_bytes

        with page.expect_download() as dl_csv:
            page.get_by_role("button", name="Download metadata.csv").click()
        csv_bytes = Path(dl_csv.value.path()).read_bytes()
        rows = list(csv.DictReader(io.StringIO(csv_bytes.decode("utf-8"))))
        assert [r["accession"] for r in rows] == ["P04637"]

        with page.expect_download() as dl_zip:
            page.get_by_role("button", name="Download All (.zip)").click()
        zip_bytes = Path(dl_zip.value.path()).read_bytes()
        with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
            assert set(zf.namelist()) == {"proteins.fasta", "metadata.csv"}
            assert zf.read("proteins.fasta") == fasta_bytes
            assert zf.read("metadata.csv") == csv_bytes

        page.wait_for_timeout(350)
        assert page.locator('[data-testid="stDataFrame"]').is_visible()
        assert page.locator("iframe").first.is_visible()

        # Clear results removes table, download buttons, and failure tree
        page.get_by_role("button", name="Clear results").click()
        page.wait_for_timeout(400)
        assert page.locator('[data-testid="stDataFrame"]').count() == 0
        assert page.locator('[data-testid="stDownloadButton"]').count() == 0
        assert page.locator("iframe").count() == 0

        # All-failed run renders failure tree without table/downloads
        page.locator('[data-baseweb="tab"]', has_text="Paste IDs").click()
        page.wait_for_timeout(200)
        ta = page.locator(".stTextArea textarea").first
        ta.fill("O00000\nQ00000\nA0A000\nB0B000")
        ta.press("Control+Enter")
        page.wait_for_timeout(350)
        page.locator('[role="tabpanel"]:visible button[kind="primary"]').first.click()
        page.wait_for_selector("iframe", timeout=15000)
        assert page.locator('[data-testid="stDataFrame"]').count() == 0
        assert page.locator('[data-testid="stDownloadButton"]').count() == 0
    finally:
        ctx.close()


def test_regression_custom_theme_warning_alert_wcag_contrast(reg_chrome_browser, reg_streamlit_url: str):
    """Regression: st.warning alerts in default Custom Theme (#f8fafc) must meet WCAG AA >= 4.5:1 contrast.

    Currently fails at 4.47:1 (fg rgb(146,108,5) on blended bg rgb(249,248,229))
    even after alert fade-in animation reaches opacity == 1.
    """
    ctx = reg_chrome_browser.new_context(viewport={"width": 1280, "height": 800})
    try:
        page = ctx.new_page()
        page.goto(reg_streamlit_url, wait_until="networkidle")
        page.wait_for_selector(".app-header", timeout=15000)

        ta = page.locator(".stTextArea textarea").first
        ta.fill("TP53")
        ta.press("Control+Enter")
        page.wait_for_selector('[role="alert"]', timeout=5000)
        page.wait_for_function(
            "() => parseFloat(getComputedStyle(document.querySelector('[role=\"alert\"]')).opacity) === 1",
            timeout=5000,
        )

        page.evaluate(_CONTRAST_HELPER_JS)
        alert_info = page.evaluate(
            "() => window.__regCheckEl(document.querySelector('[role=\"alert\"]'))"
        )
        assert alert_info["opacity"] == 1.0
        assert alert_info["ratio"] >= 4.5, (
            f"Custom Theme st.warning alert fails WCAG AA 4.5:1 contrast: {alert_info}"
        )
    finally:
        ctx.close()


def _switch_theme_reg(page, theme_name: str) -> None:
    page.locator('[data-testid="stMainMenu"] button').click()
    page.get_by_text("Settings", exact=True).first.click()
    dialog = page.locator('[role="dialog"]')
    dialog.wait_for(state="visible", timeout=5000)
    dialog.locator('[data-baseweb="select"]').click()
    page.locator('[role="option"]', has_text=theme_name).first.click()
    close_btn = dialog.locator('button[aria-label="Close"]')
    if close_btn.count() > 0:
        close_btn.first.click()
    else:
        page.keyboard.press("Escape")
    dialog.wait_for(state="hidden", timeout=5000)
    page.wait_for_timeout(400)


def test_regression_progress_bar_fill_vs_track_contrast(reg_chrome_browser, reg_streamlit_url: str):
    """Regression: st.progress fill bar (> div > div > div) must be distinguishable (>= 3.0:1) from its track (> div > div)."""
    ctx = reg_chrome_browser.new_context(viewport={"width": 1280, "height": 800})
    try:
        page = ctx.new_page()
        page.goto(reg_streamlit_url, wait_until="networkidle")
        page.wait_for_selector(".app-header", timeout=15000)

        for theme in ("Custom Theme", "Light", "Dark"):
            if theme != "Custom Theme":
                _switch_theme_reg(page, theme)
            ta = page.locator(".stTextArea textarea").first
            ta.fill("P00533\nP04637")
            ta.press("Control+Enter")
            page.wait_for_timeout(300)
            page.locator('[role="tabpanel"]:visible button[kind="primary"]').first.click()

            prog = page.locator('[data-testid="stProgress"] [role="progressbar"]')
            prog.wait_for(state="visible", timeout=5000)
            page.wait_for_function(
                "() => { const b = document.querySelector('[data-testid=\"stProgress\"] [role=\"progressbar\"]'); return b && Number(b.getAttribute('aria-valuenow')) > 0; }",
                timeout=5000,
            )
            res = page.evaluate(
                """() => {
                  function parseRgb(str) {
                    const m = (str || '').match(/rgba?\\(([^)]+)\\)/i);
                    if (!m) return [0, 0, 0, 0];
                    const p = m[1].split(',').map(x => parseFloat(x.trim()));
                    return [p[0], p[1], p[2], p.length > 3 ? p[3] : 1];
                  }
                  function blend(fg, bg) {
                    const a = fg[3];
                    return [fg[0]*a + bg[0]*(1-a), fg[1]*a + bg[1]*(1-a), fg[2]*a + bg[2]*(1-a), 1];
                  }
                  function lum(rgb) {
                    const s = rgb.slice(0,3).map(v => {
                      const c = v / 255;
                      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
                    });
                    return 0.2126*s[0] + 0.7152*s[1] + 0.0722*s[2];
                  }
                  function contrast(a, b) {
                    const l1 = lum(a), l2 = lum(b);
                    return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
                  }
                  const bar = document.querySelector('[data-testid="stProgress"] [role="progressbar"]');
                  const trackEl = bar.children[0].children[0];
                  const fillEl = trackEl.children[0];
                  const rootDark = (getComputedStyle(document.querySelector('.stApp')).colorScheme || '').includes('dark');
                  const base = rootDark ? [14, 17, 23, 1] : [255, 255, 255, 1];
                  const track = blend(parseRgb(getComputedStyle(trackEl).backgroundColor), base);
                  const fill = blend(parseRgb(getComputedStyle(fillEl).backgroundColor), track);
                  return {
                    ariaNow: bar.getAttribute('aria-valuenow'),
                    ratio: Number(contrast(fill, track).toFixed(2)),
                    track: track.slice(0,3).map(Math.round),
                    fill: fill.slice(0,3).map(Math.round),
                  };
                }"""
            )
            assert res["ratio"] >= 3.0, (
                f"st.progress fill vs track contrast too low in {theme}: {res}"
            )
            page.wait_for_selector('[data-testid="stDataFrame"]', timeout=15000)
    finally:
        ctx.close()
