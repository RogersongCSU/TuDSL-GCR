"""Generate the two synthetic test cohorts locally. Python standard library only."""
from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

DEFAULT_SEED = 437219
OUTPUT = Path(__file__).resolve().parents[1] / "generated"
FIXED_STRATA = (("III", 250), ("IV", 35), ("IV", 250), ("V", 25), ("V", 220))
REGIMES = ("low_cover", "transition", "near_boundary", "deep")
ABSENT = "none_explicit_in_source"
GRADE_INDEX = {"III": 3, "IV": 4, "V": 5}


def rng_for(seed, *parts):
    # Named, independent streams keep proposal sampling independent of geometry.
    material = json.dumps([seed, *parts], separators=(",", ":")).encode("ascii")
    return random.Random(int.from_bytes(hashlib.sha256(material).digest(), "big"))


def lhs(rng, n, lo, hi):
    """One interior draw per equal-width bin with a random permutation."""
    values = [lo + (hi - lo) * (i + rng.uniform(.08, .92)) / n for i in range(n)]
    rng.shuffle(values)
    return values


def heights(grade, width):
    """Nominal relaxation height and deep-cover threshold, consistent with arch.py."""
    hq = .45 * 2 ** (GRADE_INDEX[grade] - 1) * (1 + .1 * (width - 5))
    return hq, hq * (2 if grade == "III" else 2.5)


def depth_values(grade, widths, regime, rng):
    """Five cover values for one rock-class / cover regime."""
    if regime == "near_boundary":
        ratios = lhs(rng, 2, .95, 1.0) + lhs(rng, 3, 1.001, 1.05)
        rng.shuffle(ratios)
        return [round(f * heights(grade, w)[1], 5) for w, f in zip(widths, ratios)]
    fractions = lhs(rng, 5, 0, 1)
    depths = []
    for w, f in zip(widths, fractions):
        hq, hp = heights(grade, w)
        lo, hi = {"low_cover": (.4 * hq, .9 * hq),
                  "transition": (1.05 * hq, .85 * hp), "deep": (100., 300.)}[regime]
        d = round(lo + f * (hi - lo), 5)
        if regime == "deep" and d <= hp:
            raise ValueError("deep stratum requires depth above the nominal threshold")
        depths.append(d)
    return depths


def ground_and_opening(grade, depth, width, height, rng):
    # Only width, height, cover, class and unit weight are used by the 2D solver.
    rock_ranges = {"III": (3.4, 5.3, .25, .30, .42, .68, 35, 43, 23.5, 25.5),
                   "IV": (1.1, 2.9, .29, .35, .18, .37, 27, 34, 22.0, 24.5),
                   "V": (.25, .95, .34, .41, .065, .16, 18, 26, 20.5, 23.0)}
    elo, ehi, nlo, nhi, clo, chi, flo, fhi, glo, ghi = rock_ranges[grade]
    phi = round(rng.uniform(flo, fhi), 2)
    inputs = {"rock_grade": grade, "burial_depth_m": depth, "inner_width_m": width,
              "inner_height_m": height, "cover_class": "深埋" if depth > heights(grade, width)[1] else "浅埋",
              "section_family": "drill_blast_main_bore",
              "groundwater": "dry_condition_assumed_no_water_pressure_model"}
    physics = {"H_cover_m": depth, "W_inner_m": width, "H_inner_m": height,
               "gamma_r_kNm3": round(rng.uniform(glo, ghi), 3),
               "E_r_GPa": round(rng.uniform(elo, ehi), 4), "nu_r": round(rng.uniform(nlo, nhi), 4),
               "c_r_MPa": round(rng.uniform(clo, chi), 4), "phi_r_deg": phi,
               "psi_r_deg": round(phi * rng.uniform(.05, .27), 2),
               "K0x": round(rng.uniform(.68, 1.04), 3), "K0y": round(rng.uniform(.68, 1.04), 3),
               "L_advance_m": rng.choice((.55, .65, .8, 1.0, 1.25)),
               "H_bench_m": round(height * rng.uniform(.43, .59), 3),
               "groundwater_model": "not_modelled_dry_effective_stress_assumption"}
    return inputs, physics


