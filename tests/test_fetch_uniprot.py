"""Offline unit tests for fetch_uniprot.py (no network needed).

Run from the repo root:  pytest -q
"""

import pytest
import requests

import fetch_uniprot as fu


# --------------------------------------------------------------------------- #
#  Fixtures                                                                    #
# --------------------------------------------------------------------------- #
class FakeResponse:
    """Minimal stand-in for requests.Response."""

    def __init__(self, status_code=200, headers=None, json_data=None, text=""):
        self.status_code = status_code
        self.headers = headers or {}
        self._json = json_data
        self.text = text

    def json(self):
        if self._json is None:
            raise ValueError("no json body")
        return self._json


class FakeSession:
    """Returns canned responses in order; raises exceptions as configured."""

    def __init__(self, results):
        self.results = list(results)
        self.calls = 0

    def get(self, url, timeout=None):
        self.calls += 1
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


ENTRY = {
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
        {"commentType": "FUNCTION", "texts": [{"value": "Multifunctional " + "x" * 450}]}
    ],
    "sequence": {"length": 393, "value": "M" * 130},
    "secondaryAccessions": ["Q15086"],
}


# --------------------------------------------------------------------------- #
#  Input parsing                                                               #
# --------------------------------------------------------------------------- #
def test_read_ids_txt(tmp_path):
    f = tmp_path / "ids.txt"
    f.write_text("P04637\n\n# a comment line\np00533  P38398\nP04637\n")
    ids, raw, ignored = fu.read_ids(f)
    assert ids == ["P04637", "P00533", "P38398"]  # upper-cased, de-duplicated, ordered
    assert raw == 4                                # P04637, p00533, P38398, P04637
    assert ignored == 0


def test_read_ids_csv(tmp_path):
    f = tmp_path / "table.csv"
    f.write_text("gene,uniprot_id,log2fc\nTP53,P04637,2.1\nEGFR,P00533,-1.3\n")
    ids, raw, ignored = fu.read_ids(f)
    assert ids == ["P04637", "P00533"]             # only accession-shaped tokens
    assert raw == 9                                # all non-empty cells
    assert ignored == 7                            # headers, gene symbols, decimals


def test_read_ids_ignores_junk(tmp_path):
    f = tmp_path / "messy.txt"
    f.write_text("protein list from paper\nP04637-1\nP04637\n")
    ids, raw, ignored = fu.read_ids(f)
    assert ids == ["P04637"]
    assert ignored == 5                            # 4 prose words + 1 isoform-suffix ID


def test_accession_regex():
    for valid in ["P04637", "Q15086", "B2R4I1", "A0A000", "A0A1B0GTW7", "O00000"]:
        assert fu.ACCESSION_RE.match(valid), valid
    for invalid in ["tp53", "P0463", "123456", "XXXXXX", "P04637-", ""]:
        assert not fu.ACCESSION_RE.match(invalid), invalid


# --------------------------------------------------------------------------- #
#  Entry -> row / FASTA                                                        #
# --------------------------------------------------------------------------- #
def test_parse_entry_columns_complete():
    row = fu.parse_entry(ENTRY, "P04637")
    assert set(row.keys()) == set(fu.CSV_COLUMNS)   # no missing/extra fields


def test_parse_entry_values():
    row = fu.parse_entry(ENTRY, "P04637")
    assert row["taxid"] == 9606
    assert row["organism"] == "Homo sapiens"
    assert row["gene_name"] == "TP53;P53"
    assert row["reviewed"] is True
    assert row["lineage"] == "Eukaryota;Metazoa"
    assert row["sequence_version"] == 4
    assert row["function_summary"].endswith("...")   # truncated
    assert len(row["function_summary"]) == 400


def test_fasta_header_and_wrapping():
    rec = fu.entry_to_fasta(ENTRY)
    lines = rec.splitlines()
    assert lines[0] == (
        ">sp|P04637|P53_HUMAN Cellular tumor antigen p53 "
        "OS=Homo sapiens OX=9606 GN=TP53 PE=1 SV=4"
    )
    assert all(len(line) <= 60 for line in lines[1:])
    assert "".join(lines[1:]) == "M" * 130           # sequence intact, only re-wrapped


def test_fasta_trembl_db_tag():
    entry = dict(ENTRY, entryType="UniProtKB unreviewed (TrEMBL)")
    assert fu.entry_to_fasta(entry).startswith(">tr|P04637|")


# --------------------------------------------------------------------------- #
#  API layer: reason codes + retries                                           #
# --------------------------------------------------------------------------- #
def test_fetch_entry_ok():
    session = FakeSession([
        FakeResponse(200, headers={"X-UniProt-Release": "2026_04"}, json_data=ENTRY)
    ])
    status, payload, meta = fu.fetch_entry(session, "P04637", retries=3, timeout=5)
    assert status == "ok"
    assert payload == ENTRY
    assert meta["release"] == "2026_04"


def test_fetch_entry_invalid_format():
    session = FakeSession([
        FakeResponse(400, json_data={"messages": ["The 'accession' value has invalid format"]})
    ])
    status, payload, _ = fu.fetch_entry(session, "TP53", retries=3, timeout=5)
    assert status == "invalid_format"
    assert "invalid format" in payload


def test_fetch_entry_not_found():
    session = FakeSession([FakeResponse(404, json_data={"messages": ["Resource not found"]})])
    status, payload, _ = fu.fetch_entry(session, "O00000", retries=3, timeout=5)
    assert status == "not_found"
    assert "not found" in payload


def test_fetch_entry_retries_on_network_error(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda seconds: None)  # speed up backoff
    session = FakeSession([
        requests.ConnectionError("reset"),
        requests.ConnectionError("reset"),
        FakeResponse(200, json_data=ENTRY),
    ])
    status, payload, _ = fu.fetch_entry(session, "P04637", retries=3, timeout=5)
    assert status == "ok" and payload == ENTRY
    assert session.calls == 3                        # two failures, one success


def test_parse_tokens_shared():
    ids, total, ignored = fu.parse_tokens(["p04637", "TP53", "P04637", " ", "P38398"])
    assert ids == ["P04637", "P38398"]
    assert total == 4
    assert ignored == 1
