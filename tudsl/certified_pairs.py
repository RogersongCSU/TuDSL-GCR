"""Local construction proposals from optional, explicitly approved observations.

Each proposal must be checked by the full validator. No files are opened.
"""

import hashlib
import json
import math
from copy import deepcopy

from . import arch as mechanics

VERSION = "tudsl-certified-pair-1"
FIELDS = ("shotcrete_thickness", "steel_arch_type", "steel_arch_spacing")


def canonical(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def value(x):
    return x.get("value") if isinstance(x, dict) and "value" in x else x


def same(a, b):
    return (
        math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
        if number(a) and number(b)
        else a == b
    )


def certified(record, field):
    flags = record.get("source_confirmed_fields")
    return (
        flags.get(field) is True
        if isinstance(flags, dict)
        else field in flags
        if isinstance(flags, list)
        else False
    )


def lining(conditions):
    screen = conditions.get("screening_assumptions", {})
    return (
        conditions["lining_system"]
        if "lining_system" in conditions
        else screen.get("lining_system", "composite")
        if isinstance(screen, dict)
        else "composite"
    )


def missing_physics(report):
    rules = {c.get("rule_id"): c for c in report.get("checks", [])}
    return any(
        rules.get(k, {}).get("status") == "NOT_EVALUATED"
        for k in ("V3_FOUR_ARC_GEOMETRY", "V3_NOMINAL_LOAD")
    )


def has_construction_conflict(report):
    return any(
        c.get("status") == "FAIL"
        and c.get("rule_id")
        in (
            "V3_ARCH_COVER_FEASIBLE",
            "V3_SHOTCRETE_THICKNESS_MIN",
            "V3_MESH_LAYER_THICKNESS",
        )
        for c in report.get("checks", [])
    )


def propose(seed, conditions, references, seen=()):
    """Return one best certified tuple and a complete algebraic screening log.

    Eligible observations are ranked by retained family support, number of
    field changes and a nominal material proxy. Ties use a canonical tuple.
    Only supply reference data that may appear in the evaluation log.
    """
    inp = conditions.get("inputs", conditions)
    grade = mechanics.normalize_grade(value(inp.get("rock_grade")))
    system = lining(conditions)
    screen = []
    usable = []
    seedarch = mechanics.normalize_arch(seed.get("steel_arch_type"))
    layers = (
        (seed.get("mesh") or {}).get("layers")
        if isinstance(seed.get("mesh"), dict)
        else None
    )
    lower = (
        80
        if layers == 1 and not isinstance(layers, bool)
        else 150
        if layers == 2 and not isinstance(layers, bool)
        else None
    )
    for ref in references or []:
        info = {
            "joint_evidence_id": ref.get("joint_evidence_id"),
            "reference_id": ref.get("id", ref.get("record_id")),
            "family_id": ref.get("family_id", ref.get("design_family_id")),
            "eligible": False,
        }
        screen.append(info)
        if ref.get("training_only") is not True:
            info["reason"] = "reference_not_explicitly_training_only"
            continue
        if (
            not isinstance(info["joint_evidence_id"], str)
            or not info["joint_evidence_id"].strip()
        ):
            info["reason"] = "missing_joint_observation_evidence"
            continue
        if not isinstance(info["family_id"], str) or not info["family_id"].strip():
            info["reason"] = "missing_independent_family_identity"
            continue
        if not all(certified(ref, k) for k in FIELDS[:2]):
            info["reason"] = "pair_fields_not_both_certified_on_this_observation"
            continue
        d = ref.get("design", ref.get("observed_design", ref.get("parameters", {})))
        rc = ref.get("conditions", ref.get("known_conditions", {}))
        if not isinstance(d, dict) or not isinstance(rc, dict):
            info["reason"] = "missing_reference_design_or_conditions"
            continue
        rg = mechanics.normalize_grade(value(rc.get("rock_grade")))
        if grade not in mechanics.ROCK_REFERENCE or rg != grade:
            info["reason"] = "known_grade_not_same"
            continue
        conflict = False
        for k in ("section_family", "cover_class"):
            a = value(inp.get(k))
            b = value(rc.get(k))
            if a is not None and b is not None and a != b:
                conflict = True
        if conflict:
            info["reason"] = "explicit_reference_applicability_conflict"
            continue
        t = d.get("shotcrete_thickness")
        arch = mechanics.normalize_arch(d.get("steel_arch_type"))
        if (
            not number(t)
            or t <= 0
            or arch not in (*mechanics.STEEL_SECTIONS, mechanics.ABSENT)
        ):
            info["reason"] = "uncalculable_certified_pair"
            continue
        if seedarch not in (None, "", mechanics.ABSENT) and arch == mechanics.ABSENT:
            info["reason"] = "would_delete_proposed_steel_arch"
            continue
        if seedarch == mechanics.ABSENT and arch != mechanics.ABSENT:
            info["reason"] = "would_add_arch_to_explicit_absence"
            continue
        candidate = deepcopy(seed)
        candidate["shotcrete_thickness"] = t
        candidate["steel_arch_type"] = arch
        if arch == mechanics.ABSENT:
            candidate["steel_arch_spacing"] = None
        elif (
            certified(ref, "steel_arch_spacing")
            and number(d.get("steel_arch_spacing"))
            and d["steel_arch_spacing"] > 0
        ):
            candidate["steel_arch_spacing"] = d["steel_arch_spacing"]
        for k in FIELDS:
            if (
                k in inp
                and value(inp[k]) is not None
                and not same(candidate.get(k), value(inp[k]))
            ):
                conflict = True
        if conflict:
            info["reason"] = "would_change_explicit_design_input"
            continue
        if lower is None or t < max(50, lower):
            info["reason"] = "current_mesh_thickness_not_satisfied"
            continue
        try:
            section = mechanics.section_properties(candidate, system)
        except mechanics.MechanicsError as exc:
            info["reason"] = "section_construction_not_satisfied"
            info["construction_error"] = str(exc)
            continue
        info.update(
            eligible=True,
            reason="certified_same_observation_pair",
            tuple={k: candidate.get(k) for k in FIELDS},
            spacing_certified=certified(ref, "steel_arch_spacing"),
        )
        usable.append((candidate, ref, info, section))
    # Safe-family rather than source-row frequency supplies original-value support.
    support = {k: set() for k in FIELDS}
    for candidate, ref, info, section in usable:
        for k in FIELDS:
            if certified(ref, k) and same(candidate.get(k), seed.get(k)):
                support[k].add(info["family_id"])
    ranked = []
    for candidate, ref, info, section in usable:
        retained = sum(
            len(support[k]) for k in FIELDS if same(candidate.get(k), seed.get(k))
        )
        edits = sum(not same(candidate.get(k), seed.get(k)) for k in FIELDS)
        material = (
            section["concrete_area_m2"] / 0.25 + section["steel_area_per_m_m2"] / 0.006
        )
        order = canonical({k: candidate.get(k) for k in FIELDS})
        rank = (-retained, edits, material, order)
        info.update(
            original_supported_fields_retained_weight=retained,
            changed_pair_field_count=edits,
            nominal_material_proxy=material,
            selection_rank=list(rank),
            candidate_sha256=hashlib.sha256(canonical(candidate).encode()).hexdigest(),
        )
        if info["candidate_sha256"] in seen:
            info["selectable"] = False
            info["selection_skip_reason"] = "already_evaluated"
        else:
            info["selectable"] = True
            ranked.append((rank, candidate, info))
    ranked.sort(key=lambda x: x[0])
    log = {
        "version": VERSION,
        "kind": "certified_pair_construction_proposal",
        "screened_records": len(screen),
        "eligible_records": len(usable),
        "screening_records": screen,
        "original_value_support_family_counts": {k: len(v) for k, v in support.items()},
        "selection_uses_source_truth": False,
        "selection_uses_query_identity": False,
        "screening_is_acceptance": False,
        "structural_solves_in_screening": 0,
    }
    if not ranked:
        return None, {**log, "stop_reason": "no_unseen_certified_compatible_pair"}
    _, candidate, info = ranked[0]
    return candidate, {
        **log,
        "selected_joint_evidence_id": info["joint_evidence_id"],
        "selected_reference_id": info["reference_id"],
        "selected_tuple": info["tuple"],
        "selected_candidate_sha256": info["candidate_sha256"],
        "selection_rank": info["selection_rank"],
    }