def proposal(case_id, grade, label, ordinal, rng):
    """Fresh algorithmic starting proposal. Some deliberately violate fit rules."""
    sections = {"III": (ABSENT, ABSENT, "I16"), "IV": ("I16", "I18", "I20a"),
                "V": ("I18", "I20a", "I20b")}
    arch = rng.choice(sections[grade])
    if label == "A" and ordinal % 5 == 2:
        arch = {"III": "I16", "IV": "I18", "V": "I20b"}[grade]
    if arch == ABSENT:
        thick = rng.choice((110, 130, 150, 160))
    else:
        base = {"I16": 220, "I18": 240, "I20a": 260, "I20b": 260}[arch]
        # One in five starting proposals omits part of the necessary cover.
        delta = -30 if label == "A" and ordinal % 5 == 2 else rng.choice((0, 10, 20, 30, 40))
        thick = base + delta
    spacing = rng.choice((.5, .6, .75, .8, 1.)) if arch != ABSENT else None
    invert = grade != "III" or rng.choice((True, False))
    pre = grade == "V" or (grade == "IV" and rng.choice((False, False, True)))
    components = []
    if pre:
        length = rng.choice((3.2, 3.8, 4.2))
        step = rng.choice((1.6, 2.0, 2.4))
        components.append({"type": "超前小导管", "location": "拱部",
                           "design_parameters": {"diameter_mm": rng.choice((42, 45, 50)),
                           "wall_thickness_mm": rng.choice((3.5, 4.0)), "length_m": length,
                           "circumferential_spacing_m": rng.choice((.32, .38, .42)),
                           "longitudinal_spacing_m": step, "angle_degrees": rng.choice((5, 7, 9)),
                           "overlap_m": round(length - step, 2),
                           "notes": "Synthetic nominal lengths. Angle measured from the tunnel axis."}})
    methods = {"III": ("全断面法", "台阶法"), "IV": ("台阶法", "环形开挖预留核心土法"),
               "V": ("台阶法", "环形开挖预留核心土法", "中隔壁法")}
    return {"support_type": "PROPOSAL-" + case_id + "-" + label, "rock_grade": grade,
            "shotcrete_grade": rng.choice(("C25", "C30", "C35")), "shotcrete_thickness": thick,
            "bolt_type": rng.choice(("砂浆锚杆", "中空注浆锚杆")),
            "bolt_diameter": rng.choice((22, 25)), "bolt_length": rng.choice((2.8, 3.2, 3.6, 4.2)),
            "bolt_spacing": {"circumferential_m": rng.choice((.8, 1., 1.15)),
                             "longitudinal_m": rng.choice((.75, .9, 1., 1.2))},
            "steel_arch_type": arch, "steel_arch_spacing": spacing,
            "secondary_lining_grade": rng.choice(("C30", "C35")),
            "secondary_lining_thickness": rng.choice((340, 360, 380, 400, 420, 440, 460)),
            "invert_type": "钢筋混凝土仰拱" if invert else ABSENT,
            "invert_grade": rng.choice(("C30", "C35")) if invert else None,
            "invert_thickness": rng.choice((350, 390, 420, 460)) if invert else None,
            "excavation_method": rng.choice(methods[grade]),
            "mesh": {"diameter_mm": rng.choice((6.5, 8, 10)),
                     "circumferential_spacing_m": rng.choice((.15, .20, .25)),
                     "longitudinal_spacing_m": rng.choice((.15, .20, .25)),
                     "layers": 1 if thick < 150 else rng.choice((1, 2))},
            "pre_support": {"present": pre, "components": components}}


