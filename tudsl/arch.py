"""Plane frame analysis of a shotcrete arch with optional embedded steel ribs.

Internal units are m, N and Pa. Numerical constants, load branches, section
equations, mesh, contact solver and response recovery follow the study's
two-dimensional screening model. See docs/arch.md for scope and units.
"""

from __future__ import annotations
from pathlib import Path
import hashlib, math, re, time
import numpy as np

VERSION = "tudsl-public-arch-1"
ABSENT = "none_explicit_in_source"
SHOTCRETE = {
    "C20": {"E_Pa": 23e9, "fc_Pa": 9.6e6, "ft_Pa": 1.10e6},
    "C25": {"E_Pa": 26e9, "fc_Pa": 11.9e6, "ft_Pa": 1.27e6},
    "C30": {"E_Pa": 28e9, "fc_Pa": 14.3e6, "ft_Pa": 1.43e6},
    "C35": {"E_Pa": 30e9, "fc_Pa": 16.7e6, "ft_Pa": 1.57e6},
    "C40": {"E_Pa": 31.5e9, "fc_Pa": 19.1e6, "ft_Pa": 1.71e6},
}
# Section dimensions and strong-axis properties used by the screening model.
STEEL_SECTIONS = {
    "I16": {"height_m": 0.160, "area_m2": 26.1e-4, "Istrong_m4": 1130e-8},
    "I18": {"height_m": 0.180, "area_m2": 30.6e-4, "Istrong_m4": 1660e-8},
    "I20a": {"height_m": 0.200, "area_m2": 35.5e-4, "Istrong_m4": 2370e-8},
    "I20b": {"height_m": 0.200, "area_m2": 39.5e-4, "Istrong_m4": 2500e-8},
}
STEEL_E_PA = 206e9
STEEL_LIMIT_PA = 215e6
ROCK_REFERENCE = {
    "III": {
        "kh": 0.075,
        "phi_c_deg": 65.0,
        "theta_ratio": 0.9,
        "spring_Pa_per_m": 850e6,
        "uref_mm": 20.0,
        "alpha": 2.0,
    },
    "IV": {
        "kh": 0.225,
        "phi_c_deg": 55.0,
        "theta_ratio": 0.8,
        "spring_Pa_per_m": 350e6,
        "uref_mm": 50.0,
        "alpha": 2.5,
    },
    "V": {
        "kh": 0.400,
        "phi_c_deg": 45.0,
        "theta_ratio": 0.6,
        "spring_Pa_per_m": 150e6,
        "uref_mm": 80.0,
        "alpha": 2.5,
    },
}


class MechanicsError(ValueError):
    pass


class MissingCondition(MechanicsError):
    pass


class ConstructionError(MechanicsError):
    pass


class SolverError(MechanicsError):
    pass


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _value(v):
    return v.get("value") if isinstance(v, dict) and "value" in v else v


def _positive(v, name):
    v = _value(v)
    if not _number(v) or v <= 0:
        raise MissingCondition("Finite positive " + name + " is required")
    return float(v)


def _pick(conditions, *keys):
    for source in [
        conditions,
        conditions.get("physics_assumptions", {}),
        conditions.get("inputs", {}),
    ]:
        if not isinstance(source, dict):
            continue
        for key in keys:
            if source.get(key) is not None:
                return _value(source[key])
    return None


def normalize_grade(value):
    if not isinstance(value, str):
        return value
    return (
        value.strip()
        .replace("级", "")
        .translate(
            str.maketrans(
                {"Ⅰ": "I", "Ⅱ": "II", "Ⅲ": "III", "Ⅳ": "IV", "Ⅴ": "V", "Ⅵ": "VI"}
            )
        )
        .upper()
    )


def normalize_arch(value):
    if value == ABSENT:
        return ABSENT
    if not isinstance(value, str):
        return value
    match = re.fullmatch(r"I(16|18|20[ab])", value.replace("Ⅰ", "I").strip(), re.I)
    return "I" + match.group(1).lower() if match else value


