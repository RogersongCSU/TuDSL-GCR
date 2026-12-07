"""Exact spellings for excavation methods accepted in declared conditions."""

import re
import unicodedata


def _key(value):
    # NFKC handles full-width ASCII and Unicode Roman numerals. Whitespace and
    # case are spelling only; punctuation or word order is never fuzzily edited.
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value).strip()).casefold()


_EXCAVATION_ALIASES = {
    "全断面法": (
        "全断面法",
        "全断面开挖法",
        "全断面开挖",
        "full_face",
        "full-face",
        "full face",
        "full face method",
        "full-face method",
        "full face excavation",
        "full-face excavation",
    ),
    "台阶法": (
        "台阶法",
        "台阶开挖法",
        "台阶开挖",
        "bench_cutting",
        "bench cutting",
        "bench excavation",
        "bench excavation method",
        "bench method",
    ),
    "环形开挖预留核心土法": (
        "环形开挖预留核心土法",
        "环形开挖预留核心土",
        "环形预留核心土法",
        "环形预留核心土",
        "环形开挖留核心土法",
        "annular excavation with reserved core soil",
        "annular excavation with reserved core soil method",
        "ring excavation with reserved core soil",
    ),
    "双侧壁导坑法": (
        "双侧壁导坑法",
        "双侧壁导坑",
        "double side drift method",
        "double-side-drift method",
        "double side drift",
        "double_side_drift",
    ),
    "中隔壁法": (
        "中隔壁法",
        "中隔壁",
        "cd",
        "cd法",
        "cd method",
        "center diaphragm method",
        "centre diaphragm method",
    ),
    "交叉中隔壁法": (
        "交叉中隔壁法",
        "交叉中隔壁",
        "crd",
        "crd法",
        "crd method",
        "cross diaphragm method",
        "cross-diaphragm method",
    ),
}
_EXCAVATION_LOOKUP = {
    _key(alias): canonical
    for canonical, aliases in _EXCAVATION_ALIASES.items()
    for alias in aliases
}


def normalize_category(path, value):
    # Other categories compared by the assessor have no canonical aliases.
    return (
        _EXCAVATION_LOOKUP.get(_key(value), value)
        if path == "excavation_method" and isinstance(value, str)
        else value
    )
