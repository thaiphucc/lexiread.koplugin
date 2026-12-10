#!/usr/bin/env python3
"""Bind reviewer-facing sense IDs and glosses to the generated Lua inventory."""
import json
import re
from pathlib import Path

STRING = r'"(?:\\.|[^"\\])*"'
ENTRY = re.compile(r'^        \[(' + STRING + r')\] = \{ (.*?)^\} \},$', re.MULTILINE | re.DOTALL)
SENSE = re.compile(r'\["gloss"\] = (' + STRING + r'),\s*\["id"\] = (' + STRING + r'),')


def validate_inventory(selection, runtime_text):
    entries = {}
    for match in ENTRY.finditer(runtime_text):
        lemma = json.loads(match.group(1))
        if lemma in entries:
            raise ValueError(f"Duplicate runtime lemma: {lemma}")
        entries[lemma] = [{"id": json.loads(identifier), "gloss": json.loads(gloss)}
                          for gloss, identifier in SENSE.findall(match.group(2))]
    expected = {lemma: [{"id": row["id"], "gloss": row["gloss"].strip()} for row in senses]
                for lemma, senses in selection["entries"].items()}
    if entries != expected:
        raise ValueError("Reviewer sense IDs or glosses differ from the frozen Lua inventory")
    return entries


def validate_files(selection, runtime):
    return validate_inventory(json.loads(Path(selection).read_text(encoding="utf-8")),
                              Path(runtime).read_text(encoding="utf-8"))
