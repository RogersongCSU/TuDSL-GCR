"""Source-guided joint section repair with a counted full-evaluation budget.

Use current internal forces to screen a finite section catalogue. Assess
every selected candidate with all fourteen checks before returning a result.
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from collections import Counter
from copy import deepcopy
from functools import lru_cache
from statistics import median

import numpy as np

from . import arch as mechanics
from . import certified_pairs
from .validator import validate

VERSION = "tudsl-joint-repair-1"
ABSENT = mechanics.ABSENT
GRADES = list(mechanics.SHOTCRETE)
ARCHES = list(mechanics.STEEL_SECTIONS)
NUMERIC_PATHS = [
    "shotcrete_thickness",
    "bolt_diameter",
    "bolt_length",
    "bolt_spacing.circumferential_m",
    "bolt_spacing.longitudinal_m",
    "steel_arch_spacing",
    "secondary_lining_thickness",
    "invert_thickness",
]
DEFAULT_SPACINGS = (0.5, 0.6, 0.75, 0.8, 1.0, 1.2)
NUMERICAL_RESERVE = 0.98


def get(x, path):
    for k in path.split("."):
        if not isinstance(x, dict):
            return None
        x = x.get(k)
    return x


def put(x, path, value):
    keys = path.split(".")
    for k in keys[:-1]:
        if not isinstance(x.get(k), dict):
            x[k] = {}
        x = x[k]
    x[keys[-1]] = deepcopy(value)


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def fp(x):
    return hashlib.sha256(
        json.dumps(
            x,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def source_design(record):
    return record.get("design", record.get("parameters", {}))


def relevant_references(references, conditions):
    inp = conditions.get("inputs", conditions)
    grade = mechanics.normalize_grade(inp.get("rock_grade"))
    refs = []
    seen = set()
    for r in references or []:
        d = source_design(r)
        rg = mechanics.normalize_grade(
            r.get("conditions", {}).get("rock_grade", d.get("rock_grade"))
        )
        if rg != grade:
            continue
        family = r.get(
            "family_id", r.get("design_family_id", r.get("id", r.get("record_id")))
        )
        if family in seen:
            continue
        seen.add(family)
        refs.append(d)
    return refs


def typical(refs, path, default):
    values = [get(r, path) for r in refs]
    values = [v for v in values if v is not None]
    if not values:
        return deepcopy(default)
    if all(number(v) for v in values):
        return float(median(values))
    labels = [json.dumps(v, ensure_ascii=False, sort_keys=True) for v in values]
    c = Counter(labels)
    return json.loads(min(c, key=lambda s: (-c[s], s)))


def constructive_proposal(seed, conditions, references):
    """Fill a candidate from allowed training evidence and declared design defaults.

    Defaults are design choices, not imputed geology or observed source truth.
    Independent physical input conditions are never invented or changed here.
    """
    d = deepcopy(seed) if isinstance(seed, dict) else {}
    inputs = conditions.get("inputs", conditions)
    refs = relevant_references(references, conditions)
    chosen_grade = mechanics.normalize_grade(
        inputs.get("rock_grade", d.get("rock_grade"))
    )
    defaults = {
        "support_type": "PROPOSAL-" + str(chosen_grade) + "-" + fp(inputs)[:8],
        "rock_grade": chosen_grade,
        "shotcrete_grade": "C25",
        "shotcrete_thickness": 150,
        "bolt_type": "药卷锚杆",
        "bolt_diameter": 22,
        "bolt_length": 3.0,
        "bolt_spacing.circumferential_m": 1.0,
        "bolt_spacing.longitudinal_m": 1.0,
        "steel_arch_type": ABSENT,
        "steel_arch_spacing": 1.0,
        "mesh.diameter_mm": 8,
        "mesh.circumferential_spacing_m": 0.2,
        "mesh.longitudinal_spacing_m": 0.2,
        "mesh.layers": 1,
        "secondary_lining_grade": "C30",
        "secondary_lining_thickness": 350,
        "invert_type": ABSENT,
        "invert_grade": "C30",
        "invert_thickness": 350,
        "pre_support.present": False,
        "pre_support.components": [],
        "excavation_method": "台阶法",
    }
    edits = []
    for path, default in defaults.items():
        old = get(d, path)
        invalid = old is None or isinstance(old, str) and not old.strip()
        if path in NUMERIC_PATHS:
            invalid = not number(old) or old <= 0
        if invalid:
            val = typical(refs, path, default)
            if path in NUMERIC_PATHS and (not number(val) or val <= 0):
                val = default
            put(d, path, val)
            edits.append(
                {
                    "path": path,
                    "value": val,
                    "kind": "training_reference_or_declared_catalogue_proposal",
                }
            )
    if chosen_grade in mechanics.ROCK_REFERENCE:
        d["rock_grade"] = chosen_grade
    for key in ["shotcrete_grade", "secondary_lining_grade", "invert_grade"]:
        if isinstance(d.get(key), str):
            d[key] = d[key].strip().upper().replace(" ", "")
    if d.get("shotcrete_grade") not in GRADES:
        d["shotcrete_grade"] = typical(refs, "shotcrete_grade", "C25")
        if d["shotcrete_grade"] not in GRADES:
            d["shotcrete_grade"] = "C25"
    arch = mechanics.normalize_arch(d.get("steel_arch_type"))
    if arch not in [ABSENT, *ARCHES]:
        arch = typical(refs, "steel_arch_type", "I16")
        arch = mechanics.normalize_arch(arch)
        if arch not in [ABSENT, *ARCHES]:
            arch = "I16"
    d["steel_arch_type"] = arch
    if arch == ABSENT:
        d["steel_arch_spacing"] = None
    if d.get("invert_type") == ABSENT:
        d["invert_grade"] = None
        d["invert_thickness"] = None
    pre = d.get("pre_support")
    if isinstance(pre, dict) and pre.get("present") is False:
        pre["components"] = []
    # Preserve all explicitly supplied design conditions (including absence).
    for k, v in inputs.items():
        if (
            k in set(defaults) | {"bolt_spacing", "mesh", "pre_support"}
            and v is not None
        ):
            d[k] = deepcopy(v)
    if not isinstance(d.get("support_type"), str) or d[
        "support_type"
    ].strip().lower() in {
        "drill_blast_main_bore",
        "main_bore",
        "main tunnel",
        "钻爆法主洞",
        "主洞",
        "钻爆法隧道",
    }:
        d["support_type"] = defaults["support_type"]
    mesh = d.get("mesh", {})
    if not isinstance(mesh, dict):
        mesh = {}
        d["mesh"] = mesh
    if not number(mesh.get("diameter_mm")) or mesh["diameter_mm"] < 6:
        mesh["diameter_mm"] = 6
    if mesh.get("layers") not in [1, 2] or isinstance(mesh.get("layers"), bool):
        mesh["layers"] = 1
    lower = max(50, 80 if mesh["layers"] == 1 else 150)
    if d["steel_arch_type"] in ARCHES:
        lower = max(
            lower,
            math.ceil(mechanics.STEEL_SECTIONS[d["steel_arch_type"]]["height_m"] * 1000)
            + (80 if conditions.get("lining_system") == "single" else 60),
        )
    if not number(d.get("shotcrete_thickness")) or d["shotcrete_thickness"] < lower:
        d["shotcrete_thickness"] = lower
    return d, edits


@lru_cache(maxsize=24)
def catalogue(spacings, lining_system, thickness_max_mm):
    rows = []
    for grade in GRADES:
        for arch in [ABSENT, *ARCHES]:
            for spacing in [None] if arch == ABSENT else spacings:
                for t in range(50, thickness_max_mm + 1, 10):
                    d = {
                        "shotcrete_grade": grade,
                        "shotcrete_thickness": t,
                        "steel_arch_type": arch,
                        "steel_arch_spacing": spacing,
                    }
                    try:
                        s = mechanics.section_properties(d, lining_system)
                    except mechanics.MechanicsError:
                        continue
                    rows.append((d, s))
    return rows


def structural_materials(report):
    r = report.get("metrics", {})
    if not r:
        return None
    s = r["section"]
    L = r["analytic_arch_length_m"]
    return {
        "shotcrete_volume_m3_per_m": s["concrete_area_m2"] * L,
        "steel_mass_kg_per_m": s["steel_area_per_m_m2"] * L * 7850,
        "shotcrete_grade": s["concrete_grade"],
        "thickness_mm": s["t_m"] * 1000,
    }


def _reference_distance(design, refs, seed):
    # Fixed comparison scales for the reference-distance term.
    targets = {
        p: typical(refs, p, get(seed, p))
        for p in [
            "shotcrete_thickness",
            "steel_arch_spacing",
            "steel_arch_type",
            "shotcrete_grade",
        ]
    }
    terms = []
    for p, v in targets.items():
        x = get(design, p)
        if v is None:
            continue
        if p == "shotcrete_thickness" and number(v):
            terms.append(abs(x - v) / 100)
        elif p == "steel_arch_spacing" and number(v):
            terms.append(2.0 if x is None else abs(x - v) / 0.5)
        elif p == "shotcrete_grade":
            terms.append(
                abs(GRADES.index(x) - GRADES.index(v)) if v in GRADES else float(x != v)
            )
        else:
            terms.append(float(x != v))
    return sum(terms) / max(1, len(terms))


def _proposal_candidates(
    response, seed, conditions, references, seen, margin, selection, allow_fallback=True
):
    refs = relevant_references(references, conditions)
    spacings = set(DEFAULT_SPACINGS)
    for r in refs:
        v = r.get("steel_arch_spacing")
        if number(v) and 0.5 <= v <= 1.2:
            spacings.add(round(v, 6))
    locked_spacing = conditions.get("inputs", conditions).get("steel_arch_spacing")
    if number(locked_spacing) and locked_spacing > 0:
        spacings.add(float(locked_spacing))
    current = seed.get("steel_arch_spacing")
    if number(current) and 0.5 <= current <= 1.2:
        spacings.add(round(current, 6))
    lining = conditions.get("lining_system", "composite")
    rows = catalogue(tuple(sorted(spacings)), lining, 800)
    N = np.asarray(response["actions"]["N_N"])
    M = np.asarray(response["actions"]["M_Nm"])
    locked = conditions.get("inputs", conditions)
    retained = []
    for d, s in rows:
        # Joint sizing preserves an already proposed structural support component.
        # A low-weight material objective must not delete the steel arch system.
        if (
            mechanics.normalize_arch(seed.get("steel_arch_type")) in ARCHES
            and d["steel_arch_type"] == ABSENT
        ):
            continue
        if any(k in locked and locked[k] is not None and locked[k] != d[k] for k in d):
            continue
        retained.append((d, s))
    if not retained:
        return None, {"screened": 0}
    # Vectorize current-action section screening, without a structural solve.
    # Acceptance below still requires the complete fresh validator calculation.
    ea = np.array([s["EA_N"] for d, s in retained])
    ei = np.array([s["EI_Nm2"] for d, s in retained])
    ec = np.array([s["E_c_Pa"] for d, s in retained])
    fc = np.array([s["fc_Pa"] for d, s in retained])
    eps = N[None, :] / ea[:, None]
    kap = M[None, :] / ei[:, None]
    comp = np.zeros(len(retained))
    steel = np.zeros(len(retained))
    for side in range(2):
        zc = np.array([s["concrete_fibers_m"][side] for d, s in retained])
        comp = np.maximum(
            comp, -np.min(ec[:, None] * (eps + kap * zc[:, None]), axis=1) / fc
        )
        zs = np.array(
            [
                s["steel_fibers_m"][side] if s["steel_fibers_m"] is not None else 0.0
                for d, s in retained
            ]
        )
        es = np.array(
            [
                s["E_s_Pa"] if s["steel_fibers_m"] is not None else 0.0
                for d, s in retained
            ]
        )
        steel = np.maximum(
            steel,
            np.max(np.abs(es[:, None] * (eps + kap * zs[:, None])), axis=1)
            / mechanics.STEEL_LIMIT_PA,
        )
    peaks = np.maximum(
        np.maximum(comp, steel),
        response["deformation_utilization"] * response["section"]["EI_Nm2"] / ei,
    )
    targets = {
        p: typical(refs, p, get(seed, p))
        for p in [
            "shotcrete_thickness",
            "steel_arch_spacing",
            "steel_arch_type",
            "shotcrete_grade",
        ]
    }
    stats = []
    for idx, (d, s) in enumerate(retained):
        peak = float(peaks[idx])
        terms = []
        for p, v in targets.items():
            x = d[p]
            if v is None:
                continue
            if p == "shotcrete_thickness" and number(v):
                terms.append(abs(x - v) / 100)
            elif p == "steel_arch_spacing" and number(v):
                terms.append(2.0 if x is None else abs(x - v) / 0.5)
            elif p == "shotcrete_grade":
                terms.append(
                    abs(GRADES.index(x) - GRADES.index(v))
                    if v in GRADES
                    else float(x != v)
                )
            else:
                terms.append(float(x != v))
        ref = sum(terms) / max(1, len(terms))
        edit = (
            abs(d["shotcrete_thickness"] - seed["shotcrete_thickness"]) / 100
            + float(d["steel_arch_type"] != seed["steel_arch_type"])
            + abs(
                GRADES.index(d["shotcrete_grade"])
                - GRADES.index(seed["shotcrete_grade"])
            )
        )
        seedspacing = seed.get("steel_arch_spacing")
        if number(d["steel_arch_spacing"]) and number(seedspacing):
            edit += abs(d["steel_arch_spacing"] - seedspacing) / 0.5
        # Material and reference scores affect proposal ranking only.
        if selection == "reference":
            cost = ref + 0.15 * edit
        elif selection == "material":
            cost = (
                s["concrete_area_m2"] / 0.25
                + s["steel_area_per_m_m2"] / 0.006
                + 0.15 * ref
                + 0.05 * edit
            )
        else:
            raise ValueError("Unknown candidate selection policy")
        score = (
            0 if peak <= margin else 1,
            cost if peak <= margin else peak,
            cost,
            peak,
            d["shotcrete_thickness"],
            d["steel_arch_type"],
            str(d["steel_arch_spacing"]),
            d["shotcrete_grade"],
        )
        stats.append((score, peak, ref, edit))
    if not allow_fallback and not any(v[0][0] == 0 for v in stats):
        return None, {
            "screened": len(stats),
            "stop_reason": "no_catalogue_candidate_has_predicted_capacity_reserve",
        }
    for i in sorted(range(len(stats)), key=lambda k: stats[k][0]):
        if not allow_fallback and stats[i][0][0] != 0:
            continue
        change = deepcopy(seed)
        change.update(retained[i][0])
        if fp(change) in seen:
            continue
        score, peak, ref, edit = stats[i]
        return change, {
            "screened": len(stats),
            "predicted_peak_utilization": peak,
            "capacity_fallback": score[0] != 0,
            "margin": margin,
            "reference_distance": ref,
            "edit_proxy": edit,
            "selection": selection,
            "screening_is_acceptance": False,
        }
    return None, {"screened": len(stats)}


def _legacy_step(design, report, conditions, references):
    d = deepcopy(design)
    r = report.get("metrics", {})
    thicken = False
    if not r:
        return None
    if r["concrete_compression_utilization"] > 1:
        current = GRADES.index(d["shotcrete_grade"])
        stress = r["concrete_compression_Pa"]
        levels = [
            g for g in GRADES[current:] if mechanics.SHOTCRETE[g]["fc_Pa"] >= stress
        ]
        d["shotcrete_grade"] = levels[0] if levels else "C40"
        thicken = not levels
    if (
        r.get("steel_normal_utilization") is not None
        and r["steel_normal_utilization"] > 1
    ):
        vals = [
            v.get("steel_arch_spacing")
            for v in relevant_references(references, conditions)
        ]
        vals = [float(x) for x in vals if number(x) and x > 0]
        lower = min(vals) if vals else None
        old = d.get("steel_arch_spacing")
        if lower is not None and number(old) and old > lower + 1e-12:
            d["steel_arch_spacing"] = max(lower, old * 0.9)
        else:
            thicken = True
    if r["deformation_utilization"] > 1:
        thicken = True
    if thicken:
        d["shotcrete_thickness"] = math.ceil(d["shotcrete_thickness"] * 1.1 - 1e-12)
    return d


def repair(
    seed,
    conditions,
    references=(),
    *,
    budget=11,
    mode="joint",
    selection="material",
    refine_steps=2,
):
    """Return the selected evaluated design, its report, and the search history.

    Each distinct candidate incurs one 96-element, 14-check evaluation.
    A candidate can remain FAIL or NOT_EVALUATED at budget exhaustion.
    The budget is local to this call and includes its initial candidate.
    References, when supplied, must already be filtered to permitted records.
    """
    if not isinstance(budget, int) or isinstance(budget, bool) or budget < 1:
        raise ValueError("budget must be a positive integer")
    if (
        not isinstance(refine_steps, int)
        or isinstance(refine_steps, bool)
        or refine_steps < 0
    ):
        raise ValueError("refine_steps must be a nonnegative integer")
    if selection not in ("material", "reference"):
        raise ValueError("Unknown candidate selection policy")
    if mode not in ["joint", "legacy", "construction"]:
        raise ValueError("Unknown repair mode")
    started = time.perf_counter()
    seen = set()
    trace = []
    reports = []
    best = None
    screening_events = []
    pairing_events = []
    rejected_pair_keys = set()

    def peak(r):
        mm = r.get("metrics", {})
        return (
            max(
                (mm.get(k) or 0.0)
                for k in [
                    "concrete_compression_utilization",
                    "steel_normal_utilization",
                    "deformation_utilization",
                ]
            )
            if mm
            else math.inf
        )

    def adequate(item):
        return item is not None and (
            mode != "joint" or peak(item[1]) <= NUMERICAL_RESERVE
        )

    def assess(d, origin):
        nonlocal best
        key = fp(d)
        if key in seen or len(reports) >= budget:
            return None
        seen.add(key)
        r = validate(d, conditions, n_elements=96)
        reports.append((deepcopy(d), r))
        trace.append(
            {
                "evaluation": len(reports),
                "candidate_sha256": key,
                "design": deepcopy(d),
                "status": r["status"],
                "F": r["F"],
                "U": r["U"],
                "origin": origin,
                "actual_structural_solves": r["actual_structural_solves"],
                "elapsed_s": r["elapsed_s"],
                "materials": structural_materials(r),
            }
        )
        if r["status"] == "PASS":
            proposed_item = (deepcopy(d), r)
            if (
                best is None
                or (adequate(proposed_item) and not adequate(best))
                or adequate(proposed_item) == adequate(best)
                and d["shotcrete_thickness"] < best[0]["shotcrete_thickness"]
            ):
                best = proposed_item
        return r

    d = deepcopy(seed) if isinstance(seed, dict) else {}
    r = assess(d, {"kind": "initial"})
    lacks_physics = certified_pairs.missing_physics(r)
    # A source-only unknown response is not a reason to overwrite a complete design.
    keep_unknown = lacks_physics and r["F"] == 0
    paired_accepted = False
    if r["status"] != "PASS" and not keep_unknown:
        if (
            lacks_physics
            and certified_pairs.has_construction_conflict(r)
            and len(reports) < budget
        ):
            proposed, pair_info = certified_pairs.propose(
                d, conditions, references, seen
            )
            pairing_events.append(deepcopy(pair_info))
            if proposed is not None:
                before = r
                maybe = assess(proposed, pair_info)
                if maybe is not None:
                    accepted = maybe["F"] < before["F"] and maybe["U"] <= before["U"]
                    pairing_events[-1].update(
                        full14_evaluated=True,
                        accepted_strict_F_reduction_without_added_U=accepted,
                        before_F=before["F"],
                        before_U=before["U"],
                        after_F=maybe["F"],
                        after_U=maybe["U"],
                    )
                    if accepted:
                        d, r = proposed, maybe
                        paired_accepted = True
                    else:
                        rejected_pair_keys.add(fp(proposed))
        if not paired_accepted:
            proposed, fills = constructive_proposal(d, conditions, references)
            locked = conditions.get("inputs", conditions)
            explicit_conflict = lacks_physics and any(
                k in proposed
                and v is not None
                and not certified_pairs.same(proposed[k], certified_pairs.value(v))
                for k, v in locked.items()
            )
            if explicit_conflict:
                pairing_events.append(
                    {
                        "kind": "construction_fallback_not_applied",
                        "reason": "would_change_explicit_input",
                        "structural_solves_in_screening": 0,
                        "screening_is_acceptance": False,
                    }
                )
            if fp(proposed) != fp(d) and not explicit_conflict:
                maybe = assess(
                    proposed,
                    {"kind": "construction_and_reference_proposal", "fills": fills},
                )
                if maybe is not None:
                    d, r = proposed, maybe
    if mode != "construction":
        while not adequate(best) and len(reports) < budget:
            if not r.get("metrics"):
                break
            if mode == "legacy":
                proposed = _legacy_step(d, r, conditions, references)
                origin = {"kind": "legacy_incremental"}
            else:
                observed_ratios = []
                for tr, (_, rr) in zip(trace, reports):
                    predicted = tr["origin"].get("predicted_peak_utilization")
                    if predicted and rr.get("metrics"):
                        observed_ratios.append(peak(rr) / predicted)
                action_feedback = max([1.0, *observed_ratios])
                margin = 0.90 / action_feedback
                proposed, origin = _proposal_candidates(
                    r["metrics"],
                    d,
                    conditions,
                    references,
                    seen,
                    margin,
                    selection,
                    allow_fallback=not any(
                        t["origin"].get("capacity_fallback") for t in trace
                    ),
                )
                origin["kind"] = "joint_action_screening"
                screening_events.append(deepcopy(origin))
            if proposed is None or fp(proposed) in seen:
                break
            maybe = assess(proposed, origin)
            if maybe is None:
                break
            d, r = proposed, maybe
    if (
        mode == "joint"
        and best is not None
        and len(reports) > 1
        and conditions.get("inputs", conditions).get("shotcrete_thickness") is None
    ):
        accepted, accepted_report = best
        construction = max(50, 80 if get(accepted, "mesh.layers") == 1 else 150)
        if accepted["steel_arch_type"] in ARCHES:
            construction = max(
                construction,
                round(
                    mechanics.STEEL_SECTIONS[accepted["steel_arch_type"]]["height_m"]
                    * 1000
                )
                + (80 if conditions.get("lining_system") == "single" else 60),
            )
        lower = construction
        identity = deepcopy(best[0])
        identity.pop("shotcrete_thickness", None)
        for previous, previous_report in reports:
            previous_id = deepcopy(previous)
            previous_t = previous_id.pop("shotcrete_thickness", None)
            if (
                previous_id == identity
                and previous_report["status"] == "FAIL"
                and number(previous_t)
                and previous_report["F"] > 0
                and previous_report["U"] == 0
                and previous_t < best[0]["shotcrete_thickness"]
            ):
                lower = max(lower, math.floor(previous_t / 10) * 10 + 10)
        for _ in range(refine_steps):
            if len(reports) >= budget:
                break
            top = best[0]["shotcrete_thickness"]
            t = max(construction, math.floor((lower + top) / 20) * 10)
            if t >= top or t < lower:
                break
            proposed = deepcopy(best[0])
            proposed["shotcrete_thickness"] = t
            maybe = assess(
                proposed,
                {
                    "kind": "evaluated_thickness_refinement",
                    "lower_mm": lower,
                    "upper_mm": top,
                },
            )
            if maybe is None:
                break
            if maybe["status"] != "PASS" or peak(maybe) > NUMERICAL_RESERVE:
                lower = t + 10

    def failed_score(v):
        rr = v[1]
        mm = rr.get("metrics", {})
        peak = (
            max(
                (mm.get(k) or 0.0)
                for k in [
                    "concrete_compression_utilization",
                    "steel_normal_utilization",
                    "deformation_utilization",
                ]
            )
            if mm
            else math.inf
        )
        return rr["F"] + rr["U"], rr["U"], peak

    eligible_reports = [v for v in reports if fp(v[0]) not in rejected_pair_keys]
    selected = best if best is not None else min(eligible_reports, key=failed_score)
    design, report = selected
    return {
        "version": VERSION,
        "mode": mode,
        "selection": selection,
        "budget": budget,
        "design": deepcopy(design),
        "validation": report,
        "complete_evaluations": len(reports),
        "actual_structural_solves": sum(
            v[1]["actual_structural_solves"] for v in reports
        ),
        "elapsed_s": time.perf_counter() - started,
        "trace": trace,
        "initial_status": reports[0][1]["status"],
        "new_method_used_test_target": False,
        "screening_events": screening_events,
        "candidate_screen_count": sum(t.get("screened", 0) for t in screening_events),
        "numerical_search_reserve": NUMERICAL_RESERVE,
        "returned_passing_design_was_freshly_validated": report["status"] == "PASS",
        "pair_construction_screening_events": pairing_events,
        "missing_physics_F0_preserved": keep_unknown,
        "full_physics_original_V3_route": not lacks_physics,
        "evaluation_records": [
            {
                "evaluation": i,
                "candidate_sha256": fp(dd),
                "design": deepcopy(dd),
                "validation": vv,
            }
            for i, (dd, vv) in enumerate(reports, 1)
        ],
    }