def four_arc_geometry(width_m, height_m):
    """Return the supported open three-arc portion of a four-circle section."""
    W, H = _positive(width_m, "inner width"), _positive(height_m, "inner height")
    rc, rf, ri = W / 2, 1.5, 18.0
    d = rc + ri - H
    if d <= 0 or rc <= rf:
        raise ConstructionError("Unsupported four-circle topology")
    cz = (d * d + (rc - rf) ** 2 - (ri - rf) ** 2) / (2 * d)
    cx2 = (rc - rf) ** 2 - cz * cz
    if cx2 <= 0:
        raise ConstructionError("Four-circle tangency has no real foot centre")
    cx = math.sqrt(cx2)
    a = math.atan2(cz, cx)
    b = math.atan2(cz - d, cx)
    if not b < a <= 0:
        raise ConstructionError("Four-circle angles outside supported geometry family")
    return {
        "inner_width_m": W,
        "inner_height_m": H,
        "Rc": rc,
        "Rf": rf,
        "Ri": ri,
        "D": d,
        "Cx": cx,
        "Cz": cz,
        "a": a,
        "b": b,
        "supported_arcs": [
            {
                "name": "right_foot",
                "center": [cx, cz],
                "radius": rf,
                "start": b,
                "end": a,
            },
            {
                "name": "crown",
                "center": [0.0, 0.0],
                "radius": rc,
                "start": a,
                "end": math.pi - a,
            },
            {
                "name": "left_foot",
                "center": [-cx, cz],
                "radius": rf,
                "start": math.pi - a,
                "end": math.pi - b,
            },
        ],
    }


def section_properties(design, lining_system="composite"):
    t = _positive(design.get("shotcrete_thickness"), "shotcrete thickness mm") / 1000
    grade = design.get("shotcrete_grade")
    if grade not in SHOTCRETE:
        raise MissingCondition("Supported shotcrete grade is required")
    Ec = SHOTCRETE[grade]["E_Pa"]
    arch = normalize_arch(design.get("steel_arch_type"))
    if arch == ABSENT:
        steel = None
        spacing = None
        As = Is = ys = hs = 0.0
    else:
        if arch not in STEEL_SECTIONS:
            raise MissingCondition(
                "Supported steel section or explicit absence is required"
            )
        steel = STEEL_SECTIONS[arch]
        spacing = _positive(design.get("steel_arch_spacing"), "steel arch spacing m")
        hs = steel["height_m"]
        As = steel["area_m2"] / spacing
        Is = steel["Istrong_m4"] / spacing
        rock_cover = 0.04
        air_cover = 0.02 if lining_system == "composite" else 0.04
        lower = -t / 2 + air_cover + hs / 2
        upper = t / 2 - rock_cover - hs / 2
        if lower > upper + 1e-12:
            raise ConstructionError(
                "Steel arch cannot fit the declared cover within this thickness"
            )
        ys = min(upper, max(lower, 0.0))
    A0 = t
    I0 = t**3 / 12
    Ac = A0 - As
    if Ac <= 0:
        raise ConstructionError("Net concrete area must be positive")
    EA = Ec * Ac + STEEL_E_PA * As
    yn = (STEEL_E_PA - Ec) * As * ys / EA
    EI = Ec * (I0 + A0 * yn**2 - Is - As * (ys - yn) ** 2) + STEEL_E_PA * (
        Is + As * (ys - yn) ** 2
    )
    if EA <= 0 or EI <= 0:
        raise ConstructionError("Nonpositive composite stiffness")
    return {
        "t_m": t,
        "concrete_grade": grade,
        "E_c_Pa": Ec,
        "E_s_Pa": STEEL_E_PA,
        "steel_arch": arch,
        "steel_spacing_m": spacing,
        "A0_m2": A0,
        "I0_m4": I0,
        "steel_area_per_m_m2": As,
        "steel_I_per_m_m4": Is,
        "concrete_area_m2": Ac,
        "steel_height_m": hs,
        "steel_center_m": ys,
        "neutral_axis_m": yn,
        "EA_N": EA,
        "EI_Nm2": EI,
        "selfweight_N_per_m": Ac * 22e3 + As * 78.5e3,
        "concrete_fibers_m": [-t / 2 - yn, t / 2 - yn],
        "steel_fibers_m": None
        if steel is None
        else [ys - hs / 2 - yn, ys + hs / 2 - yn],
        "fc_Pa": SHOTCRETE[grade]["fc_Pa"],
        "ft_Pa": SHOTCRETE[grade]["ft_Pa"],
        "steel_limit_Pa": STEEL_LIMIT_PA,
        "section_catalogue_source": "TuDSL built-in screening section catalogue",
    }


