"""Build and query the SOP impact graph using the embedded Relate engine."""
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import re
import shutil
from threading import RLock

import relate

BASE = Path(__file__).resolve().parent
SEED = BASE / "data" / "northbank.json"
FIXTURE = BASE / "data" / "northbank.rl"
RELATIONSHIPS = ("CHECKED_BY", "TAUGHT_IN", "TRACKED_IN", "RECORDED_IN", "FEEDS")
PATH_RELATIONSHIPS = "|".join(RELATIONSHIPS)
MAX_HOPS = 4
MAX_DEPTH_PROBE = MAX_HOPS + 1
ID_FORMAT = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
IMPACT_QUERY = f"""
MATCH path=(rev:Revision {{id:$revision}})-[edit:CHANGES]->(step:Item)
           -[:{PATH_RELATIONSHIPS}*1..{MAX_HOPS}]->(artifact:Item)
WHERE artifact.kind <> 'Step'
  AND all(item IN nodes(path) WHERE single(other IN nodes(path) WHERE item = other))
RETURN artifact.id AS id, artifact.name AS name, artifact.kind AS kind,
       artifact.owner AS owner, artifact.required AS required, artifact.action AS action,
       [n IN tail(nodes(path)) | {{id:n.id, name:n.name, kind:n.kind}}] AS nodes,
       [r IN tail(relationships(path)) | {{kind:type(r), why:r.why}}] AS links
ORDER BY id, length(path), step.id
"""
DEPTH_QUERY = f"""
MATCH path=(:Revision {{id:$revision}})-[:CHANGES]->(:Item)
           -[:{PATH_RELATIONSHIPS}*{MAX_DEPTH_PROBE}]->(:Item)
WHERE all(item IN nodes(path) WHERE single(other IN nodes(path) WHERE item = other))
RETURN count(path) AS paths
"""


class InputError(ValueError):
    """The requested revision, edit or disposition was invalid."""


def clean_text(value, limit=320):
    if not isinstance(value, str) or len(value) > limit:
        raise InputError(f"Enter text of up to {limit} characters.")
    clean = " ".join(value.split())
    if not clean:
        raise InputError("Enter a value before continuing.")
    return clean


def rows(db, query, params=None):
    return [dict(row) for row in db.execute(query, params)]


def add_revision(db, revision, steps):
    """Write the revision and all changed steps in one Cypher statement."""
    data = {field: revision[field] for field in ("id", "title", "site", "base", "version")}
    data["edits"] = [
        {"step": step, "before": steps[step], "after": after}
        for step, after in revision["edits"].items()
        if steps[step] != after
    ]
    db.execute("""
        CREATE (r:Revision {id:$id, title:$title, site:$site, base:$base, version:$version})
        WITH r
        UNWIND $edits AS edit
        MATCH (s:Item {id:edit.step, kind:'Step'})
        CREATE (r)-[:CHANGES {before:edit.before, after:edit.after}]->(s)
    """, data)


