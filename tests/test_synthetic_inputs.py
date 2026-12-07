"""Independent checks of the sampling structure produced by the generator."""
import unittest

from _synthetic_fixtures import fixture, suite, strata


class SyntheticStrataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.strata = strata()

    def test_manifest_partition_and_fixed_depth(self):
        for cohort in ("method30", "robustness60"):
            groups = [group for group in self.strata if group["cohort"] == cohort]
            listed = [cid for group in groups for cid in group["case_ids"]]
            generated = [case["case_id"] for case in suite(cohort)]
            self.assertCountEqual(listed, generated)
        groups = [g for g in self.strata if g["cohort"] == "method30"]
        self.assertCountEqual([(g["rock_grade"], g["cover_m"]) for g in groups],
                              [("III", 250), ("IV", 35), ("IV", 250), ("V", 25), ("V", 220)])
        for g in groups:
            self.assertEqual(len(g["case_ids"]), 6)
            for cid in g["case_ids"]:
                v = fixture(cid)["inputs"]
                self.assertEqual((v["rock_grade"], v["burial_depth_m"]), (g["rock_grade"], g["cover_m"]))

    def test_independent_latin_hypercube_margins(self):
        for g in self.strata:
            rows = [fixture(cid)["inputs"] for cid in g["case_ids"]]
            for key, lo, hi in (("inner_width_m", 12., 12.4), ("inner_height_m", 9.2, 9.5)):
                with self.subTest(group=g["case_ids"][0], dimension=key):
                    self.assertTrue(all(lo < x[key] < hi for x in rows))
                    occupied = [int((x[key] - lo) / (hi - lo) * len(rows)) for x in rows]
                    self.assertCountEqual(occupied, range(len(rows)))

    def test_depth_regimes_and_near_boundary_split(self):
        groups = [g for g in self.strata if g["cohort"] == "robustness60"]
        regimes = ("low_cover", "transition", "near_boundary", "deep")
        self.assertCountEqual([(g["rock_grade"], g["cover_regime"]) for g in groups],
                              [(grade, regime) for grade in ("III", "IV", "V") for regime in regimes])
        for g in groups:
            self.assertEqual(len(g["case_ids"]), 5)
            below, above = 0, 0
            for cid in g["case_ids"]:
                row = fixture(cid)["inputs"]
                self.assertEqual(row["rock_grade"], g["rock_grade"])
                s = {"III": 3, "IV": 4, "V": 5}[row["rock_grade"]]
                hq = .45 * 2 ** (s - 1) * (1 + .1 * (row["inner_width_m"] - 5))
                hp = hq * (2 if s == 3 else 2.5)
                depth = row["burial_depth_m"]
                with self.subTest(case=cid):
                    if g["cover_regime"] == "low_cover":
                        self.assertTrue(.4 * hq <= depth <= .9 * hq)
                    elif g["cover_regime"] == "transition":
                        self.assertTrue(1.05 * hq <= depth <= .85 * hp)
                    elif g["cover_regime"] == "deep":
                        self.assertTrue(100 <= depth <= 300 and depth > hp)
                    else:
                        low = .95 * hp <= depth <= hp
                        high = 1.001 * hp <= depth <= 1.05 * hp
                        self.assertTrue(low or high)
                        below += int(low)
                        above += int(high)
            if g["cover_regime"] == "near_boundary":
                self.assertEqual((below, above), (2, 3))


if __name__ == "__main__":
    unittest.main()