def nominal_loads(conditions):
    rg = normalize_grade(_pick(conditions, "rock_grade"))
    if rg not in ROCK_REFERENCE:
        raise MissingCondition("Rock grade III/IV/V is required")
    B = _positive(
        _pick(conditions, "inner_width_m", "W_inner_m", "excavation_width_m"),
        "explicit inner/excavation width m",
    )
    height = _positive(
        _pick(conditions, "inner_height_m", "H_inner_m", "excavation_height_m"),
        "explicit inner/excavation height m",
    )
    depth = _positive(_pick(conditions, "burial_depth_m", "H_cover_m"), "cover depth m")
    gamma = _positive(
        _pick(conditions, "gamma_r_kNm3", "rock_unit_weight_kN_m3", "gamma_kN_m3"),
        "rock unit weight kN/m3",
    )
    ref = ROCK_REFERENCE[rg]
    s = {"III": 3, "IV": 4, "V": 5}[rg]
    hq = 0.45 * 2 ** (s - 1) * (1 + 0.1 * (B - 5))
    hp = ref["alpha"] * hq
    phi = math.radians(ref["phi_c_deg"])
    theta = phi * ref["theta_ratio"]
    tanp, tant = math.tan(phi), math.tan(theta)
    tanbeta = tanp + math.sqrt((1 + tanp * tanp) * tanp / (tanp - tant))
    lam = (tanbeta - tanp) / (tanbeta * (1 + tanbeta * (tanp - tant) + tanp * tant))
    if depth > hp:
        q = gamma * hq
        e = ref["kh"] * q
        branch = "deep"
    elif depth <= hq:
        q = gamma * depth
        e = gamma * (depth + height / 2) * math.tan(math.pi / 4 - phi / 2) ** 2
        branch = "shallow_cover_below_relaxation_height"
    else:
        q = gamma * depth * (1 - depth / B * lam * tant)
        e = gamma * (depth + height / 2) * lam
        branch = "intermediate_shallow"
    if q < 0 or e < 0:
        raise ConstructionError(
            "Nominal pressure calculation produced a negative pressure"
        )
    return {
        "rock_grade": rg,
        "width_m": B,
        "height_m": height,
        "depth_m": depth,
        "gamma_kN_m3": gamma,
        "q_Pa": q * 1000,
        "e_Pa": e * 1000,
        "q_kPa": q,
        "e_kPa": e,
        "hq_m": hq,
        "Hp_m": hp,
        "branch": branch,
        "phi_c_deg": ref["phi_c_deg"],
        "theta_deg": math.degrees(theta),
        "lambda": lam,
        "spring_Pa_per_m": ref["spring_Pa_per_m"],
        "reference_displacement_mm": ref["uref_mm"],
        "projection": "vertical q*abs(dx/ds) downward; horizontal -e*nx; selfweight by arc length",
    }