def seed_store(destination, source=SEED):
    """Create a fixture in a fresh location from an editable graph manifest."""
    destination = Path(destination)
    data = json.loads(Path(source).read_text(encoding="utf-8"))
    if destination.exists():
        raise InputError("Choose a store path that does not already exist.")
    steps = {item["id"]: item["baseline"] for item in data["steps"]}
    items = [*steps, *(item["id"] for item in data["artifacts"])]
    edges = [(link["from"], link["to"], link["type"]) for link in data["links"]]
    if len(items) != len(set(items)) or any(not ID_FORMAT.fullmatch(item) for item in items):
        raise InputError("Every item must have a unique lowercase ID.")
    if len(edges) != len(set(edges)) or any(
        start not in items or end not in items or start == end or end in steps
        or relation not in RELATIONSHIPS for start, end, relation in edges
    ):
        raise InputError("A dependency has a duplicate or invalid endpoint or relationship type.")
    ids = [revision["id"] for revision in data["revisions"]]
    if not ids or len(ids) != len(set(ids)) or any(not ID_FORMAT.fullmatch(id) for id in ids):
        raise InputError("At least one uniquely named revision is required.")
    if any(step not in steps for revision in data["revisions"] for step in revision["edits"]):
        raise InputError("Every revision edit must reference a known SOP step.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with relate.connect(str(destination)) as db:
        db.execute("""
            UNWIND $items AS item
            CREATE (:Item {id:item.id, name:item.name, kind:'Step', baseline:item.baseline})
        """, {"items": data["steps"]})
        db.execute("""
            UNWIND $items AS item
            CREATE (:Item {id:item.id, name:item.name, kind:item.kind,
                          owner:item.owner, required:item.required, action:item.action})
        """, {"items": data["artifacts"]})
        for kind in RELATIONSHIPS:
            db.execute(f"""
                UNWIND $links AS link
                MATCH (origin:Item {{id:link.from}}), (target:Item {{id:link.to}})
                CREATE (origin)-[:{kind} {{why:link.why}}]->(target)
            """, {"links": [link for link in data["links"] if link["type"] == kind]})
        for revision in data["revisions"]:
            add_revision(db, revision, steps)


class Graph:
    """Open a thread-local Relate connection under a single-process store lock."""

    def __init__(self, path):
        self.path = Path(path)
        self.lock = RLock()

    def prepare(self):
        with self.lock:
            if not self.path.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True)
                if FIXTURE.is_file():
                    temporary = self.path.with_suffix(".copy")
                    shutil.copyfile(FIXTURE, temporary)
                    temporary.replace(self.path)
                else:
                    seed_store(self.path)

    @contextmanager
    def connect(self, *, write=False):
        with self.lock, relate.connect(str(self.path), read_only=not write) as db:
            yield db

    def catalog(self):
        with self.connect() as db:
            return {
                "revisions": rows(db, """
                    MATCH (r:Revision)
                    RETURN r.id AS id, r.title AS title, r.site AS site, r.version AS version
                    ORDER BY CASE WHEN r.id = 'pump-handover' THEN 0 ELSE 1 END, title, id
                """),
                "steps": rows(db, """
                    MATCH (s:Item {kind:'Step'})
                    RETURN s.id AS id, s.name AS name, s.baseline AS baseline ORDER BY name
                """),
                "engine": f"Relate {relate.__version__}",
            }

    def analyze(self, revision_id):
        with self.connect() as db:
            return self._analyze(db, revision_id)

    def _analyze(self, db, revision_id):
        params = {"revision": revision_id}
        revisions = rows(db, """
            MATCH (r:Revision {id:$revision}) RETURN r.id AS id, r.title AS title,
            r.site AS site, r.base AS base, r.version AS version
        """, params)
        if not revisions:
            raise InputError("Revision not found.")
        changes = rows(db, """
            MATCH (:Revision {id:$revision})-[edit:CHANGES]->(step:Item)
            RETURN step.id AS id, step.name AS name, edit.before AS before, edit.after AS after
            ORDER BY name
        """, params)
        dispositions = {row["id"]: row for row in rows(db, """
            MATCH (:Revision {id:$revision})-[review:REVIEWED]->(artifact:Item)
            RETURN artifact.id AS id, review.state AS state, review.note AS note, review.time AS time
        """, params)}
        impacts = {}
        for row in rows(db, IMPACT_QUERY, params):
            nodes, links = row.pop("nodes"), row.pop("links")
            impact = impacts.setdefault(row["id"], {
                **row, "review": dispositions.get(row["id"]), "paths": [],
            })
            impact["paths"].append({"nodes": nodes, "links": links})
        ordered = sorted(impacts.values(), key=lambda row: (not row["required"], row["name"]))
        pending = sum(item["required"] and item["review"] is None for item in ordered)
        incomplete = bool(db.execute(DEPTH_QUERY, params).single()["paths"])
        total = db.execute("MATCH (a:Item) WHERE a.kind <> 'Step' RETURN count(a) AS n").single()["n"]
        missing = [step["name"] for step in changes if not any(
            path["nodes"][0]["id"] == step["id"] for item in ordered for path in item["paths"]
        )]
        return {
            "revision": revisions[0], "changes": changes, "impacts": ordered,
            "stats": {"impacts": len(ordered), "pending": pending, "catalog": total,
                      "paths": sum(len(item["paths"]) for item in ordered)},
            "coverage": {"maxHops": MAX_HOPS, "truncated": incomplete, "unmapped": missing},
            "ready": bool(changes) and pending == 0 and not incomplete and not missing,
        }

    def draft(self, payload):
        title = clean_text(payload.get("title"), 80)
        step = payload.get("step")
        after = clean_text(payload.get("after"))
        if not isinstance(step, str) or not ID_FORMAT.fullmatch(step):
            raise InputError("Select an SOP step.")
        with self.connect(write=True) as db:
            values = rows(db, """
                MATCH (s:Item {id:$step, kind:'Step'}) RETURN s.baseline AS baseline
            """, {"step": step})
            if not values:
                raise InputError("Select an SOP step.")
            baseline = values[0]["baseline"]
            if baseline == after:
                raise InputError("Change the proposed wording before analyzing.")
            fingerprint = sha256(json.dumps([title, step, after]).encode()).hexdigest()
            revision_id = "draft-" + fingerprint[:20]
            if not rows(db, "MATCH (r:Revision {id:$id}) RETURN r.id", {"id": revision_id}):
                add_revision(db, {"id": revision_id, "title": title, "site": "Local draft",
                                  "base": "Baseline", "version": "Draft", "edits": {step: after}},
                             {step: baseline})
            return self._analyze(db, revision_id)

    def review(self, revision_id, payload):
        artifact = payload.get("artifact")
        decision = payload.get("decision")
        if decision not in ("updated", "verified", "reopen") or not isinstance(artifact, str):
            raise InputError("Select a valid review action.")
        note = "" if decision == "reopen" else clean_text(payload.get("note"), 240)
        with self.connect(write=True) as db:
            analysis = self._analyze(db, revision_id)
            item = next((item for item in analysis["impacts"] if item["id"] == artifact), None)
            if item is None:
                raise InputError("This artifact is outside the revision impact.")
            params = {"revision": revision_id, "artifact": artifact, "state": decision,
                      "note": note, "time": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            if decision == "reopen":
                db.execute("""
                    MATCH (:Revision {id:$revision})-[v:REVIEWED]->(:Item {id:$artifact}) DELETE v
                """, params)
            elif not item["review"] or (item["review"]["state"], item["review"]["note"]) != (decision, note):
                db.execute("""
                    MATCH (r:Revision {id:$revision}), (a:Item {id:$artifact})
                    MERGE (r)-[review:REVIEWED]->(a)
                    SET review.state=$state, review.note=$note, review.time=$time
                """, params)
            return self._analyze(db, revision_id)
