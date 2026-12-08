#!/usr/bin/env python3
"""
uniprot-batch-fetcher
=====================

Turn a plain list of UniProt accession IDs into two ready-to-use files:

  * proteins.fasta  -- a multi-FASTA file for BLAST / alignment / docking
  * metadata.csv    -- one clean row per protein (gene name, organism,
                       length, reviewed status, function summary, audit dates)

plus a full reproducibility record for every run:

  * manifest.json   -- which UniProt release you queried, when, with which
                       command and parameters, and SHA-256 hashes of the
                       outputs (the audit trail: answer "which release and
                       filters did you use?" months later)
  * failed_ids.log  -- every ID that could not be fetched, with a reason code

Usage
-----
    python fetch_uniprot.py --input accessions.txt --out results/

Only ``requests`` and ``pandas`` are required.  The script talks to the
official UniProtKB REST API (https://www.uniprot.org/api-documentation/uniprotkb)
and exits with code 0 only if every ID was fetched, so it is safe to drop
into pipelines or CI.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

__version__ = "1.0.0"

BASE_URL = "https://rest.uniprot.org/uniprotkb/"
USER_AGENT = f"uniprot-batch-fetcher/{__version__}"

# UniProtKB accession format (see https://www.uniprot.org/help/accession_numbers):
#   6-char:  [OPQ][0-9][A-Z0-9]{3}[0-9]            e.g. P04637, Q15086
#            [A-NR-Z][0-9][A-Z][A-Z0-9]{2}[0-9]    e.g. B2R4I1
#   10-char:  either pattern + [A-Z0-9]{3}[0-9]    e.g. A0A1B0GTW7
ACCESSION_RE = re.compile(
    r"^[OPQ][0-9][A-Z0-9]{3}[0-9]([A-Z0-9]{3}[0-9])?$"
    r"|^[A-NR-Z][0-9][A-Z][A-Z0-9]{2}[0-9]([A-Z0-9]{3}[0-9])?$"
)

# Column order for metadata.csv: the six core columns first, audit extras after.
CSV_COLUMNS = [
    "accession", "gene_name", "organism", "length", "reviewed",
    "function_summary",                      # <- the six core columns
    "entry_name", "protein_name", "taxid", "lineage", "entry_type",
    "secondary_accessions", "first_public_date",
    "last_annotation_update", "entry_version", "sequence_version",
    "requested_id", "url",                   # <- requested_id differs from
]                                            #    accession only when UniProt
                                             #    redirected a merged ID.


# --------------------------------------------------------------------------- #
#  Input parsing                                                               #
# --------------------------------------------------------------------------- #
def read_ids(path: Path) -> tuple[list[str], int, int]:
    """Read IDs from a .txt or .csv file.

    Returns ``(unique_ids, raw_token_count, ignored_token_count)``:

    * .txt: one ID per line (also splits space/tab separated tokens,
            skips blank lines and # comments).
    * .csv: every cell of every row is scanned, so you can point the tool
            at any column of a differential expression table without extra
            flags -- only accession-shaped tokens are kept.
    * IDs are upper-cased, de-duplicated, order preserved.
    * Tokens that do not match the UniProt accession format (headers, gene
      symbols, decimals) are ignored and counted, never queried.
    """
    raw: list[str] = []
    if path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as fh:
            for row in csv.reader(fh):
                raw.extend(cell.strip() for cell in row)
    else:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                line = line.split("#", 1)[0]  # drop trailing comments
                raw.extend(line.split())

    return parse_tokens(raw)


def parse_tokens(raw_tokens: list[str]) -> tuple[list[str], int, int]:
    """Validate, uppercase, and deduplicate raw tokens using ACCESSION_RE."""
    cleaned = [t.upper() for t in (token.strip() for token in raw_tokens) if t.strip()]
    seen, ids, ignored = set(), [], 0
    for token in cleaned:
        if not ACCESSION_RE.match(token):      # headers, gene symbols, numbers...
            ignored += 1
            continue
        if token not in seen:
            seen.add(token)
            ids.append(token)
    return ids, len(cleaned), ignored


# --------------------------------------------------------------------------- #
#  API access                                                                  #
# --------------------------------------------------------------------------- #
def api_message(response: requests.Response) -> str:
    """Extract a human-readable message from a UniProt error body."""
    try:
        msgs = response.json().get("messages", [])
        return "; ".join(msgs) or response.text[:200]
    except ValueError:
        return response.text[:200]


def fetch_entry(
    session: requests.Session,
    accession: str,
    retries: int,
    timeout: int,
) -> tuple[str, dict | str, dict]:
    """Fetch one UniProtKB entry as JSON.

    Returns ``(status, payload, meta)``:

    * status: ``ok`` | ``invalid_format`` | ``not_found`` | ``http_error`` |
      ``network_error`` (stable reason codes used everywhere downstream)
    * payload: the parsed entry dict on ``ok``, otherwise an error string
    * meta: ``{"release": str|None, "release_date": str|None}`` captured from
      response headers, so every run can record *which UniProt release* it saw.
    """
    url = BASE_URL + accession + ".json"
    meta: dict = {"release": None, "release_date": None}

    for attempt in range(1, retries + 1):
        try:
            resp = session.get(url, timeout=timeout)
        except requests.RequestException as exc:
            if attempt == retries:
                return "network_error", f"{type(exc).__name__}: {exc}", meta
            time.sleep(min(2 ** attempt, 8))  # capped exponential backoff
            continue

        meta["release"] = resp.headers.get("X-UniProt-Release")
        meta["release_date"] = resp.headers.get("X-UniProt-Release-Date")

        if resp.status_code == 200:                    # success (after any 303 redirect)
            return "ok", resp.json(), meta
        if resp.status_code == 400:                    # malformed accession, e.g. 'tp53'
            return "invalid_format", api_message(resp), meta
        if resp.status_code == 404:                    # well-formed but nonexistent/deleted
            return "not_found", api_message(resp), meta
        if attempt < retries:                          # 429 / 5xx / other: be polite, retry
            wait = resp.headers.get("Retry-After")
            time.sleep(float(wait) if wait else min(2 ** attempt, 8))
            continue
        return "http_error", f"HTTP {resp.status_code}: {api_message(resp)}", meta

    return "network_error", "unreachable after retries", meta


# --------------------------------------------------------------------------- #
#  Entry -> metadata row / FASTA record                                        #
# --------------------------------------------------------------------------- #
def parse_entry(entry: dict, requested_id: str) -> dict:
    """Flatten a UniProt JSON entry into one metadata.csv row."""
    desc = entry.get("proteinDescription", {})
    names = []
    if desc.get("recommendedName"):
        names.append(desc["recommendedName"]["fullName"]["value"])
    for sub in desc.get("submissionNames", []):
        names.append(sub["fullName"]["value"])

    genes = entry.get("genes", [])
    gene_parts = []
    for g in genes:
        if g.get("geneName"):
            gene_parts.append(g["geneName"]["value"])
        gene_parts.extend(s["value"] for s in g.get("synonyms", []))

    function_text = ""
    for comment in entry.get("comments", []):
        if comment.get("commentType") == "FUNCTION" and comment.get("texts"):
            function_text = " ".join(t["value"] for t in comment["texts"])
            break
    function_text = re.sub(r"\s+", " ", function_text).strip()
    if len(function_text) > 400:
        function_text = function_text[:397] + "..."

    audit = entry.get("entryAudit", {})
    primary = entry["primaryAccession"]
    organism = entry.get("organism", {})
    return {
        "accession": primary,
        "gene_name": ";".join(gene_parts) or "",
        "organism": organism.get("scientificName", ""),
        "length": entry.get("sequence", {}).get("length", 0),
        "reviewed": "reviewed (Swiss-Prot)" in entry.get("entryType", ""),
        "function_summary": function_text,
        "entry_name": entry.get("uniProtkbId", ""),
        "protein_name": names[0] if names else "",
        "taxid": organism.get("taxonId", ""),
        "lineage": ";".join(organism.get("lineage", [])),
        "entry_type": entry.get("entryType", ""),
        "secondary_accessions": ";".join(entry.get("secondaryAccessions", [])),
        "first_public_date": audit.get("firstPublicDate", ""),
        "last_annotation_update": audit.get("lastAnnotationUpdateDate", ""),
        "entry_version": audit.get("entryVersion", ""),
        "sequence_version": audit.get("sequenceVersion", ""),
        "requested_id": requested_id,
        "url": f"https://www.uniprot.org/uniprotkb/{primary}",
    }


def entry_to_fasta(entry: dict) -> str:
    """Render one entry as a standard UniProt-style FASTA record (60 cols)."""
    desc = entry.get("proteinDescription", {})
    names = []
    if desc.get("recommendedName"):
        names.append(desc["recommendedName"]["fullName"]["value"])
    for sub in desc.get("submissionNames", []):
        names.append(sub["fullName"]["value"])

    reviewed = "reviewed (Swiss-Prot)" in entry.get("entryType", "")
    db = "sp" if reviewed else "tr"
    genes = entry.get("genes", [])
    gene = genes[0]["geneName"]["value"] if genes and genes[0].get("geneName") else ""
    audit = entry.get("entryAudit", {})
    organism = entry.get("organism", {})

    header = (
        f">{db}|{entry['primaryAccession']}|{entry.get('uniProtkbId', '')}"
        f" {names[0] if names else ''}"
        f" OS={organism.get('scientificName', '')}"
        f" OX={organism.get('taxonId', '')}"
        f"{' GN=' + gene if gene else ''}"
        f" PE={entry.get('proteinExistence', '5: not provided').split(':')[0]}"
        f" SV={audit.get('sequenceVersion', 1)}"
    )
    seq = entry.get("sequence", {}).get("value", "")
    wrapped = "\n".join(seq[i:i + 60] for i in range(0, len(seq), 60))
    return f"{header}\n{wrapped}\n"


# --------------------------------------------------------------------------- #
#  Audit-trail helpers (the USP)                                               #
# --------------------------------------------------------------------------- #
def file_sha256(path: Path) -> str | None:
    """SHA-256 of an output file, so datasets can be verified later."""
    if not path.exists():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(
    out_dir: Path, args, started: datetime, finished: datetime,
    release: str | None, release_date: str | None,
    raw_count: int, ignored_count: int, unique_count: int, ok: int, failed: list,
) -> None:
    """Write manifest.json: the reproducibility record for this run."""
    durations = (finished - started).total_seconds()
    reason_counts: dict[str, int] = {}
    for _, reason, _ in failed:
        reason_counts[reason] = reason_counts.get(reason, 0) + 1

    manifest = {
        "tool": "uniprot-batch-fetcher",
        "version": __version__,
        "command": f"python fetch_uniprot.py {' '.join(sys.argv[1:])}",
        "input_file": str(args.input),
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": finished.isoformat(timespec="seconds"),
        "duration_seconds": round(durations, 2),
        "uniprot_release": release,
        "uniprot_release_date": release_date,
        "base_url": BASE_URL,
        "parameters": {
            "delay_seconds": args.delay,
            "retries": args.retries,
            "timeout_seconds": args.timeout,
        },
        "counts": {
            "ids_in_input": raw_count,
            "non_accession_tokens_ignored": ignored_count,
            "unique_ids": unique_count,
            "fetched": ok,
            "failed": len(failed),
        },
        "failed_summary": reason_counts,
        "environment": {
            "python": sys.version.split()[0],
            "requests": requests.__version__,
            "pandas": pd.__version__,
        },
        "output_sha256": {
            name: file_sha256(out_dir / name)
            for name in ("proteins.fasta", "metadata.csv", "failed_ids.log")
        },
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )


# --------------------------------------------------------------------------- #
#  Main                                                                        #
# --------------------------------------------------------------------------- #
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Batch-fetch UniProt metadata + FASTA with a full audit trail.",
        epilog="Example: python fetch_uniprot.py --input accessions.txt --out results/",
    )
    parser.add_argument("--input", required=False, type=Path,
                        help="input file: .txt (one ID per line) or .csv (any column)")
    parser.add_argument("--out", type=Path, default=Path("results"),
                        help="output directory (default: results/)")
    parser.add_argument("--delay", type=float, default=0.3,
                        help="pause between requests in seconds (default 0.3, be nice)")
    parser.add_argument("--retries", type=int, default=3,
                        help="retry attempts per ID on network/5xx errors (default 3)")
    parser.add_argument("--timeout", type=int, default=30,
                        help="per-request timeout in seconds (default 30)")
    args = parser.parse_args(argv)

    if args.input is None:
        entered = input("Enter path to your .txt or .csv file of UniProt IDs: ").strip().strip('"')
        if not entered:
            print("ERROR: no input file provided.", file=sys.stderr)
            return 2
        args.input = Path(entered)

    if not args.input.exists():
        print(f"ERROR: input file not found: {args.input}", file=sys.stderr)
        return 2

    ids, raw_count, ignored_count = read_ids(args.input)
    if not ids:
        print(f"ERROR: no accession-shaped IDs found in {args.input}", file=sys.stderr)
        return 2
    args.out.mkdir(parents=True, exist_ok=True)

    print(f"uniprot-batch-fetcher {__version__}")
    print(f"Input : {args.input}  ({len(ids)} unique IDs from {raw_count} tokens)")
    if ignored_count:
        print(f"        ({ignored_count} non-accession token(s) ignored)")
    print(f"Output: {args.out.resolve()}")
    print()

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT

    started = datetime.now(timezone.utc)
    rows: list[dict] = []
    failures: list[tuple[str, str, str]] = []   # (id, reason_code, detail)
    entries: list[dict] = []                    # raw JSON, for FASTA rendering
    release, release_date = None, None

    for i, acc in enumerate(ids, 1):
        status, payload, meta = fetch_entry(session, acc, args.retries, args.timeout)
        release = release or meta["release"]           # remember first-seen release
        release_date = release_date or meta["release_date"]

        if status == "ok":
            rows.append(parse_entry(payload, acc))
            entries.append(payload)
            aa = payload.get("sequence", {}).get("length", "?")
            tag = "sp" if "reviewed (Swiss-Prot)" in payload.get("entryType", "") else "tr"
            note = ""
            if payload.get("primaryAccession") != acc:
                note = f"  [secondary accession -> {payload['primaryAccession']}]"
            print(f"  [{i}/{len(ids)}] {acc:<12} ok        {tag} {aa} aa{note}")
        else:
            failures.append((acc, status, str(payload)))
            print(f"  [{i}/{len(ids)}] {acc:<12} FAILED    {status}: {str(payload)[:70]}")

        if i < len(ids):
            time.sleep(args.delay)  # politeness pause between requests

    finished = datetime.now(timezone.utc)

    # ---- outputs ---------------------------------------------------------- #
    fasta_path = args.out / "proteins.fasta"
    csv_path = args.out / "metadata.csv"
    fail_path = args.out / "failed_ids.log"

    fasta_path.write_text("".join(entry_to_fasta(e) for e in entries), encoding="utf-8")
    df = pd.DataFrame(rows, columns=CSV_COLUMNS)
    df.to_csv(csv_path, index=False)

    if failures:
        with fail_path.open("w", encoding="utf-8") as fh:
            fh.write("# id\treason_code\tdetail\tfetched_at_utc\n")
            stamp = finished.isoformat(timespec="seconds")
            for acc, reason, detail in failures:
                fh.write(f"{acc}\t{reason}\t{detail}\t{stamp}\n")

    write_manifest(args.out, args, started, finished, release, release_date,
                   raw_count, ignored_count, len(ids), len(rows), failures)

    # ---- end-of-run summary ------------------------------------------------ #
    print(f"\n{'=' * 64}")
    print(f"Run summary")
    print(f"{'=' * 64}")
    print(f"  Fetched / failed : {len(rows)} / {len(failures)}"
          + (f"  (see {fail_path.name})" if failures else ""))
    print(f"  UniProt release  : {release or 'unknown'}  (released {release_date or '?'})")
    if not df.empty:
        print(f"  Swiss-Prot       : {int(df['reviewed'].sum())} reviewed, "
              f"{int((~df['reviewed']).sum())} unreviewed")
        print(f"  Total residues   : {int(df['length'].sum())} | "
              f"median length {df['length'].median():.0f} aa")
        print(f"  Wall time        : {(finished - started).total_seconds():.1f} s "
              f"(incl. {args.delay}s politeness pauses)")
    print(f"  Files            : {fasta_path.name}, {csv_path.name}, manifest.json"
          + (f", {fail_path.name}" if failures else ""))
    print(f"  Audit trail      : every output's SHA-256 is recorded in manifest.json")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