def arch_mesh(geometry, offset_m, n_elements=96):
    if n_elements < 12:
        raise ValueError("At least 12 arch elements required")
    arcs = geometry["supported_arcs"]
    total = sum((a["radius"] + offset_m) * (a["end"] - a["start"]) for a in arcs)
    points = []
    normals = []
    parts = []
    for arc in arcs:
        rad = arc["radius"] + offset_m
        if rad <= 0:
            raise ConstructionError("Offset radius must be positive")
        count = max(
            2, int(round(n_elements * rad * (arc["end"] - arc["start"]) / total))
        )
        angles = list(np.linspace(arc["start"], arc["end"], count + 1))
        # Include horizontal/vertical tangencies without introducing a tiny
        # element beside an almost coincident regular node.  Such elements
        # artificially magnify EI/L**3 and destroy double-precision equilibrium.
        # The quarter-interval rule is geometric and independent of responses.
        angular_step = (arc["end"] - arc["start"]) / count
        for cardinal in [0.0, math.pi / 2, math.pi, 3 * math.pi / 2]:
            if not arc["start"] + 1e-12 < cardinal < arc["end"] - 1e-12:
                continue
            closest = min(
                range(1, len(angles) - 1), key=lambda i: abs(angles[i] - cardinal)
            )
            if abs(angles[closest] - cardinal) < 0.25 * angular_step:
                angles[closest] = cardinal
            else:
                angles.append(cardinal)
        angles = sorted(set(angles))
        for j, angle in enumerate(angles):
            if points and j == 0:
                continue
            normal = [math.cos(angle), math.sin(angle)]
            points.append(
                [arc["center"][0] + rad * normal[0], arc["center"][1] + rad * normal[1]]
            )
            normals.append(normal)
            parts.append(arc["name"])
    return np.asarray(points), np.asarray(normals), parts


def _element(EA, EI, length, c, s):
    a = EA / length
    b = 12 * EI / length**3
    d = 6 * EI / length**2
    e = 4 * EI / length
    f = 2 * EI / length
    k = np.array(
        [
            [a, 0, 0, -a, 0, 0],
            [0, b, d, 0, -b, d],
            [0, d, e, 0, -d, f],
            [-a, 0, 0, a, 0, 0],
            [0, -b, -d, 0, b, -d],
            [0, d, f, 0, -d, e],
        ],
        float,
    )
    R = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1.0]], float)
    T = np.zeros((6, 6))
    T[:3, :3] = T[3:, 3:] = R
    return k, T


def _block_multiply(diagonal, upper, vector):
    ans = np.einsum("nij,nj->ni", diagonal, vector)
    ans[:-1] += np.einsum("nij,nj->ni", upper, vector[1:])
    ans[1:] += np.einsum("nji,nj->ni", upper, vector[:-1])
    return ans


def _block_solve(diagonal, upper, rhs, fixed_dofs):
    A = diagonal.copy()
    B = upper.copy()
    f = rhs.copy()
    for node, dof in fixed_dofs:
        A[node, dof, :] = 0
        A[node, :, dof] = 0
        A[node, dof, dof] = 1
        f[node, dof] = 0
        if node < len(B):
            B[node, dof, :] = 0
        if node > 0:
            B[node - 1, :, dof] = 0
    scale = 1 / np.sqrt(np.diagonal(A, axis1=1, axis2=2))
    A = A * scale[:, :, None] * scale[:, None, :]
    B = B * scale[:-1, :, None] * scale[1:, None, :]
    f = f * scale
    n = len(A)
    D = []
    G = []
    for i in range(n):
        block = A[i] if i == 0 else A[i] - B[i - 1].T @ G[-1]
        block = (block + block.T) / 2
        try:
            np.linalg.cholesky(block)
            if i < n - 1:
                G.append(np.linalg.solve(block, B[i]))
        except np.linalg.LinAlgError as exc:
            raise SolverError(
                "Frame stiffness not positive definite or ill-conditioned"
            ) from exc
        D.append(block)

    def factored_solve(load):
        Z = []
        for i in range(n):
            z = load[i] if i == 0 else load[i] - B[i - 1].T @ Z[-1]
            Z.append(np.linalg.solve(D[i], z))
        answer = np.empty_like(load)
        answer[-1] = Z[-1]
        for i in range(n - 2, -1, -1):
            answer[i] = Z[i] - G[i] @ answer[i + 1]
        return answer

    sol = factored_solve(f)
    # Reuse the factorization to correct round-off in the same scaled equations.
    # No physical stiffness, contact tolerance, or acceptance limit is changed.
    previous = math.inf
    for _ in range(4):
        defect = f - _block_multiply(A, B, sol)
        size = float(np.linalg.norm(defect))
        if size <= 1e-13 * max(1.0, float(np.linalg.norm(f))) or size >= previous:
            break
        previous = size
        candidate = sol + factored_solve(defect)
        if np.linalg.norm(f - _block_multiply(A, B, candidate)) >= size:
            break
        sol = candidate
    return sol * scale


