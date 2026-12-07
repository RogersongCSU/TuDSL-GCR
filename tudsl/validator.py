"""Apply the fourteen screening checks and evaluate a supplied candidate.

The screening model uses only the two supplied mappings. Unknown or blocked
quantities remain unevaluated. Each call counts as one candidate evaluation.
"""

from __future__ import annotations
from copy import deepcopy
from pathlib import Path
import hashlib, json, math, re, time, uuid
from datetime import datetime, timezone

from jsonschema import Draft202012Validator

from . import arch as mechanics
from ._aliases import normalize_category

SCHEMA_FILE = Path(__file__).resolve().parents[1] / "schemas" / "tudsl.schema.json"
TUDSL_SCHEMA = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
FIELDS = tuple(TUDSL_SCHEMA["required"])
NONE_EXPLICIT = mechanics.ABSENT
VERSION = "tudsl-public-assessor-1"
PASS = "PASS"
FAIL = "FAIL"
NE = "NOT_EVALUATED"
NA = "NOT_APPLICABLE"
RULE_IDS = (
    "V3_SCHEMA_COMPLETENESS",
    "V3_COMPONENT_AND_INPUT_LOGIC",
    "V3_SHOTCRETE_GRADE_MIN",
    "V3_SHOTCRETE_THICKNESS_MIN",
    "V3_MESH_DIAMETER_MIN",
    "V3_MESH_LAYER_THICKNESS",
    "V3_ARCH_SECTION_KNOWN",
    "V3_ARCH_COVER_FEASIBLE",
    "V3_FOUR_ARC_GEOMETRY",
    "V3_NOMINAL_LOAD",
    "V3_MATERIAL_REFERENCE",
    "V3_SHOTCRETE_COMPRESSION",
    "V3_STEEL_NORMAL",
    "V3_DEFORMATION_REFERENCE",
)
SCHEMA = deepcopy(TUDSL_SCHEMA)
SCHEMA["properties"]["shotcrete_grade"]["enum"] = [*mechanics.SHOTCRETE, None]
SCHEMA["properties"]["steel_arch_type"]["enum"] = [
    *mechanics.STEEL_SECTIONS,
    NONE_EXPLICIT,
    None,
]
DEFAULT_LINING_SYSTEM = "composite"


def _number(x):
    if not isinstance(x, (int, float)) or isinstance(x, bool):
        return False
    try:
        return math.isfinite(x)
    except (OverflowError, ValueError):
        return False


def _positive(x):
    return _number(x) and x > 0


def _unknown(x):
    return x is None or isinstance(x, str) and not x.strip()


def _get(y, path):
    for k in path.split("."):
        if not isinstance(y, dict):
            return None
        y = y.get(k)
    return y


def _value(x):
    return x.get("value") if isinstance(x, dict) and "value" in x else x


def _safe(x):
    if isinstance(x, float) and not math.isfinite(x):
        return {"rejected_nonfinite_number": repr(x)}
    if isinstance(x, dict):
        return {k: _safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_safe(v) for v in x]
    return x


