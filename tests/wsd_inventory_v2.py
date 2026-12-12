import gzip
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.inventory_v2 import (build_inventory, evaluated_coverage, inventory_stats, require_private_metadata,
                                    runtime_stopwords, validate_inventory_bundle, write_inventory, write_inventory_bundle)
from tools.wsd.score_v2 import runtime_normalizer_sha256


class InventoryV2Tests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / "wordnet.xml.gz"
        senses = "".join(f'<Sense id="sense-{n}" synset="synset-{n}"/>' for n in range(5))
        senses += '<Sense id="sense-alias" synset="synset-0"/>'
        synsets = "".join(
            f'<Synset id="synset-{n}" partOfSpeech="n"><Definition>'
            f'{"long explanation " * 20 if n == 4 else f"meaning {n} of breeze"}'
            f'</Definition></Synset>' for n in range(5)
        )
        other = '<LexicalEntry><Lemma writtenForm="breeze" partOfSpeech="n"/><Sense id="other" synset="other-synset"/></LexicalEntry>'
        other += '<Synset id="other-synset" partOfSpeech="n"><Definition>unrelated meaning</Definition></Synset>'
        xml = f'<LexicalResource><Lexicon><LexicalEntry><Lemma writtenForm="zephyr" partOfSpeech="n"/>{senses}</LexicalEntry>{other}{synsets}</Lexicon></LexicalResource>'
        self.source.write_bytes(gzip.compress(xml.encode("utf-8"), mtime=0))
        self.digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.normalizer = runtime_normalizer_sha256()
        self.stopwords = runtime_stopwords()

    def build(self, **kwargs):
        return build_inventory(self.source, self.digest, {"zephyr": {"headword": "zephyr", "aliases": ["zephyrs"]}},
                               self.stopwords, self.normalizer, display_glosses={"sense-4": "approved short meaning"}, **kwargs)

    def test_new_lemma_keeps_all_five_source_senses(self):
        inventory = self.build()
        self.assertEqual(inventory["schema"], "lexiread-lesk-runtime-v2")
        self.assertEqual([item["id"] for item in inventory["entries"]["zephyr"]], [f"sense-{n}" for n in range(5)])
        self.assertEqual(inventory["entries"]["zephyr"][0]["gloss"], "meaning 0 of breeze")
        self.assertEqual(inventory["entries"]["zephyr"][0]["source_ids"], ["sense-0", "sense-alias"])
        self.assertEqual(inventory["aliases"]["zephyrs"], "zephyr")
        self.assertEqual(inventory["source_sha256"], self.digest)
        self.assertEqual(len(inventory["generation_source_sha256"]), 64)
        self.assertNotEqual(inventory["generation_source_sha256"], self.digest)
        self.assertIn("breeze", inventory["entries"]["zephyr"][0]["signature"])
        self.assertEqual(inventory["normalizer_sha256"], self.normalizer)
        self.assertEqual(inventory, self.build())

    def test_long_definition_uses_approved_display_without_truncation(self):
        sense = self.build()["entries"]["zephyr"][4]
        self.assertGreater(len(sense["source_definition"].encode("utf-8")), 160)
        self.assertEqual(sense["gloss"], "approved short meaning")
        self.assertEqual(sense["display_source"], "approved")

    def test_long_definition_without_approved_gloss_is_reported_missing(self):
        groups = {"zephyr": {"headword": "zephyr", "aliases": []}}
        inventory = build_inventory(self.source, self.digest, groups, self.stopwords, self.normalizer)
        self.assertEqual(len(inventory["entries"]["zephyr"]), 4)
        self.assertEqual(inventory["omitted_senses"][0]["reason"], "missing_bounded_display")
        self.assertEqual(inventory["omitted_senses"][0]["id"], "sense-4")

    def test_unpaintable_approved_gloss_is_rejected(self):
        groups = {"zephyr": {"headword": "zephyr", "aliases": []}}
        with self.assertRaisesRegex(ValueError, "unpaintable"):
            build_inventory(self.source, self.digest, groups, self.stopwords, self.normalizer,
                            display_glosses={"sense-4": "unfinished..."})

    def test_approved_gloss_with_control_character_is_rejected(self):
        groups = {"zephyr": {"headword": "zephyr", "aliases": []}}
        with self.assertRaisesRegex(ValueError, "control"):
            build_inventory(self.source, self.digest, groups, self.stopwords, self.normalizer,
                            display_glosses={"sense-4": "approved\x00text"})

    def test_control_character_in_alias_is_rejected(self):
        groups = {"zephyr": {"headword": "zephyr", "aliases": ["zephyr\x00s"]}}
        with self.assertRaisesRegex(ValueError, "alias"):
            build_inventory(self.source, self.digest, groups, self.stopwords, self.normalizer)

    def test_inventory_stats_distinguish_selected_and_covered_headwords(self):
        stats = inventory_stats({"entries": {"empty": [], "full": [{"id": "one"}]}})
        self.assertEqual(stats["selected_lemmas"], 2)
        self.assertEqual(stats["candidate_lemmas"], 1)

    def test_wrong_source_hash_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "source.*hash"):
            build_inventory(self.source, "0" * 64, {"zephyr": {"headword": "zephyr", "aliases": []}}, self.stopwords, self.normalizer)

    def test_runtime_normalizer_and_stopwords_must_match(self):
        groups = {"zephyr": {"headword": "zephyr", "aliases": []}}
        wrong = "0" * 64 if self.normalizer != "0" * 64 else "1" * 64
        with self.assertRaisesRegex(ValueError, "normalizer.*hash"):
            build_inventory(self.source, self.digest, groups, self.stopwords, wrong)
        with self.assertRaisesRegex(ValueError, "stopwords.*mismatch"):
            build_inventory(self.source, self.digest, groups, [], self.normalizer)

    def test_requested_missing_lemma_is_not_silently_dropped(self):
        with self.assertRaisesRegex(ValueError, "missing"):
            build_inventory(self.source, self.digest, {"absent": {"headword": "absent", "aliases": []}}, self.stopwords, self.normalizer)

    def test_alias_that_is_another_source_headword_is_ambiguous(self):
        groups = {"zephyr": {"headword": "zephyr", "aliases": ["breeze"]}}
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            build_inventory(self.source, self.digest, groups, self.stopwords, self.normalizer)

    def test_source_lemma_and_synset_pos_must_agree(self):
        xml = ('<LexicalResource><Lexicon><LexicalEntry><Lemma writtenForm="bank" partOfSpeech="n"/>'
               '<Sense id="bank-1" synset="synset-1"/></LexicalEntry>'
               '<Synset id="synset-1" partOfSpeech="v"><Definition>to rely</Definition></Synset>'
               '</Lexicon></LexicalResource>')
        self.source.write_bytes(gzip.compress(xml.encode("utf-8"), mtime=0))
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "part.of.speech"):
            build_inventory(self.source, digest, {"bank": {"headword": "bank", "aliases": []}}, self.stopwords, self.normalizer)

    def test_device_export_rejects_oversize_and_overwrite(self):
        output = Path(self.directory.name) / "inventory.lua"
        with self.assertRaisesRegex(ValueError, "budget"):
            write_inventory(output, self.build(), budget_bytes=10)
        write_inventory(output, self.build(), budget_bytes=100000)
        with self.assertRaises(FileExistsError):
            write_inventory(output, self.build(), budget_bytes=100000)

    def test_failed_publication_does_not_leave_partial_inventory(self):
        output = Path(self.directory.name) / "interrupted.lua"
        with patch("tools.wsd.inventory_v2.os.link", side_effect=OSError("publication failed")):
            with self.assertRaisesRegex(OSError, "publication failed"):
                write_inventory(output, self.build())
        self.assertFalse(output.exists())

    def test_bundle_stage_failure_does_not_publish_runtime_artifact(self):
        output = Path(self.directory.name) / "inventory.lua"
        metadata = Path(self.directory.name) / "missing" / "metadata.json"
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", Path(self.directory.name)):
            with self.assertRaises(FileNotFoundError):
                write_inventory_bundle(output, metadata, self.build())
        self.assertFalse(output.exists())

    def test_bundle_second_publish_failure_removes_own_first_link(self):
        output = Path(self.directory.name) / "inventory.lua"
        metadata = Path(self.directory.name) / "metadata.json"
        real_link = os.link
        def link(source, destination):
            if Path(destination) == metadata:
                raise OSError("metadata publication failed")
            real_link(source, destination)
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", Path(self.directory.name)):
            with patch("tools.wsd.inventory_v2.os.link", side_effect=link):
                with self.assertRaisesRegex(OSError, "metadata publication failed"):
                    write_inventory_bundle(output, metadata, self.build())
        self.assertFalse(output.exists())
        self.assertFalse(metadata.exists())

    def test_bundle_requires_completion_marker_and_private_metadata(self):
        output = Path(self.directory.name) / "inventory.lua"
        metadata = Path(self.directory.name) / "metadata.json"
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", Path(self.directory.name)):
            write_inventory_bundle(output, metadata, self.build())
            inventory, evidence = validate_inventory_bundle(output, metadata, with_evidence=True)
            self.assertEqual(inventory["schema"], "lexiread-lesk-runtime-v2")
            self.assertEqual(evidence["runtime_sha256"], hashlib.sha256(output.read_bytes()).hexdigest())
            Path(str(output) + ".complete.json").unlink()
            with self.assertRaisesRegex(ValueError, "completion"):
                validate_inventory_bundle(output, metadata)

    def test_bundle_rejects_runtime_from_different_metadata(self):
        output = Path(self.directory.name) / "inventory.lua"
        metadata = Path(self.directory.name) / "metadata.json"
        marker = Path(str(output) + ".complete.json")
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", Path(self.directory.name)):
            write_inventory_bundle(output, metadata, self.build())
            output.write_bytes(b"return {}\n")
            envelope = json.loads(marker.read_text(encoding="utf-8"))
            envelope["runtime_sha256"] = hashlib.sha256(output.read_bytes()).hexdigest()
            marker.write_text(json.dumps(envelope), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "serialization"):
                validate_inventory_bundle(output, metadata)

    def test_bundle_refuses_metadata_outside_private_root(self):
        private = Path(self.directory.name) / "private"
        private.mkdir()
        with patch("tools.wsd.inventory_v2.PRIVATE_ROOT", private):
            with self.assertRaisesRegex(ValueError, "inside"):
                write_inventory_bundle(Path(self.directory.name) / "inventory.lua",
                                       Path(self.directory.name) / "outside.json", self.build())

    def test_private_metadata_must_be_inside_existing_directory(self):
        private = Path(self.directory.name) / "private"
        private.mkdir()
        with self.assertRaisesRegex(ValueError, "inside"):
            require_private_metadata(private, private)

    def test_private_root_redirect_is_rejected(self):
        public = Path(self.directory.name) / "public"
        public.mkdir()
        private = Path(self.directory.name) / "private"
        try:
            private.symlink_to(public, target_is_directory=True)
        except OSError as error:
            self.skipTest(f"directory symlink unavailable: {error}")
        with self.assertRaisesRegex(ValueError, "redirect"):
            require_private_metadata(private / "inventory.json", private)

    @staticmethod
    def report(rows, inventory):
        return {"phase": 2, "split": "final", "inventory_id": inventory["inventory_id"],
                "evaluation_universe": {"schema": "lexiread-wsd-evaluation-universe-v2",
                                        "denominator": len(rows), "cases": rows,
                                        "case_ids": [row["occurrence_id"] for row in rows]}}

    def test_coverage_counts_only_paired_cases_with_inventory_senses(self):
        inventory = self.build()
        rows = [
            {"occurrence_id": "one", "lemma": "zephyr", "candidate_lemma": "zephyr"},
            {"occurrence_id": "two", "lemma": "zephyr", "candidate_lemma": "zephyr"},
            {"occurrence_id": "three", "lemma": "other", "surface": "Zephyrs", "candidate_lemma": "zephyr"},
            {"occurrence_id": "four", "lemma": "unknown", "candidate_lemma": None},
        ]
        report = self.report(rows, inventory)
        result = evaluated_coverage(report, inventory, minimum=1)
        self.assertEqual(result["distinct_lemmas"], 1)
        self.assertEqual(result["covered_occurrences"], 3)
        with self.assertRaisesRegex(ValueError, "coverage"):
            evaluated_coverage(report, inventory, minimum=2)

    def test_few_thousand_coverage_requires_evaluated_lemmas(self):
        inventory = {"inventory_id": "synthetic", "aliases": {},
                     "entries": {f"word-{n}": [{"id": str(n)}] for n in range(2000)}}
        rows = [{"occurrence_id": str(n), "lemma": f"word-{n}", "candidate_lemma": f"word-{n}"} for n in range(2000)]
        with self.assertRaisesRegex(ValueError, "coverage"):
            evaluated_coverage(self.report(rows[:-1], inventory), inventory, minimum=2000)
        result = evaluated_coverage(self.report(rows, inventory), inventory, minimum=2000)
        self.assertEqual(result["distinct_lemmas"], 2000)

    def test_coverage_rejects_mismatched_inventory_and_nonfinal_report(self):
        inventory = self.build()
        report = self.report([{"occurrence_id": "one", "lemma": "zephyr", "candidate_lemma": "zephyr"}], inventory)
        report["inventory_id"] = "wrong"
        with self.assertRaisesRegex(ValueError, "inventory"):
            evaluated_coverage(report, inventory, minimum=1)
        report["inventory_id"] = inventory["inventory_id"]
        report["split"] = "development"
        with self.assertRaisesRegex(ValueError, "final"):
            evaluated_coverage(report, inventory, minimum=1)


if __name__ == "__main__":
    unittest.main()