def solve_frame(
    nodes,
    EA,
    EI,
    element_loads,
    *,
    normals=None,
    spring_coefficients=None,
    fixed_dofs=None,
    nodal_loads=None,
    max_contact_iterations=60,
    contact_tolerance_m=1e-10,
):
    """Consecutive Euler-frame elements with compression-only radial springs.

    Linear consistent distributed loads, exact within-element uniform-load
    displacement recovery, and energy-line-search active-set equilibrium.
    """
    nodes = np.asarray(nodes, float)
    n = len(nodes)
    A = np.zeros((n, 3, 3))
    B = np.zeros((n - 1, 3, 3))
    F = np.zeros((n, 3))
    elements = []
    fixed_dofs = fixed_dofs or [(0, 0), (0, 1), (n - 1, 0), (n - 1, 1)]
    for i in range(n - 1):
        dx, dz = nodes[i + 1] - nodes[i]
        length = math.hypot(dx, dz)
        if length <= 0:
            raise ConstructionError("Coincident consecutive frame nodes")
        kl, T = _element(EA, EI, length, dx / length, dz / length)
        kg = T.T @ kl @ T
        qg = np.asarray(element_loads[i], float)
        qa, qv = (T[:2, :2] @ qg).tolist()
        fl = np.array(
            [
                qa * length / 2,
                qv * length / 2,
                qv * length**2 / 12,
                qa * length / 2,
                qv * length / 2,
                -qv * length**2 / 12,
            ]
        )
        fg = T.T @ fl
        A[i] += kg[:3, :3]
        A[i + 1] += kg[3:, 3:]
        B[i] += kg[:3, 3:]
        F[i] += fg[:3]
        F[i + 1] += fg[3:]
        elements.append(
            {
                "index": i,
                "length": length,
                "T": T,
                "k_local": kl,
                "f_local": fl,
                "q_axial": qa,
                "q_transverse": qv,
            }
        )
    if nodal_loads is not None:
        F += np.asarray(nodal_loads, float)
    normals = np.asarray(normals if normals is not None else np.zeros((n, 2)), float)
    coeff = np.asarray(
        spring_coefficients if spring_coefficients is not None else np.zeros(n), float
    )
    u = np.zeros((n, 3))
    free = np.ones((n, 3), bool)
    for i, j in fixed_dofs:
        free[i, j] = False

    def contact(v):
        return np.einsum("ij,ij->i", v[:, :2], normals)

    def energy(v):
        gap = np.maximum(contact(v), 0.0)
        return (
            0.5 * float(np.sum(v * _block_multiply(A, B, v)))
            - float(np.sum(F * v))
            + 0.5 * float(np.sum(coeff * gap * gap))
        )

    trace = []
    converged = False
    last_normal_step = math.inf
    for iteration in range(max_contact_iterations):
        gap = contact(u)
        active = gap > 0
        Ac = A.copy()
        Ac[:, :2, :2] += (
            coeff[:, None, None]
            * active[:, None, None]
            * normals[:, :, None]
            * normals[:, None, :]
        )
        gradient = _block_multiply(Ac, B, u) - F
        residual = float(
            np.linalg.norm(gradient[free]) / max(1.0, np.linalg.norm(F[free]))
        )
        if residual < 1e-9 and last_normal_step <= contact_tolerance_m:
            converged = True
            break
        target = _block_solve(Ac, B, F, fixed_dofs)
        step = target - u
        directional = float(np.sum(gradient * step))
        old_energy = energy(u)
        alpha = 1.0
        for backtrack in range(45):
            trial = u + alpha * step
            if energy(trial) <= old_energy + 1e-4 * alpha * directional + 1e-7:
                break
            alpha *= 0.5
        else:
            raise SolverError("Unilateral contact energy line search did not progress")
        u = trial
        last_normal_step = float(
            np.max(np.abs(alpha * np.einsum("ij,ij->i", step[:, :2], normals)))
        )
        trace.append(
            {
                "iteration": iteration + 1,
                "active_nodes": int(active.sum()),
                "relative_residual_before": residual,
                "step_fraction": alpha,
                "max_normal_step_m": last_normal_step,
                "energy_Nm": energy(u),
            }
        )
    gap = contact(u)
    active = gap > 0
    contact_internal = np.zeros_like(u)
    contact_internal[:, :2] = coeff[:, None] * np.maximum(gap, 0.0)[:, None] * normals
    reactions = _block_multiply(A, B, u) + contact_internal - F
    residual = float(
        np.linalg.norm(reactions[free]) / max(1.0, np.linalg.norm(F[free]))
    )
    if residual < 1e-8 and last_normal_step <= contact_tolerance_m:
        converged = True
    if not converged:
        raise SolverError(
            f"Contact solve did not converge after {max_contact_iterations} iterations; residual={residual:.6g}"
        )
    fixed_reactions = np.zeros_like(u)
    for i, j in fixed_dofs:
        fixed_reactions[i, j] = reactions[i, j]
    balance = np.sum(
        F[:, :2] + fixed_reactions[:, :2] - contact_internal[:, :2], axis=0
    )
    return {
        "u": u,
        "nodes": nodes,
        "elements": elements,
        "load_vector": F,
        "fixed_reactions": fixed_reactions,
        "contact_internal": contact_internal,
        "normals": normals,
        "spring_coefficients": coeff,
        "contact_gaps": gap,
        "active_spring_nodes": np.flatnonzero(active).tolist(),
        "relative_equation_residual": residual,
        "force_balance_N": balance,
        "contact_trace": trace,
        "contact_converged": True,
        "contact_tolerance_m": contact_tolerance_m,
        "last_normal_step_m": last_normal_step,
        "EA": EA,
        "EI": EI,
    }


