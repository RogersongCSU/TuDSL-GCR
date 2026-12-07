"""Check the release inputs and the distinction between transport and completeness."""
from collections import Counter
from copy import deepcopy
import json
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator
from _synthetic_fixtures import ROOT, fixture, suite


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


class TestPublicInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        schema = load(ROOT / "schemas" / "tudsl.schema.json")
        Draft202012Validator.check_schema(schema)
        cls.validator = Draft202012Validator(schema)

    def test_two_independent_suites_and_candidates(self):
        ids, locations = set(), set()
        for folder, prefix, n in [("method30", "SYN30", 30),
                                  ("robustness60", "SYN60", 60)]:
            cases = suite(folder)
            self.assertEqual(len(cases), n)
            self.assertEqual({case["case_id"] for case in cases},
                             {f"{prefix}-{i:03d}" for i in range(1, n + 1)})
            self.assertTrue(ids.isdisjoint(c["case_id"] for c in cases))
            ids.update(c["case_id"] for c in cases)
            strata = Counter()
            for case in cases:
                with self.subTest(case=case["case_id"]):
                    inp = case["inputs"]
                    coord = tuple(inp[k] for k in ("rock_grade", "burial_depth_m",
                                                    "inner_width_m", "inner_height_m"))
                    self.assertNotIn(coord, locations)
                    locations.add(coord)
                    strata[coord[:2]] += 1
                    for key in ("initial_design", "supplementary_design"):
                        self.validator.validate(case[key])
            if n == 30:
                self.assertEqual(strata, Counter({
                    ("III", 250): 6, ("IV", 35): 6, ("IV", 250): 6,
                    ("V", 25): 6, ("V", 220): 6}))
            else:
                self.assertEqual(Counter(c["inputs"]["rock_grade"] for c in cases),
                                 {"III": 20, "IV": 20, "V": 20})

    def test_schema_rejects_extra_and_missing_keys_and_preserves_null(self):
        d = fixture("SYN30-001")["initial_design"]
        self.assertEqual(len(d), 18)
        for depth in ("top", "nested"):
            extra = deepcopy(d)
            target = extra if depth == "top" else extra["mesh"]
            target["unrecognized"] = 4
            self.assertFalse(self.validator.is_valid(extra))
        missing = deepcopy(d)
        del missing["shotcrete_grade"]
        self.assertFalse(self.validator.is_valid(missing))
        unknown = dict(d, shotcrete_grade=None)
        self.assertTrue(self.validator.is_valid(unknown))

    def test_default_seed_reproduces_the_reference_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "generated"
            subprocess.run([sys.executable, str(ROOT / "tools" / "generate_cases.py"),
                            "--output", str(dest)], check=True, capture_output=True)
            digest = hashlib.sha256()
            paths = sorted((p.relative_to(dest).as_posix(), p) for p in dest.rglob("*.json"))
            self.assertEqual(len(paths), 91)
            for name, path in paths:
                digest.update(name.encode("utf-8") + b"\x00" + hashlib.sha256(path.read_bytes()).digest())
            self.assertEqual(digest.hexdigest(),
                             "477ce337858fe43b73067b975d81f552bda19696cc8786ac9918890cf0f1f462")


if __name__ == "__main__":
    unittest.main()
