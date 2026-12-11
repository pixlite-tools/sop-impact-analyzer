# Validation record

Run from the repository root:

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python app.py --store runtime/check.rl --seed-only
python app.py --store runtime/check.rl --inspect pump-handover
```

The expected pump handover result is 7 impacted artifacts, 12 evidence paths, 3 required reviews and 17 artifacts in the catalog. The client report has three paths. The unrelated materials log is absent from the result.

## Verified on the contest build

| Area | Check and outcome |
| --- | --- |
| Relate 1.6.0, Python 3.12 | Eight backend tests passed, covering persisted fixture, alternate paths, unaffected artifacts, scenario isolation, custom draft idempotency, release gate transitions, concurrent reviews, cycles and incomplete graph coverage. |
| Chromium browser | Loaded three revisions, selected three-path evidence, filtered the queue, recorded and reopened reviews, and exported a seven-row CSV with three saved decisions. |
| Actual server restart | Stopped the server process, started a new process against the same single-file store, and confirmed the completed gate and saved notes. |
| Custom draft | Unchanged wording was rejected. Modified meter evidence reached two artifacts and the draft remained selectable after reloading. |
| Responsive | Chromium viewports at 320, 390 and 768 CSS pixels rendered without horizontal overflow. A 1440-pixel desktop viewport was used for the demo. Native Safari and physical phones were outside this run. |
| API inputs | Rejected non-object JSON, unsupported content type, oversized input and a cross-site write request. |

The fixture is fictional. Desktop and responsive tests used an isolated temporary copy of the store. No paid services, accounts, or network calls are required to run the app.