def _poly_extrema(coefficients):
    derivative = np.polynomial.polynomial.polyder(coefficients)
    roots = (
        np.polynomial.polynomial.polyroots(derivative)
        if len(derivative) > 1 and np.any(abs(derivative[1:]) > 1e-25)
        else []
    )
    return [0.0, 1.0] + [
        min(1.0, max(0.0, float(r.real)))
        for r in roots
        if abs(r.imag) < 1e-8 and -1e-10 < r.real < 1 + 1e-10
    ]


def recover_response(solution, section):
    EA, EI = solution["EA"], solution["EI"]
    cmin = cmax = 0.0
    smax = None if section["steel_fibers_m"] is None else 0.0
    umax = 0.0
    where = {}
    Nsteelmax = Msteelmax = None if smax is None else 0.0
    actions = {"N_N": [], "M_Nm": [], "locations": []}
    for elem in solution["elements"]:
        i = elem["index"]
        L = elem["length"]
        v = elem["T"] @ solution["u"][i : i + 2].ravel()
        qa = elem["q_axial"]
        qv = elem["q_transverse"]
        up = np.array(
            [v[0], v[3] - v[0] + qa * L * L / (2 * EA), -qa * L * L / (2 * EA)]
        )
        vp = np.array(
            [
                v[1],
                L * v[2],
                -3 * v[1] - 2 * L * v[2] + 3 * v[4] - L * v[5],
                2 * v[1] + L * v[2] - 2 * v[4] + L * v[5],
                0.0,
            ]
        )
        vp += qv * L**4 / (24 * EI) * np.array([0.0, 0.0, 1.0, -2.0, 1.0])
        eps = np.polynomial.polynomial.polyder(up) / L
        kappa = np.polynomial.polynomial.polyder(vp, 2) / L**2
        action_locations = {0.0, 1.0}
        for kind, fibres, modulus in [
            ("concrete", section["concrete_fibers_m"], section["E_c_Pa"]),
            ("steel", section["steel_fibers_m"], section["E_s_Pa"]),
        ]:
            if fibres is None:
                continue
            for fibre in fibres:
                strain = np.polynomial.polynomial.polyadd(eps, kappa * fibre)
                stress = strain * modulus
                for r in _poly_extrema(stress):
                    action_locations.add(r)
                    sig = float(np.polynomial.polynomial.polyval(r, stress))
                    if kind == "concrete":
                        cmin = min(cmin, sig)
                        cmax = max(cmax, sig)
                    else:
                        smax = max(smax, abs(sig))
        displacement_squared = np.polynomial.polynomial.polyadd(
            np.polynomial.polynomial.polymul(up, up),
            np.polynomial.polynomial.polymul(vp, vp),
        )
        for r in _poly_extrema(displacement_squared):
            action_locations.add(r)
            value = math.sqrt(
                max(
                    0.0,
                    float(np.polynomial.polynomial.polyval(r, displacement_squared)),
                )
            )
            if value > umax:
                umax = value
                where = {"element": i, "local_fraction": r}
        if section["steel_fibers_m"] is not None:
            centre = section["steel_center_m"] - section["neutral_axis_m"]
            steel_axial = (
                section["E_s_Pa"]
                * STEEL_SECTIONS[section["steel_arch"]]["area_m2"]
                * np.polynomial.polynomial.polyadd(eps, kappa * centre)
            )
            steel_moment = (
                section["E_s_Pa"]
                * STEEL_SECTIONS[section["steel_arch"]]["Istrong_m4"]
                * kappa
            )
            Nsteelmax = max(
                Nsteelmax,
                max(
                    abs(float(np.polynomial.polynomial.polyval(r, steel_axial)))
                    for r in _poly_extrema(steel_axial)
                ),
            )
            Msteelmax = max(
                Msteelmax,
                max(
                    abs(float(np.polynomial.polynomial.polyval(r, steel_moment)))
                    for r in _poly_extrema(steel_moment)
                ),
            )
        for r in sorted(action_locations):
            actions["N_N"].append(float(EA * np.polynomial.polynomial.polyval(r, eps)))
            actions["M_Nm"].append(
                float(EI * np.polynomial.polynomial.polyval(r, kappa))
            )
            actions["locations"].append({"element": i, "local_fraction": r})
    return {
        "concrete_compression_Pa": max(0.0, -cmin),
        "concrete_tension_Pa": max(0.0, cmax),
        "steel_normal_Pa": smax,
        "displacement_m": umax,
        "displacement_location": where,
        "steel_arch_axial_force_abs_N": Nsteelmax,
        "steel_arch_bending_moment_abs_Nm": Msteelmax,
        "actions": actions,
    }


