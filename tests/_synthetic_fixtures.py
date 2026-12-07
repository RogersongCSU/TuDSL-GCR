"""Generate isolated test inputs on demand without writing to the checkout."""
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
import runpy


ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def _entries():
    module = runpy.run_path(str(ROOT / "tools" / "generate_cases.py"))
    return module["build"](module["DEFAULT_SEED"])


def fixture(case_id):
    cohort = "method30" if case_id.startswith("SYN30-") else "robustness60"
    return deepcopy(_entries()[f"{cohort}/{case_id}.json"])


def suite(name):
    prefix = name + "/"
    return [deepcopy(value) for path, value in sorted(_entries().items())
            if path.startswith(prefix)]


def strata():
    return deepcopy(_entries()["manifest.json"]["strata"])
