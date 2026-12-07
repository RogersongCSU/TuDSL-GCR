"""Offline two-proposal workflow with a separate terminal mesh check.

The public dataset supplies both proposals. No model calls, retrieved
examples, project-specific prior, or inferred geological inputs are used.
"""

from copy import deepcopy

from .repair import constructive_proposal, repair
from .validation import validate_case
from .validator import validate


TARGET_FIELDS = ("secondary_lining_thickness", "excavation_method")
PROPOSAL_KEYS = {"initial_design", "supplementary_design"}


def conditions_from_case(case):
    """Keep the two proposed outputs out of the supplied ground conditions."""
    return {key: deepcopy(val) for key, val in case.items() if key not in PROPOSAL_KEYS}


def run_case(case, budget=11):
    """Run the bounded 96-element search and return the independent 192 result."""
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 1:
        raise ValueError("budget must be a positive integer")
    validate_case(case)
    conditions = conditions_from_case(case)
    anchor = deepcopy(case["initial_design"])
    supplemental = case["supplementary_design"]
    initial96 = validate(anchor, conditions, n_elements=96)
    initial192 = validate(anchor, conditions, n_elements=192)
    trace = []

    def record(design, report, origin):
        trace.append({
            "evaluation": len(trace) + 1,
            "candidate_sha256": report["sourceinfo"]["prediction_sha256"],
            "origin": origin,
            "status": report["status"],
            "F": report["F"],
            "U": report["U"],
            "actual_structural_solves": report["actual_structural_solves"],
            "design": deepcopy(design),
        })

    record(anchor, initial96, {"kind": "anchor_initial"})
    selected = deepcopy(anchor)
    for key in TARGET_FIELDS:
        if conditions["inputs"].get(key) is None:
            selected[key] = deepcopy(supplemental[key])
    # With empty references and priors the frozen evidence-reconciliation
    # step leaves this selection unchanged.
    attempted, attempted96 = anchor, initial96
    keep_support = initial96["status"] == initial192["status"] == "PASS"
    if keep_support:
        completed, _ = constructive_proposal(deepcopy(selected), conditions, ())
        for key in TARGET_FIELDS:
            selected[key] = deepcopy(completed.get(key))
        if selected != anchor and len(trace) < budget:
            report = validate(selected, conditions, n_elements=96)
            record(selected, report, {"kind": "targeted_fields"})
            if report["status"] == "PASS":
                attempted, attempted96 = selected, report
    elif len(trace) < budget:
        native = repair(
            selected, conditions, (), budget=budget-len(trace),
            mode="joint", selection="material", refine_steps=2,
        )
        for row in native["trace"]:
            # Native search counts its first candidate, even if identical to
            # the already-assessed anchor. Preserve that second evaluation.
            item = deepcopy(row)
            item["evaluation"] = len(trace) + 1
            trace.append(item)
        attempted, attempted96 = native["design"], native["validation"]
    attempted192 = validate(attempted, conditions, n_elements=192)
    fallback = initial192["status"] == "PASS" and attempted192["status"] != "PASS"
    final = anchor if fallback else attempted
    final192 = initial192 if fallback else attempted192
    assert 1 <= len(trace) <= budget
    return {
        "case_id": case["case_id"],
        "budget96": budget,
        "complete_evaluations96": len(trace),
        "actual_structural_solves96": sum(row["actual_structural_solves"] for row in trace),
        "initial_status96": initial96["status"],
        "initial_status192": initial192["status"],
        "attempted_status96": attempted96["status"],
        "attempted_status192": attempted192["status"],
        "final_status192": final192["status"],
        "fallback_used": fallback,
        "changed_fields": sorted(k for k in final if final[k] != anchor.get(k)),
        "trace96": trace,
        "attempted_design": attempted,
        "final_design": final,
        "initial_assessment192": initial192,
        "attempted_assessment192": attempted192,
        "final_assessment192": final192,
    }