def solve_arch(conditions, design, n_elements=96, *, include_details=False):
    """Build and solve the supplied full design under explicitly supplied inputs."""
    started = time.perf_counter()
    loads = nominal_loads(conditions)
    geometry = four_arc_geometry(loads["width_m"], loads["height_m"])
    section = section_properties(design, conditions.get("lining_system", "composite"))
    ts = (
        _positive(
            design.get("secondary_lining_thickness"), "secondary lining thickness mm"
        )
        / 1000
    )
    offset = ts + section["t_m"] / 2 + section["neutral_axis_m"]
    nodes, normals, parts = arch_mesh(geometry, offset, n_elements)
    lengths = np.linalg.norm(np.diff(nodes, axis=0), axis=1)
    tributary = np.zeros(len(nodes))
    tributary[:-1] += lengths / 2
    tributary[1:] += lengths / 2
    spring = loads["spring_Pa_per_m"] * tributary
    element_loads = []
    for i in range(len(nodes) - 1):
        tangent = (nodes[i + 1] - nodes[i]) / lengths[i]
        normal = normals[i] + normals[i + 1]
        normal /= np.linalg.norm(normal)
        element_loads.append(
            [
                -loads["e_Pa"] * normal[0],
                -loads["q_Pa"] * abs(tangent[0]) - section["selfweight_N_per_m"],
            ]
        )
    solution = solve_frame(
        nodes,
        section["EA_N"],
        section["EI_Nm2"],
        element_loads,
        normals=normals,
        spring_coefficients=spring,
    )
    response = recover_response(solution, section)
    response.update(
        {
            "concrete_compression_mpa": response["concrete_compression_Pa"] / 1e6,
            "concrete_tension_mpa": response["concrete_tension_Pa"] / 1e6,
            "steel_stress_mpa": None
            if response["steel_normal_Pa"] is None
            else response["steel_normal_Pa"] / 1e6,
            "displacement_mm": response["displacement_m"] * 1000,
            "reference_displacement_mm": loads["reference_displacement_mm"],
            "concrete_compression_utilization": response["concrete_compression_Pa"]
            / section["fc_Pa"],
            "steel_normal_utilization": None
            if response["steel_normal_Pa"] is None
            else response["steel_normal_Pa"] / STEEL_LIMIT_PA,
            "deformation_utilization": response["displacement_m"]
            * 1000
            / loads["reference_displacement_mm"],
            "section": section,
            "loads": loads,
            "geometry": geometry,
            "crown_displacement_mm": float(solution["u"][np.argmax(nodes[:, 1]), 1])
            * 1000,
            "arch_length_m": float(lengths.sum()),
            "analytic_arch_length_m": sum(
                (a["radius"] + offset) * (a["end"] - a["start"])
                for a in geometry["supported_arcs"]
            ),
            "selfweight_per_length_N_per_m": section["selfweight_N_per_m"],
            "numerical": {
                "version": VERSION,
                "nodes": len(nodes),
                "elements": len(nodes) - 1,
                "contact_converged": solution["contact_converged"],
                "contact_iterations": len(solution["contact_trace"]),
                "tangency_mesh_policy": "replace nearest regular interior point within one quarter angular interval; otherwise insert",
                "minimum_element_length_m": float(lengths.min()),
                "median_element_length_m": float(np.median(lengths)),
                "linear_solver": "diagonally scaled block LDL solve with up to four same-equation refinement corrections",
                "contact_normal_step_tolerance_m": solution["contact_tolerance_m"],
                "last_contact_normal_step_m": solution["last_normal_step_m"],
                "active_spring_nodes": len(solution["active_spring_nodes"]),
                "relative_equation_residual": solution["relative_equation_residual"],
                "force_balance_N": solution["force_balance_N"].tolist(),
                "elapsed_s": time.perf_counter() - started,
                "actual_structural_solves": 1,
                "linear_system_solves": len(solution["contact_trace"]),
                "source_sha256": hashlib.sha256(
                    Path(__file__).read_bytes()
                ).hexdigest(),
                "is_reconstruction": True,
                "uses_test_target": False,
            },
        }
    )
    if include_details:
        response["details"] = {
            "nodes_m": nodes.tolist(),
            "node_outward_normals": normals.tolist(),
            "node_displacements": solution["u"].tolist(),
            "spring_normal_gaps_m": solution["contact_gaps"].tolist(),
            "active_nodes": solution["active_spring_nodes"],
            "part_names": parts,
            "contact_trace": solution["contact_trace"],
        }
    return response