def _hash(x):
    return hashlib.sha256(
        json.dumps(
            _safe(x),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _file_hash(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def _issue(rule, path, message, value=None):
    return {"rule_id": rule, "path": path, "message": message, "value": value}


def _check(rule, status, source, *, value=None, limit=None, detail=None):
    return {
        "rule_id": rule,
        "status": status,
        "hard": True,
        "source": source,
        "value": value,
        "limit": limit,
        "detail": detail if detail is not None else {},
    }


def _sources(c):
    return [c, c.get("physics_assumptions", {}), c.get("inputs", {})]


def _pick(c, *keys):
    for obj in _sources(c):
        if not isinstance(obj, dict):
            continue
        for k in keys:
            if obj.get(k) is not None:
                return _value(obj[k])
    return None


def _condition_conflicts(c):
    groups = {
        "rock_grade": ["rock_grade"],
        "inner_width_m": ["inner_width_m", "W_inner_m"],
        "inner_height_m": ["inner_height_m", "H_inner_m"],
        "burial_depth_m": ["burial_depth_m", "H_cover_m"],
        "gamma_r_kNm3": ["gamma_r_kNm3", "rock_unit_weight_kN_m3", "gamma_kN_m3"],
    }
    result = []
    for target, keys in groups.items():
        values = []
        for source_id, obj in enumerate(_sources(c)):
            if not isinstance(obj, dict):
                continue
            for k in keys:
                v = _value(obj.get(k))
                if v is not None:
                    values.append({"source": source_id, "path": k, "value": v})
        if target == "rock_grade":
            distinct = {str(mechanics.normalize_grade(v["value"])) for v in values}
        elif all(_number(v["value"]) for v in values):
            distinct = {float(v["value"]) for v in values}
            if distinct and max(distinct) - min(distinct) <= 1e-12 * max(
                1.0, max(map(abs, distinct))
            ):
                distinct = {next(iter(distinct))}
        else:
            distinct = {repr(v["value"]) for v in values}
        if len(distinct) > 1:
            result.append(
                _issue(
                    "E_CONFLICTING_INPUTS",
                    target,
                    "Duplicated independent input conditions disagree",
                    values,
                )
            )
    return result


def _completeness(y):
    out = []
    for f in FIELDS:
        if f not in y:
            continue
        if _unknown(y[f]):
            if f == "steel_arch_spacing" and y.get("steel_arch_type") == NONE_EXPLICIT:
                continue
            if (
                f in ["invert_grade", "invert_thickness"]
                and y.get("invert_type") == NONE_EXPLICIT
            ):
                continue
            out.append(
                _issue(
                    "C_REQUIRED_DESIGN_INFORMATION",
                    f,
                    "Applicable design information is unknown",
                    y[f],
                )
            )
    for parent, children in [
        ("bolt_spacing", ["circumferential_m", "longitudinal_m"]),
        (
            "mesh",
            [
                "diameter_mm",
                "circumferential_spacing_m",
                "longitudinal_spacing_m",
                "layers",
            ],
        ),
        ("pre_support", ["present", "components"]),
    ]:
        obj = y.get(parent)
        if isinstance(obj, dict):
            for k in children:
                if k in obj and _unknown(obj[k]):
                    out.append(
                        _issue(
                            "C_REQUIRED_ATOMIC_INFORMATION",
                            parent + "." + k,
                            "Applicable atomic design information is unknown",
                            obj[k],
                        )
                    )
    pre = y.get("pre_support")
    if isinstance(pre, dict) and isinstance(pre.get("components"), list):
        for i, component in enumerate(pre["components"]):
            if not isinstance(component, dict):
                continue
            prefix = f"pre_support.components.{i}."
            for k in ["type", "location", "design_parameters"]:
                if k in component and _unknown(component[k]):
                    out.append(
                        _issue(
                            "C_PRE_SUPPORT_INFORMATION",
                            prefix + k,
                            "Present pre-support component information is unknown",
                            component[k],
                        )
                    )
            params = component.get("design_parameters")
            if isinstance(params, dict):
                for k in ["diameter_mm", "length_m"]:
                    if k in params and params[k] is None:
                        out.append(
                            _issue(
                                "C_PRE_SUPPORT_GEOMETRY",
                                prefix + "design_parameters." + k,
                                "Present component size or reach is unknown",
                            )
                        )
    if isinstance(y.get("support_type"), str) and y["support_type"].strip().lower() in [
        "drill_blast_main_bore",
        "drill-and-blast main bore",
        "drill_blast",
        "main_bore",
        "main tunnel",
        "钻爆法主洞",
        "主洞",
        "钻爆法隧道",
    ]:
        out.append(
            _issue(
                "C_SUPPORT_IDENTIFIER_MEANING",
                "support_type",
                "A support scheme identifier must not be replaced by the tunnel class",
                y["support_type"],
            )
        )
    return out


def _schema_issues(y):
    raw = []
    for e in Draft202012Validator(SCHEMA).iter_errors(y):
        raw.append(
            _issue(
                "SCHEMA_" + str(e.validator),
                ".".join(map(str, e.absolute_path)) or "$",
                e.message,
                e.instance,
            )
        )

    def finite_walk(obj, path=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                finite_walk(v, (path + "." + str(k)).lstrip("."))
        elif isinstance(obj, list):
            for i, v in enumerate(obj):
                finite_walk(v, (path + "." + str(i)).lstrip("."))
        elif (
            isinstance(obj, (int, float))
            and not isinstance(obj, bool)
            and not _number(obj)
        ):
            raw.append(
                _issue(
                    "SCHEMA_FINITE_NUMBER",
                    path,
                    "Numeric value is outside the finite solver numeric domain",
                    obj,
                )
            )

    finite_walk(y)
    extra = _completeness(y) if isinstance(y, dict) else []
    issues = raw + [i for i in extra if not any(i["path"] == e["path"] for e in raw)]
    result = []
    seen = set()
    for i in issues:
        key = (i["rule_id"], i["path"], i["message"])
        if key not in seen:
            result.append(i)
            seen.add(key)
    return result


def _logic(y, c, conflicts):
    issues = list(conflicts)
    missing = []
    arch = y.get("steel_arch_type")
    spacing = y.get("steel_arch_spacing")
    if arch == NONE_EXPLICIT and spacing is not None:
        issues.append(
            _issue(
                "E_ARCH_DEPENDENCY",
                "steel_arch_spacing",
                "Explicit absence requires null dependent spacing",
                spacing,
            )
        )
    elif arch not in [None, "", NONE_EXPLICIT] and spacing is None:
        issues.append(
            _issue(
                "E_ARCH_DEPENDENCY",
                "steel_arch_spacing",
                "A present arch requires spacing",
            )
        )
    elif _unknown(arch):
        missing.append("steel_arch_type")
    invert = y.get("invert_type")
    if invert == NONE_EXPLICIT:
        for f in ["invert_grade", "invert_thickness"]:
            if y.get(f) is not None:
                issues.append(
                    _issue(
                        "E_INVERT_DEPENDENCY",
                        f,
                        "Explicit absence requires a null dependent field",
                        y.get(f),
                    )
                )
    elif _unknown(invert):
        missing.append("invert_type")
    pre = y.get("pre_support")
    if isinstance(pre, dict):
        flag, components = pre.get("present"), pre.get("components")
        if flag is False and isinstance(components, list) and components:
            issues.append(
                _issue(
                    "E_PRE_SUPPORT_DEPENDENCY",
                    "pre_support.components",
                    "Explicit absence requires an empty component list",
                    components,
                )
            )
        if flag is True and isinstance(components, list) and not components:
            issues.append(
                _issue(
                    "E_PRE_SUPPORT_DEPENDENCY",
                    "pre_support.components",
                    "Present pre-support requires at least one component",
                )
            )
        if flag is None or not isinstance(components, list):
            missing.append("pre_support applicable component relationship")
    else:
        missing.append("pre_support")
    known = _pick(c, "rock_grade")
    if _unknown(known) or _unknown(y.get("rock_grade")):
        missing.append("explicit input/output rock grade relationship")
    elif mechanics.normalize_grade(known) != mechanics.normalize_grade(y["rock_grade"]):
        issues.append(
            _issue(
                "E_INPUT_GRADE",
                "rock_grade",
                "Output differs from the explicit engineering input",
                y["rock_grade"],
            )
        )
    # Enforce any genuinely supplied design-field condition; no targets or IDs
    # outside c.inputs/the explicitly supplied flat conditions are inspected.
    input_fields = c.get("inputs", c)
    if isinstance(input_fields, dict):
        for f in FIELDS:
            if f == "rock_grade" or f not in input_fields:
                continue
            value = _value(input_fields[f])
            if value is None:
                continue
            actual = y.get(f)
            if f in [
                "excavation_method",
                "steel_arch_type",
                "bolt_type",
                "invert_type",
            ]:
                equal = normalize_category(f, value) == normalize_category(f, actual)
            elif _number(value) and _number(actual):
                equal = math.isclose(
                    float(value), float(actual), rel_tol=1e-12, abs_tol=1e-12
                )
            else:
                equal = value == actual
            if not equal:
                issues.append(
                    _issue(
                        "E_EXPLICIT_INPUT_VALUE",
                        f,
                        "Output differs from an explicitly supplied design condition",
                        actual,
                    )
                )
    return issues, missing


def validate(design, conditions, n_elements=96):
    """Return the fourteen checks for one fresh supplied candidate evaluation.

    ``conditions`` accepts a case record with inputs and independent
    physics_assumptions, or an explicitly supplied flat input mapping. Building
    clearance dimensions are never promoted to excavation/inner dimensions.
    Every call counts as one complete candidate evaluation; callers separately
    label search work versus independent refinement assessment.
    """
    if not isinstance(conditions, dict):
        raise TypeError("conditions must be an independent input mapping")
    if (
        not isinstance(n_elements, int)
        or isinstance(n_elements, bool)
        or n_elements < 12
    ):
        raise ValueError("n_elements must be an integer of at least 12")
    started = time.perf_counter()
    original_hash = _hash({"design": design, "conditions": conditions})
    y = deepcopy(design) if isinstance(design, dict) else {}
    c = deepcopy(conditions)
    schema = _schema_issues(design)
    conflicts = _condition_conflicts(c)
    logic, logic_unknown = _logic(y, c, conflicts)
    checks = [
        _check(
            RULE_IDS[0],
            FAIL if schema else PASS,
            "TuDSL raw schema, supported catalogue and applicable completeness",
            value=len(schema),
            limit=0,
            detail={"violations": schema},
        ),
        _check(
            RULE_IDS[1],
            FAIL if logic else NE if logic_unknown else PASS,
            "Explicit input and component dependencies",
            value=len(logic),
            limit=0,
            detail={"violations": logic, "unknown_relationships": logic_unknown},
        ),
    ]
    grade = y.get("shotcrete_grade")
    grade_match = re.fullmatch(r"C\s*(\d+)", str(grade).strip().upper())
    grade_number = int(grade_match.group(1)) if grade_match else None
    checks.append(
        _check(
            RULE_IDS[2],
            NE if grade_number is None else PASS if grade_number >= 20 else FAIL,
            "Shotcrete minimum grade",
            value=grade_number,
            limit={"min_grade": 20},
        )
    )
    t = y.get("shotcrete_thickness")
    diam = _get(y, "mesh.diameter_mm")
    layers = _get(y, "mesh.layers")
    checks.append(
        _check(
            RULE_IDS[3],
            NE if not _number(t) else PASS if t >= 50 else FAIL,
            "Shotcrete minimum thickness",
            value=t,
            limit={"min_mm": 50},
        )
    )
    checks.append(
        _check(
            RULE_IDS[4],
            NE if not _number(diam) else PASS if diam >= 6 else FAIL,
            "Mesh minimum bar diameter",
            value=diam,
            limit={"min_mm": 6},
        )
    )
    layer_limit = (
        80
        if layers == 1 and not isinstance(layers, bool)
        else 150
        if layers == 2 and not isinstance(layers, bool)
        else None
    )
    checks.append(
        _check(
            RULE_IDS[5],
            NE
            if layer_limit is None or not _number(t)
            else PASS
            if t >= layer_limit
            else FAIL,
            "Minimum thickness by mesh layer count",
            value={"layers": layers, "thickness_mm": t},
            limit={"single_layer_min_mm": 80, "double_layer_min_mm": 150},
            detail={"unsupported_or_unknown_layers": layer_limit is None},
        )
    )
    arch = mechanics.normalize_arch(y.get("steel_arch_type"))
    no_arch = arch == NONE_EXPLICIT
    arch_known = isinstance(arch, str) and arch in mechanics.STEEL_SECTIONS
    checks.append(
        _check(
            RULE_IDS[6],
            NA if no_arch else NE if _unknown(arch) else PASS if arch_known else FAIL,
            "Steel section catalogue",
            value=arch,
            detail={"reason": "Explicitly absent steel arch" if no_arch else None},
        )
    )
    screen = c.get("screening_assumptions", {})
    lining = (
        c["lining_system"]
        if "lining_system" in c
        else screen.get("lining_system", DEFAULT_LINING_SYSTEM)
        if isinstance(screen, dict)
        else DEFAULT_LINING_SYSTEM
    )
    lining_known = lining in ["composite", "single"]
    required = (
        (
            round(mechanics.STEEL_SECTIONS[arch]["height_m"] * 1000, 9)
            + (60 if lining == "composite" else 80)
        )
        if arch_known and lining_known
        else None
    )
    cover_status = (
        NA
        if no_arch
        else NE
        if required is None or not _number(t)
        else PASS
        if t >= required
        else FAIL
    )
    checks.append(
        _check(
            RULE_IDS[7],
            cover_status,
            "Thickness required for steel and cover on each face",
            value={"thickness_mm": t, "arch": arch, "lining_system": lining},
            limit={
                "required_thickness_mm": required,
                "rock_cover_mm": 40,
                "air_cover_mm": 20
                if lining == "composite"
                else 40
                if lining == "single"
                else None,
            },
            detail={
                "reason": "Explicitly absent steel arch"
                if no_arch
                else "Unknown lining system"
                if not lining_known
                else None
            },
        )
    )
    resolved = {
        "rock_grade": mechanics.normalize_grade(_pick(c, "rock_grade")),
        "inner_width_m": _pick(c, "inner_width_m", "W_inner_m", "excavation_width_m"),
        "inner_height_m": _pick(
            c, "inner_height_m", "H_inner_m", "excavation_height_m"
        ),
        "burial_depth_m": _pick(c, "burial_depth_m", "H_cover_m"),
        "gamma_r_kNm3": _pick(
            c, "gamma_r_kNm3", "rock_unit_weight_kN_m3", "gamma_kN_m3"
        ),
        "lining_system": lining,
    }
    conflict_fields = {r["path"] for r in conflicts}
    geometry = None
    geometry_detail = {}
    geometry_status = NE
    geometry_missing = [
        k for k in ["inner_width_m", "inner_height_m"] if resolved[k] is None
    ]
    geometry_invalid = [
        k
        for k in ["inner_width_m", "inner_height_m"]
        if resolved[k] is not None and not _positive(resolved[k])
    ]
    if conflict_fields.intersection(["inner_width_m", "inner_height_m"]):
        geometry_detail = {"reason": "Conflicting supplied geometry inputs"}
    elif geometry_missing:
        geometry_detail = {
            "missing_inputs": geometry_missing,
            "clearance_substitution_used": False,
        }
    elif geometry_invalid:
        geometry_status = FAIL
        geometry_detail = {"invalid_inputs": geometry_invalid}
    else:
        try:
            geometry = mechanics.four_arc_geometry(
                resolved["inner_width_m"], resolved["inner_height_m"]
            )
            geometry_status = PASS
        except mechanics.MechanicsError as exc:
            geometry_status = FAIL
            geometry_detail = {"reason": str(exc), "exception": type(exc).__name__}
    checks.append(
        _check(
            RULE_IDS[8],
            geometry_status,
            "Four-circle geometry",
            value={
                "width_m": resolved["inner_width_m"],
                "height_m": resolved["inner_height_m"],
            },
            detail=geometry_detail,
        )
    )
    loads = None
    load_detail = {}
    load_status = NE
    needed = ["inner_width_m", "inner_height_m", "burial_depth_m", "gamma_r_kNm3"]
    missing = [k for k in needed if resolved[k] is None]
    invalid = [
        k for k in needed if resolved[k] is not None and not _positive(resolved[k])
    ]
    if conflict_fields.intersection(["rock_grade", *needed]):
        load_detail = {"reason": "Conflicting independent load inputs"}
    elif invalid:
        load_status = FAIL
        load_detail = {"invalid_inputs": invalid}
    elif missing or resolved["rock_grade"] not in mechanics.ROCK_REFERENCE:
        load_detail = {
            "missing_inputs": missing,
            "rock_grade_supported": resolved["rock_grade"] in mechanics.ROCK_REFERENCE,
            "no_candidate_geology_imputation": True,
        }
    else:
        try:
            loads = mechanics.nominal_loads(resolved)
            load_status = PASS
        except mechanics.MissingCondition as exc:
            load_detail = {"reason": str(exc), "exception": type(exc).__name__}
        except mechanics.MechanicsError as exc:
            load_status = FAIL
            load_detail = {"reason": str(exc), "exception": type(exc).__name__}
    checks.append(
        _check(
            RULE_IDS[9],
            load_status,
            "Nominal vertical and horizontal pressures",
            value=loads,
            detail=load_detail,
        )
    )
    material = mechanics.SHOTCRETE.get(grade) if isinstance(grade, str) else None
    material_known = (
        material is not None
        and all(_positive(material.get(k)) for k in ["E_Pa", "fc_Pa", "ft_Pa"])
        and (no_arch or arch_known)
    )
    checks.append(
        _check(
            RULE_IDS[10],
            PASS if material_known else NE,
            "Shotcrete and Q235 material properties",
            value={
                "concrete": material,
                "steel_E_Pa": mechanics.STEEL_E_PA if arch_known else None,
                "steel_limit_Pa": mechanics.STEEL_LIMIT_PA if arch_known else None,
            },
            detail={
                "explicit_absent_steel": no_arch,
                "supported_concrete_grade": material is not None,
                "supported_arch": arch_known,
            },
        )
    )
    section = None
    response = None
    solver_attempted = False
    solver_error = None
    blocked = []
    for status, name in [
        (geometry_status, "geometry"),
        (load_status, "loads"),
        (PASS if material_known else NE, "materials"),
        (cover_status, "cover"),
    ]:
        if status not in [PASS, NA]:
            blocked.append(name)
    if not lining_known:
        blocked.append("lining_system")
    if not _positive(y.get("secondary_lining_thickness")):
        blocked.append("secondary_lining_thickness")
    if not _positive(t):
        blocked.append("positive_shotcrete_thickness")
    if not no_arch and not _positive(y.get("steel_arch_spacing")):
        blocked.append("steel_arch_spacing")
    if not blocked:
        try:
            section = mechanics.section_properties(y, lining)
        except mechanics.MechanicsError as exc:
            blocked.append("computable_composite_section")
            solver_error = {
                "stage": "section",
                "exception": type(exc).__name__,
                "message": str(exc),
            }
    if not blocked:
        try:
            solver_attempted = True
            response = mechanics.solve_arch(resolved, y, n_elements=n_elements)
        except mechanics.MechanicsError as exc:
            solver_error = {
                "stage": "structural_solver",
                "exception": type(exc).__name__,
                "message": str(exc),
            }
    unavailable = {"blocked_by": blocked, "solver_error": solver_error}
    fc = material["fc_Pa"] if material else None
    compression = response.get("concrete_compression_Pa") if response else None
    steel = response.get("steel_normal_Pa") if response else None
    disp = response.get("displacement_m") if response else None
    uref = loads["reference_displacement_mm"] / 1000 if loads else None
    checks.append(
        _check(
            RULE_IDS[11],
            NE
            if not _number(compression) or fc is None
            else PASS
            if compression <= fc
            else FAIL,
            "Concrete normal stress, compression positive",
            value=compression,
            limit={"fc_Pa": fc},
            detail={} if response else unavailable,
        )
    )
    checks.append(
        _check(
            RULE_IDS[12],
            NA
            if no_arch
            else NE
            if not _number(steel)
            else PASS
            if steel <= mechanics.STEEL_LIMIT_PA
            else FAIL,
            "Q235 absolute normal stress",
            value=steel,
            limit={"steel_limit_Pa": mechanics.STEEL_LIMIT_PA},
            detail={"reason": "Explicitly absent steel arch"}
            if no_arch
            else {}
            if response
            else unavailable,
        )
    )
    checks.append(
        _check(
            RULE_IDS[13],
            NE if not _number(disp) or uref is None else PASS if disp <= uref else FAIL,
            "Full-arch displacement magnitude",
            value=disp,
            limit={"reference_displacement_m": uref},
            detail={} if response else unavailable,
        )
    )
    assert tuple(r["rule_id"] for r in checks) == RULE_IDS
    failed = [r["rule_id"] for r in checks if r["status"] == FAIL]
    unknown = [r["rule_id"] for r in checks if r["status"] == NE]
    status = FAIL if failed else NE if unknown else PASS
    vp = len(logic) + sum(
        r["status"] == FAIL for r in checks if r["rule_id"] not in RULE_IDS[:2]
    )
    report = {
        "version": VERSION,
        "evaluation_id": uuid.uuid4().hex,
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "case_id": c.get("case_id", c.get("id")),
        "status": status,
        "hard_pass": status == PASS,
        "strict_feasible": status == PASS,
        "checks": checks,
        "metrics": response or {},
        "schema_issues": schema,
        "logic_issues": logic,
        "schema_issue_count": len(schema),
        "logic_issue_count": len(logic),
        "Vschema": len(schema),
        "Veng": vp,
        "F": len(failed),
        "U": len(unknown),
        "N": sum(r["status"] == NA for r in checks),
        "hard_failed_rule_ids": failed,
        "hard_unevaluated_rule_ids": unknown,
        "evaluation_complete": not unknown and not logic_unknown,
        "solver_attempted": solver_attempted,
        "solver_succeeded": response is not None,
        "real_solver_flag": response is not None,
        "complete_evaluation_count": 1,
        "actual_structural_solves": 1 if response is not None else 0,
        "structural_solver_attempts": int(solver_attempted),
        "elapsed_s": time.perf_counter() - started,
        "diagnostics": {
            "tension": {
                "compression_sign_convention": "tension positive",
                "tensile_stress_Pa": response.get("concrete_tension_Pa")
                if response
                else None,
                "ft_reference_Pa": material["ft_Pa"] if material else None,
                "utilization": response["concrete_tension_Pa"] / material["ft_Pa"]
                if response and material
                else None,
                "affects_R14_acceptance": False,
            },
            "solver_error": solver_error,
        },
        "sourceinfo": {
            "input_sha256": _hash(conditions),
            "prediction_sha256": _hash(design),
            "validator_sha256": _file_hash(__file__),
            "mechanics_sha256": _file_hash(Path(mechanics.__file__)),
            "schema_sha256": _file_hash(SCHEMA_FILE),
            "requested_elements": n_elements,
            "source_scope": "TuDSL two-dimensional arch screening model",
            "uses_test_target": False,
            "response_replay_used": False,
            "resolved_mechanics_inputs": resolved,
            "lining_default": DEFAULT_LINING_SYSTEM,
            "no_safety_domain_checks_added": True,
        },
    }
    assert original_hash == _hash({"design": design, "conditions": conditions}), (
        "Validator mutated caller-owned input"
    )
    return _safe(report)
