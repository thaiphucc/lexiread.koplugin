import copy
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.lesk.build_senses import lua
from tools.wsd.inventory_guard import validate_files, validate_inventory

ROOT = Path(__file__).resolve().parents[1]


class InventoryGuardTests(unittest.TestCase):
    def test_current_selection_matches_runtime(self):
        validate_files(ROOT / "tools/lesk/sense_selection.json", ROOT / "lexiread.koplugin/lexiread/lesk_data.lua")

    def test_changed_selection_and_runtime_are_refused(self):
        selected = {"entries": {"bank": [{"id": "id-1", "gloss": "shore"}]}}
        runtime = "return " + lua({"entries": selected["entries"]})
        validate_inventory(selected, runtime)
        altered = copy.deepcopy(selected)
        altered["entries"]["bank"][0]["gloss"] = "finance"
        with self.assertRaisesRegex(ValueError, "differ"):
            validate_inventory(altered, runtime)
        with self.assertRaisesRegex(ValueError, "differ"):
            validate_inventory(selected, runtime.replace("id-1", "id-2"))


if __name__ == "__main__":
    unittest.main()
