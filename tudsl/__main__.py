"""CLI for reading synthetic cases, checking anchors and replaying repair."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from .validation import read_json, validate_case
from .validator import validate
from .workflow import conditions_from_case, run_case


def case_files(path):
    if path.is_file():
        return [path]
    if not path.is_dir():
        raise ValueError(f"no such case file or directory: {path}")
    roots = [p for p in (path/"method30", path/"robustness60") if p.is_dir()] or [path]
    paths = sorted(p for root in roots for p in root.glob("*.json"))
    if not paths:
        raise ValueError(f"no case JSON files found in {path}")
    return paths


def save_report(path, value, inputs):
    if not path:
        return
    if path.resolve() in {p.resolve() for p in inputs}:
        raise ValueError("report path matches an input file")
    if path.exists():
        raise ValueError(f"report already exists: {path}. Choose a new output path.")
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    with path.open("x", encoding="utf-8", newline="\n") as out:
        out.write(body + "\n")


def summary(result):
    return {k: result[k] for k in (
        "case_id", "initial_status96", "initial_status192", "attempted_status192",
        "final_status192", "budget96", "complete_evaluations96",
        "actual_structural_solves96", "fallback_used", "changed_fields",
    )}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    for command, help_text in [
        ("validate", "validate one input case or a directory of cases"),
        ("check", "assess the initial design on one mesh"),
        ("repair", "repair one case with a bounded search and independent final check"),
        ("batch", "run repair on all cases in a directory and report counts"),
    ]:
        p = subs.add_parser(command, help=help_text)
        p.add_argument("path", type=Path, help="case JSON file" if command in {"check", "repair"} else "case JSON file or data directory")
        if command != "validate":
            p.add_argument("--out", type=Path, help="save JSON report to a new file")
            p.add_argument("--require-pass", action="store_true", help="exit 1 for any non-PASS result")
        if command in {"repair", "batch"}:
            p.add_argument("--budget", type=int, default=11, help="maximum complete 96-element checks per case (default 11)")
        if command == "check":
            p.add_argument("--elements", type=int, choices=(96, 192), default=192)
    args = parser.parse_args(argv)
    try:
        paths = case_files(args.path)
        if args.command in {"check", "repair"} and not args.path.is_file():
            raise ValueError("please provide a single case JSON file")
        records = []
        ids = set()
        for path in paths:
            try:
                case = read_json(path)
                if args.command in {"validate", "check"}:
                    validate_case(case)
                if args.command == "validate":
                    result = {"case_id": case["case_id"]}
                elif args.command == "check":
                    complete = validate(case["initial_design"], conditions_from_case(case), n_elements=args.elements)
                    result = {"case_id": case["case_id"], "elements": args.elements, "status": complete["status"],
                              "failed": complete["hard_failed_rule_ids"], "unevaluated": complete["hard_unevaluated_rule_ids"]}
                else:
                    complete = run_case(case, budget=args.budget)
                    result = summary(complete)
                if case["case_id"] in ids:
                    raise ValueError(f"duplicate case ID {case['case_id']}")
                ids.add(case["case_id"])
                records.append(result)
            except (KeyError, ValueError) as exc:
                raise ValueError(f"{path.name}: {exc}") from exc
        if args.command == "validate":
            print(f"Validated {len(ids)} unique case(s).")
            return 0
        status_key = "status" if args.command == "check" else "final_status192"
        counts = Counter(r[status_key] for r in records)
        if args.command == "batch":
            output = {"case_count": len(ids), "status_counts192": dict(counts), "cases": records}
            printable = {k: v for k, v in output.items() if k != "cases"}
        else:
            output, printable = complete, records[0]
        save_report(args.out, output, paths)
        print(json.dumps(printable, ensure_ascii=True, allow_nan=False, indent=2))
        return int(args.require_pass and len(ids) != counts["PASS"])
    except (OSError, ValueError) as exc:
        parser.exit(2, f"error: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
