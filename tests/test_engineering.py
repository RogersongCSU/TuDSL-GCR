"""Physical, status-propagation and reference-implementation regression tests."""
from copy import deepcopy
import hashlib
import json
import math
import unittest

from _synthetic_fixtures import fixture as load_case
from reference_values import REFERENCE
from tudsl import arch
from tudsl.validator import validate
from tudsl.repair import repair
from tudsl.workflow import run_case


def inputs(case):
    return {k: deepcopy(case[k]) for k in
            ("case_id", "inputs", "physics_assumptions", "screening_assumptions")
            if k in case}


def status_map(report):
    return {check["rule_id"]: check["status"] for check in report["checks"]}


def candidate_hash(design):
    b = json.dumps(design, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(b).hexdigest()


class TestScreening(unittest.TestCase):
    def setUp(self):
        case = load_case("SYN30-001")
        self.conditions = inputs(case)
        self.design = dict(case["initial_design"], shotcrete_grade="C30",
                           shotcrete_thickness=320, steel_arch_type="I16",
                           steel_arch_spacing=0.8, secondary_lining_thickness=500)

    def test_missing_rock_weight_blocks_load_and_displacement(self):
        cond = self.conditions
        for source in (cond, cond["inputs"], cond["physics_assumptions"]):
            for key in ("gamma_r_kNm3", "rock_unit_weight_kN_m3", "gamma_kN_m3"):
                source.pop(key, None)
        report = validate(self.design, cond)
        statuses = status_map(report)
        self.assertEqual(statuses["V3_NOMINAL_LOAD"], "NOT_EVALUATED")
        self.assertEqual(statuses["V3_DEFORMATION_REFERENCE"], "NOT_EVALUATED")
        self.assertNotEqual(report["status"], "PASS")
        self.assertFalse(report["solver_attempted"])
        self.assertEqual(report["metrics"], {})

    def test_explicitly_absent_steel_and_unknown_steel_are_distinct(self):
        design = dict(self.design, steel_arch_type="none_explicit_in_source", steel_arch_spacing=None)
        absent = validate(design, self.conditions)
        unknown = validate(dict(design, steel_arch_type=None), self.conditions)
        for rule in ("V3_ARCH_SECTION_KNOWN", "V3_ARCH_COVER_FEASIBLE", "V3_STEEL_NORMAL"):
            self.assertEqual(status_map(absent)[rule], "NOT_APPLICABLE")
            self.assertEqual(status_map(unknown)[rule], "NOT_EVALUATED")
        self.assertTrue(absent["solver_succeeded"])
        self.assertFalse(unknown["solver_attempted"])
        self.assertNotEqual(unknown["status"], "PASS")

    def test_impossible_cover_fails_before_a_solve(self):
        report = validate(dict(self.design, shotcrete_thickness=80), self.conditions)
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(status_map(report)["V3_ARCH_COVER_FEASIBLE"], "FAIL")
        self.assertEqual(status_map(report)["V3_SHOTCRETE_COMPRESSION"], "NOT_EVALUATED")
        self.assertFalse(report["solver_attempted"])

    def test_budget_of_one_keeps_failed_initial_design(self):
        seed = dict(self.design, shotcrete_thickness=80)
        before = deepcopy((seed, self.conditions))
        result = repair(seed, self.conditions, budget=1)
        self.assertEqual(before, (seed, self.conditions))
        self.assertEqual(result["complete_evaluations"], 1)
        self.assertEqual(len(result["trace"]), 1)
        self.assertEqual(result["design"], seed)
        self.assertEqual(result["validation"]["status"], "FAIL")

    def test_three_nominal_load_branches(self):
        cond = {"rock_grade": "V", "inner_width_m": 12.16, "inner_height_m": 9.37,
                "burial_depth_m": 250.0, "gamma_r_kNm3": 22.7}
        deep = arch.nominal_loads(cond)
        hq, hp = deep["hq_m"], deep["Hp_m"]
        self.assertGreater(hp, hq)
        lower = arch.nominal_loads(dict(cond, burial_depth_m=hq / 2))
        middle = arch.nominal_loads(dict(cond, burial_depth_m=(hq + hp) / 2))
        self.assertEqual(lower["branch"], "shallow_cover_below_relaxation_height")
        self.assertEqual(middle["branch"], "intermediate_shallow")
        self.assertEqual(deep["branch"], "deep")
        self.assertAlmostEqual(lower["q_kPa"], cond["gamma_r_kNm3"] * hq / 2)
        self.assertAlmostEqual(deep["q_kPa"], cond["gamma_r_kNm3"] * hq)

    def test_terminal_mesh_can_reinstate_a_passing_anchor(self):
        # A near-threshold synthetic perturbation gives a true mesh disagreement.
        case = load_case("SYN30-013")
        anchor = case["initial_design"]
        anchor["secondary_lining_thickness"] = 500
        case["physics_assumptions"]["gamma_r_kNm3"] = 27.28
        supplemental = deepcopy(anchor)
        supplemental["secondary_lining_thickness"] = 420
        supplemental["shotcrete_thickness"] = anchor["shotcrete_thickness"] + 100
        case["supplementary_design"] = supplemental
        result = run_case(case)
        self.assertEqual(result["initial_status192"], "PASS")
        self.assertEqual(result["complete_evaluations96"], 2)
        self.assertEqual(result["attempted_design"]["secondary_lining_thickness"], 420)
        self.assertEqual(result["attempted_design"]["shotcrete_thickness"], anchor["shotcrete_thickness"])
        self.assertEqual(result["attempted_status96"], "PASS")
        self.assertEqual(result["attempted_status192"], "FAIL")
        self.assertTrue(result["fallback_used"])
        self.assertEqual(result["final_design"], anchor)
        self.assertEqual(result["final_status192"], "PASS")


class TestReferenceParity(unittest.TestCase):
    """The expectations were evaluated by the independent frozen implementation."""

    reference = REFERENCE

    def test_two_mesh_responses(self):
        for ref in self.reference["assessments"]:
            case = load_case(ref["case_id"])
            with self.subTest(case=case["case_id"], mesh=ref["elements"]):
                report = validate(case["initial_design"], inputs(case), n_elements=ref["elements"])
                self.assertEqual(report["status"], ref["status"])
                self.assertEqual(status_map(report), ref["check_statuses"])
                self.assertEqual(len(report["checks"]), 14)
                self.assertEqual(report["actual_structural_solves"], 1)
                for key, value in ref["response"].items():
                    self.assertTrue(math.isclose(report["metrics"][key], value,
                                                 rel_tol=1e-6, abs_tol=1e-10), key)
                numerical = report["metrics"]["numerical"]
                self.assertTrue(numerical["contact_converged"])
                self.assertLess(numerical["relative_equation_residual"], 1e-8)
                self.assertLess(max(map(abs, numerical["force_balance_N"])), 1e-3)

    def test_native_joint_search(self):
        ref = self.reference["native_repair"]
        case = load_case(ref["case_id"])
        result = repair(case["initial_design"], inputs(case), budget=ref["budget"])
        self.assertEqual(result["validation"]["status"], ref["final_status"])
        self.assertEqual(candidate_hash(result["design"]), ref["final_candidate_hash"])
        self.assertEqual([t["candidate_sha256"] for t in result["trace"]], ref["candidate_hashes"])
        self.assertEqual([t["status"] for t in result["trace"]], ref["statuses"])
        self.assertEqual(result["complete_evaluations"], len(ref["candidate_hashes"]))
        self.assertGreater(result["complete_evaluations"], 1)
        self.assertLessEqual(result["complete_evaluations"], ref["budget"])

    def test_two_proposal_workflow(self):
        ref = self.reference["workflow"]
        case = load_case(ref["case_id"])
        before = deepcopy(case)
        result = run_case(case, budget=ref["budget"])
        self.assertEqual(before, case)
        for key in ("initial_status192", "attempted_status192", "final_status192",
                    "fallback_used", "complete_evaluations96"):
            self.assertEqual(result[key], ref[key], key)
        self.assertEqual(candidate_hash(result["final_design"]), ref["final_candidate_hash"])
        self.assertEqual(result["complete_evaluations96"], len(result["trace96"]))
        hashes = [candidate_hash(t["design"]) for t in result["trace96"]]
        self.assertEqual(hashes, ref["candidate_hashes"])
        self.assertEqual(result["final_assessment192"]["status"], ref["final_status192"])


if __name__ == "__main__":
    unittest.main()
