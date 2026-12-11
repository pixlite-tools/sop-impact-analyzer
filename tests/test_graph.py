import json
from pathlib import Path
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
import unittest

import relate

from graph import FIXTURE, SEED, Graph, InputError, seed_store


class GraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "test.rl"
        self.graph = Graph(self.path)
        self.graph.prepare()

    def test_store_reopens_and_uses_real_relate(self):
        self.assertTrue(FIXTURE.exists())
        with relate.connect(str(self.path), read_only=True) as db:
            count = db.execute("MATCH (:Item)-[r]->(:Item) RETURN count(r) AS n").single()["n"]
        self.assertEqual(20, count)
        self.assertEqual(17, self.graph.analyze("pump-handover")["stats"]["catalog"])

    def test_multi_hop_paths_deduplicate_artifact_and_exclude_unrelated(self):
        result = self.graph.analyze("pump-handover")
        self.assertEqual({"impacts": 7, "pending": 3, "catalog": 17, "paths": 12}, result["stats"])
        artifacts = {item["id"]:item for item in result["impacts"]}
        self.assertNotIn("materials", artifacts)
        self.assertEqual(3, len(artifacts["report"]["paths"]))
        self.assertEqual(3, len(artifacts["qa"]["paths"]))
        self.assertTrue(all(len(p["links"]) == 3 for p in artifacts["qa"]["paths"]))
        self.assertFalse(result["coverage"]["truncated"])

    def test_other_revisions_use_distinct_dependencies(self):
        closeout = self.graph.analyze("client-closeout")
        tablet = self.graph.analyze("tablet-checkout")
        self.assertEqual({"closeform", "portal", "brief", "audit"}, {i["id"] for i in closeout["impacts"]})
        self.assertEqual({"inventory", "tabletpack", "crew", "replacement"}, {i["id"] for i in tablet["impacts"]})
        with self.assertRaisesRegex(InputError, "Revision not found"):
            self.graph.analyze("missing")

    def test_new_draft_is_persisted_deduplicated_and_rejects_noop(self):
        with self.assertRaisesRegex(InputError, "Change the proposed wording"):
            self.graph.draft({"title":"Test", "step":"meter", "after":" Store one wide photo. "})
        payload = {"title":"Meter evidence", "step":"meter", "after":"Capture two evidence photos."}
        result = self.graph.draft(payload)
        revision = result["revision"]["id"]
        self.assertEqual(2, result["stats"]["impacts"])
        self.assertEqual(revision, self.graph.draft(payload)["revision"]["id"])
        reopened = Graph(self.path).analyze(revision)
        self.assertEqual("Capture two evidence photos.", reopened["changes"][0]["after"])
        self.assertEqual(1, sum(r["id"] == revision for r in self.graph.catalog()["revisions"]))

    def test_reviews_change_gate_and_are_isolated_by_revision(self):
        def review(artifact, decision="updated"):
            return self.graph.review("pump-handover", {"artifact":artifact, "decision":decision, "note":"Demo sample reviewed."})

        with self.assertRaisesRegex(InputError, "outside the revision impact"):
            review("materials")
        self.assertFalse(review("report")["ready"])
        self.assertFalse(review("training")["ready"])
        closed = review("form", decision="verified")
        self.assertTrue(closed["ready"])
        self.assertEqual(closed, review("form", decision="verified"))
        self.assertTrue(Graph(self.path).analyze("pump-handover")["ready"])
        self.assertEqual(2, self.graph.analyze("tablet-checkout")["stats"]["pending"])
        self.assertFalse(review("report", decision="reopen")["ready"])

    def test_concurrent_reviews_do_not_drop_decisions(self):
        def save(artifact):
            self.graph.review("pump-handover", {"artifact":artifact, "decision":"verified", "note":"Sample reviewed."})

        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(save, ["report", "training", "form"]))
        self.assertTrue(self.graph.analyze("pump-handover")["ready"])
        with relate.connect(str(self.path), read_only=True) as db:
            count = db.execute("MATCH (:Revision)-[r:REVIEWED]->(:Item) RETURN count(r) AS n").single()["n"]
        self.assertEqual(3, count)

    def test_depth_limit_and_unmapped_steps_keep_review_gate_on_hold(self):
        manifest = json.loads(SEED.read_text())
        manifest["links"] = [link for link in manifest["links"] if link["from"] != "archive"]
        manifest["links"].extend({"from":start, "to":end, "type":"FEEDS", "why":"Test long path."}
                                 for start,end in [("qa","materials"), ("materials","meterform")])
        extended = Path(self.temp.name) / "extended.json"
        extended.write_text(json.dumps(manifest))
        store = extended.with_suffix(".rl")
        seed_store(store, extended)
        graph = Graph(store)
        result = graph.analyze("pump-handover")
        self.assertTrue(result["coverage"]["truncated"])
        for item in result["impacts"]:
            if item["required"]:
                result = graph.review("pump-handover", {"artifact":item["id"], "decision":"verified", "note":"Reviewed."})
        self.assertEqual(0, result["stats"]["pending"])
        self.assertFalse(result["ready"])
        orphan = graph.draft({"title":"Archive change", "step":"archive", "after":"Attach a scanned receipt."})
        self.assertEqual(["Record material receipt"], orphan["coverage"]["unmapped"])
        self.assertFalse(orphan["ready"])

    def test_cycles_do_not_fabricate_impact_paths(self):
        manifest = json.loads(SEED.read_text())
        manifest["links"].append({"from":"qa", "to":"report", "type":"FEEDS", "why":"Cycle test."})
        cyclic = Path(self.temp.name) / "cyclic.json"
        cyclic.write_text(json.dumps(manifest))
        store = cyclic.with_suffix(".rl")
        seed_store(store, cyclic)
        result = Graph(store).analyze("pump-handover")
        self.assertEqual(12, result["stats"]["paths"])
        self.assertFalse(result["coverage"]["truncated"])


if __name__ == "__main__":
    unittest.main()
