import gzip
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.wsd.inventory_v2 import build_inventory, runtime_stopwords, write_inventory
from tools.wsd.score_v2 import runtime_normalizer_sha256
from tools.wsd.weights_v2 import build_weights, write_weights


class WeightV2Tests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.source = Path(self.directory.name) / "wordnet.xml.gz"
        xml = ('<LexicalResource><Lexicon><LexicalEntry>'
               '<Lemma writtenForm="bank" partOfSpeech="n"/><Sense id="s1" synset="n1"/>'
               '</LexicalEntry><Synset id="n1" partOfSpeech="n"><Definition>wind river</Definition></Synset>'
               '<Synset id="n2" partOfSpeech="n"><Definition>wind money</Definition></Synset>'
               '</Lexicon></LexicalResource>')
        self.source.write_bytes(gzip.compress(xml.encode("utf-8"), mtime=0))
        digest = hashlib.sha256(self.source.read_bytes()).hexdigest()
        self.inventory = build_inventory(self.source, digest, {"bank": {"headword": "bank", "aliases": []}},
                                         runtime_stopwords(), runtime_normalizer_sha256())

    @staticmethod
    def normalize_process(command, *, input, text, encoding, capture_output, check):
        class Result:
            stdout = input
        return Result()

    def weights(self):
        with patch("tools.wsd.idf.subprocess.run", side_effect=self.normalize_process):
            return build_weights(self.source, self.inventory, "synthetic-luajit")

    def test_weights_derive_from_pinned_source_definitions(self):
        weights = self.weights()
        self.assertEqual(weights["schema"], "lexiread-wsd-weights-v2")
        self.assertEqual(weights["inventory_id"], self.inventory["inventory_id"])
        self.assertEqual(weights["generation_source_sha256"], self.inventory["generation_source_sha256"])
        self.assertEqual(weights["document_count"], 2)
        self.assertEqual(weights["values"]["wind"], 0.0)
        self.assertAlmostEqual(weights["values"]["river"], 0.69314718, places=8)
        self.assertEqual(weights, self.weights())

    def test_changed_source_or_normalizer_fails(self):
        self.source.write_bytes(self.source.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "source.*hash"):
            self.weights()

    def test_different_runtime_normalizer_is_rejected(self):
        with patch("tools.wsd.weights_v2.runtime_normalizer_sha256", return_value="b" * 64):
            with self.assertRaisesRegex(ValueError, "normalizer.*hash"):
                self.weights()

    def test_combined_device_budget_and_no_overwrite(self):
        inventory_file = Path(self.directory.name) / "inventory.lua"
        weights_file = Path(self.directory.name) / "weights.lua"
        inventory_hash = write_inventory(inventory_file, self.inventory)
        weights = self.weights()
        with self.assertRaisesRegex(ValueError, "budget"):
            write_weights(weights_file, weights, inventory=self.inventory, inventory_file=inventory_file,
                          inventory_sha256=inventory_hash, budget_bytes=10)
        write_weights(weights_file, weights, inventory=self.inventory, inventory_file=inventory_file,
                      inventory_sha256=inventory_hash, budget_bytes=100000)
        with self.assertRaises(FileExistsError):
            write_weights(weights_file, weights, inventory=self.inventory, inventory_file=inventory_file,
                          inventory_sha256=inventory_hash, budget_bytes=100000)

    def test_budget_rejects_combined_files_when_each_fits_alone(self):
        inventory_file = Path(self.directory.name) / "inventory.lua"
        first = Path(self.directory.name) / "weights.lua"
        inventory_hash = write_inventory(inventory_file, self.inventory)
        weights = self.weights()
        write_weights(first, weights, inventory=self.inventory, inventory_file=inventory_file,
                      inventory_sha256=inventory_hash)
        budget = max(inventory_file.stat().st_size, first.stat().st_size)
        with self.assertRaisesRegex(ValueError, "budget"):
            write_weights(Path(self.directory.name) / "second.lua", weights, inventory=self.inventory,
                          inventory_file=inventory_file, inventory_sha256=inventory_hash, budget_bytes=budget)

    def test_wrong_inventory_artifact_cannot_be_relabelled(self):
        inventory_file = Path(self.directory.name) / "wrong.lua"
        inventory_file.write_bytes(b"return {}\\n")
        wrong_hash = hashlib.sha256(inventory_file.read_bytes()).hexdigest()
        with self.assertRaisesRegex(ValueError, "inventory artifact"):
            write_weights(Path(self.directory.name) / "weights.lua", self.weights(), inventory=self.inventory,
                          inventory_file=inventory_file, inventory_sha256=wrong_hash)


if __name__ == "__main__":
    unittest.main()