def make_case(seed, prefix, ordinal, grade, depth, width, height):
    cid = f"{prefix}-{ordinal:03}"
    inputs, physics = ground_and_opening(grade, depth, width, height, rng_for(seed, cid, "ground"))
    return {"case_id": cid, "inputs": inputs, "physics_assumptions": physics,
            "initial_design": proposal(cid, grade, "A", ordinal, rng_for(seed, cid, "A")),
            "supplementary_design": proposal(cid, grade, "B", ordinal, rng_for(seed, cid, "B"))}


def build(seed):
    entries = {}
    strata = []
    for group, (grade, depth) in enumerate(FIXED_STRATA):
        widths = lhs(rng_for(seed, "method30", group, "width"), 6, 12.0, 12.4)
        heights_m = lhs(rng_for(seed, "method30", group, "height"), 6, 9.2, 9.5)
        group_cases = []
        for i, (w, h) in enumerate(zip(widths, heights_m), start=1):
            case = make_case(seed, "SYN30", group*6+i, grade, depth, round(w, 5), round(h, 5))
            entries[f"method30/{case['case_id']}.json"] = case
            group_cases.append(case["case_id"])
        strata.append({"cohort": "method30", "rock_grade": grade, "cover_m": depth, "case_ids": group_cases})
    for g, grade in enumerate(GRADE_INDEX):
        for r, regime in enumerate(REGIMES):
            # Fresh opening sizes, drawn independently of the fixed-depth cohort.
            widths = [round(v, 5) for v in lhs(rng_for(seed, "robustness60", grade, regime, "width"), 5, 12., 12.4)]
            heights_m = lhs(rng_for(seed, "robustness60", grade, regime, "height"), 5, 9.2, 9.5)
            depths = depth_values(grade, widths, regime, rng_for(seed, "robustness60", grade, regime, "depth"))
            group_cases = []
            for i, (w, h, d) in enumerate(zip(widths, heights_m, depths), start=1):
                case = make_case(seed, "SYN60", g*20+r*5+i, grade, d, w, round(h, 5))
                entries[f"robustness60/{case['case_id']}.json"] = case
                group_cases.append(case["case_id"])
            strata.append({"cohort": "robustness60", "rock_grade": grade, "cover_regime": regime, "case_ids": group_cases})
    entries["manifest.json"] = {"kind": "synthetic_software_test_inputs", "generator_version": 1,
                                "seed": seed, "counts": {"method30": 30, "robustness60": 60}, "strata": strata}
    return entries


def encode(obj):
    return (json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--output", type=Path, default=OUTPUT, help="output root for cohort directories and manifest (default: generated/ beside the package)")
    parser.add_argument("--check", action="store_true", help="after generation, compare the local files against canonical UTF-8/LF bytes without writing")
    parser.add_argument("--case", metavar="ID",
                        help="write or check one case only (SYN30-001..030 or SYN60-001..060); no manifest")
    args = parser.parse_args(argv)
    entries = build(args.seed)
    if args.case is not None:
        entries = {path: row for path, row in entries.items() if row.get("case_id") == args.case}
        if not entries:
            parser.error("unrecognized case ID; use SYN30-001 through SYN30-030 or SYN60-001 through SYN60-060")
    problems = []
    for name, obj in entries.items():
        path = args.output / name
        data = encode(obj)
        if args.check:
            if not path.is_file() or path.read_bytes() != data:
                problems.append(name)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    if args.check and args.case is None:
        for cohort in ("method30", "robustness60"):
            for path in (args.output / cohort).rglob("*.json"):
                name = path.relative_to(args.output).as_posix()
                if name not in entries:
                    problems.append("unexpected: " + name)
    if problems:
        raise SystemExit("Synthetic data check failed:\n" + "\n".join(problems))
    target = "30 + 60 synthetic cases and manifest" if args.case is None else next(iter(entries))
    print(f"{'Verified' if args.check else 'Generated'} {target} (seed {args.seed}).")


if __name__ == "__main__":
    main()
