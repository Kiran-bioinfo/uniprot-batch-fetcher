# Design notes: input on the original plan, and why this repo is shaped the way it is

This file is the "review" the project owner asked for before building. It records what was kept from the original one-afternoon plan, what was changed and why, and the reasoning behind the USP choice — so the decisions survive contact with future contributors.

---

## 1. Verdict on the original plan

The plan was **directionally right and honestly scoped**: official UniProtKB REST API, `requests` + `pandas`, two outputs, a README with one copy-paste command, sample inputs and outputs. All of that shipped as planned. Two claims needed adjustment:

* **"~60–80 lines of Python."** The naive happy path (GET → dump FASTA and CSV) really is ~40 lines. But the moment the tool meets reality — malformed IDs, deleted accessions, merged accessions, 429s, connection resets, "which release?" — every guard is doing the actual work. Shipped: 425 documented lines (341 non-blank, non-comment), which is still comfortably a one-afternoon read. Treat the 60–80 figure as the floor for a demo script, not a tool.
* **"Fetch `{accession}.json` per ID."** Kept, deliberately, over the batch `/search` endpoint. Batch queries are faster but return a result set you must diff against your input to find failures — and they cannot tell you *why* an ID failed. Per-ID requests make each ID's status independent and loggable, which is the core feature.

## 2. The USP analysis (what "unique" should mean here)

Raw idea space, with the honest question "can UniProt's own website already do this?":

| Candidate USP | Can uniprot.org do it natively? | Verdict |
| --- | --- | --- |
| FASTA for a list of IDs | **Yes** — the website's download tool and `rest.uniprot.org/stream` do this | Not a USP; table stakes |
| Clean metadata table | Mostly yes (columns configurable in downloads) | Table stakes |
| **Per-run audit trail** (release, timestamp, params, SHA-256 of outputs) | **No** — downloads carry no receipt of the query that produced them | **USP — chosen** |
| Gene-symbol resolution (`TP53` → `P04637`) | Partly (ID mapping tool, manual) | Good roadmap item, not v1 |
| Obsolete/merged ID rescue | No (website just 404s or redirects silently) | Partially shipped (free rider, see below) |
| Enrichment (PDB, Pfam, GO) | Yes, in website downloads | Adds scope; roadmap |

**Chosen USP: the per-run manifest — "every run leaves a receipt."** Rationale:

1. It is the one thing the manual workflow and every existing fetcher visibly lack; it answers the exact pain named in the original problem statement (*"which UniProt release and filters did you use?"*).
2. It is aligned with what reviewers and PIs increasingly demand (data provenance), and with what hiring managers read as seniority: reproducibility thinking in a ~430-line script.
3. It is cheap to maintain: the manifest is generated from data the tool already has (headers, args, versions), not from extra API calls.
4. It generalizes: the same manifest pattern is the portfolio's thesis statement for the next tools ( Primer design log, BLAST runner log, etc.).

Two "free riders" shipped with it because they cost little and reinforce the theme: the **audit-date columns** per entry (`first_public_date`, `last_annotation_update`, `entry_version`, `sequence_version`), and **merged-ID resolution** (the API returns HTTP 303 for secondary accessions; following it and recording `requested_id` vs `accession` is three lines).

**Positioning sentence (use this on the repo about-page):** *"uniprot-batch-fetcher is the UniProt fetcher that remembers what you did: release, parameters, hashes — so your protein table is citable, verifiable and reproducible six months later."*

## 3. Things discovered by probing the live API (would have cost hours blind)

* Every response carries `X-UniProt-Release` and `X-UniProt-Release-Date` headers → the manifest can record the exact release with zero extra requests.
* Malformed accessions get **HTTP 400** with a JSON `messages` array (e.g. `tp53` → "invalid format"); well-formed-but-nonexistent get **404** (`O00000`, `Q00000`) → two distinct reason codes fall out of the API itself.
* Secondary accessions return **HTTP 303** with a `Location` header pointing at the primary entry (`Q15086` → `P04637?from=Q15086`), so requests' default redirect-following handles merged IDs transparently.
* The organism taxon ID lives at `organism.taxonId` in the JSON (not `taxonomyId` as some older blog posts say) — caught in testing because the FASTA header rendered `OX=` empty.
* `entryAudit` provides per-entry provenance (`firstPublicDate`, `lastAnnotationUpdateDate`, `entryVersion`, `sequenceVersion`) — added to `metadata.csv` as audit columns.

## 4. The failure story that justified the architecture (measured live)

On a throttled VM link to `rest.uniprot.org`, per-request timings for the 10-ID sample run were: min 0.32 s, median 30.01 s, max 52.17 s, with connection resets on roughly 40% of raw attempts. Result with the retry layer: **10/10 fetched, zero human attention, every failure invisible except as slightly slower wall time**. Without it, the run dies at the first reset — which is exactly how manual browser sessions die. The boring layer (retries, backoff, `Retry-After`, reason codes) is the product.

## 5. What was deliberately left out (scope control)

* Gene-symbol resolution — needs the ID-mapping API and a second async loop; roadmap.
* Isoforms (`P04637-1`) — canonical-only is a defensible default; partial isoform support would mislead more than it helps.
* Enrichment columns (PDB/Pfam/GO) — valuable but dilutes the audit-trail story; better as a companion script.
* CI badge — the offline test suite exists; wiring GitHub Actions is a 10-minute follow-up the owner can do themselves (good first PR).

## 6. Suggested next steps for the owner

1. Push to GitHub; set the repo description to the positioning sentence above.
2. Record a 20-second terminal GIF of the sample run for the README top.
3. Add the GitHub Actions workflow (pytest on push) — first real contribution exercise.
4. Write a short post-mortem post: "I probed an API for 30 minutes before writing code; here's what it saved me." That post is more differentiated than the tool itself.
