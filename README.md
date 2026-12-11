# SOP Impact Analyzer

**Trace the work a procedure change creates before crews use the new version.**

SOP Impact Analyzer is a local change-review workspace by AZNOR Labs. It compares procedure wording, finds dependent records with Neo4j Relate, and gives each artifact owner a review decision with a traceable reason.

![Pump handover review workspace](docs/overview.png)

## Try the pump handover example

Requirements are Python 3.9+ and a platform with a [Relate 1.6.0 Python wheel](https://pypi.org/project/relate-db/1.6.0/#files). Linux with Python 3.12 was used for validation.

```sh
python -m venv .venv
# On macOS/Linux:
source .venv/bin/activate
# On Windows PowerShell, use .venv\Scripts\Activate.ps1 instead.
python -m pip install -r requirements.txt
python app.py
```

Open [http://127.0.0.1:8080](http://127.0.0.1:8080). No account, API key, or external service is needed after installation.

1. Keep **Pump handover · v2.4** selected. The two modified steps affect **7 of 17** artifacts via **12** paths. **3** artifacts require review. The materials receiving log stays outside the impact.
2. Open **Client handover report** and switch between three paths. The wording changes feed the report through the checklist and the equipment register. Every edge carries a written reason.
3. Filter **Blocking** and review the report, training, and inspection checklist. Add an evidence note with each decision. The gate changes to **Reviews complete** when all three are recorded.
4. Restart the server and choose the same revision. The decisions still appear. Use **Export review CSV** to download the owners, decisions, notes and full evidence chains.
5. Open **New draft** and select **Record meter inspection evidence**. Enter new wording to trace a fresh revision to two impacted artifacts. A draft with the same title, step and wording reuses its saved revision.

Two other revisions cover tablet equipment checkout and client closeout, including a safety briefing record.

## How it uses Relate

**Mode:** Single file (`.rl`). A committed fixture gives reviewers a portable snapshot. The app copies it into a writable local store on first use. Reviews are revision-scoped relationships and persist there.

Graph model:

| From | Relationship | To |
| --- | --- | --- |
| Revision | `CHANGES` with old and new text | SOP step |
| SOP step | `CHECKED_BY`, `TAUGHT_IN`, `TRACKED_IN`, `RECORDED_IN` | Operational artifact |
| Artifact | `FEEDS` with a reason | Downstream artifact |
| Revision | `REVIEWED` with disposition, note and timestamp | Impacted artifact |

[`graph.py`](graph.py) contains the parameterized Cypher. Relate traverses typed paths up to four dependency edges, filters non-simple paths and returns the matching nodes, relationships and edge evidence. The UI groups the paths by artifact and computes the review gate from the live graph results. The gate stays on hold when a changed step is unmapped or a path extends beyond the query limit.

## Where the data lives

- [`data/northbank.rl`](data/northbank.rl) is the persistent, inspectable Relate fixture.
- [`data/northbank.json`](data/northbank.json) is its editable synthetic graph manifest.
- `runtime/northbank.rl` is the writable copy for local drafts and reviews.

To inspect the committed store without starting the app or changing the fixture:

```sh
python -c "import relate; db=relate.connect('data/northbank.rl',read_only=True); print(list(db.execute('MATCH (r:Revision)-[e:CHANGES]->(s:Item) RETURN r.title AS revision,s.name AS step,e.after AS proposed'))); db.close()"
```

To recreate the fixture and print a report from the new store:

```sh
python app.py --store runtime/rebuilt.rl --seed-only
python app.py --store runtime/rebuilt.rl --inspect pump-handover
python -m unittest discover -s tests -v
```

For a different dataset, copy the manifest, define the SOP steps, artifact owners and evidence links, and pass the copy via `--manifest` with `--seed-only`. To start a clean walkthrough after making review decisions, use a fresh `--store` path.

## Scope and third-party software

Northbank Water Services and its records are fictional. The result covers mapped artifacts. Teams must verify dependency coverage and approve the actual procedure through their own process. The gate tracks review status, and the local single-user app assumes one running app process per store.

The only runtime dependency is [Neo4j Relate](https://github.com/relatedb/relate), distributed under Apache-2.0. The app uses Python, its standard library, and browser HTML/CSS/JavaScript. Visuals and example data were made for this project.

**AI disclosure:** ChatGPT/Codex provided substantial assistance with product design, code, synthetic data, testing, documentation, and demo captions. The running application uses Relate and deterministic logic. There are no remote model calls.
