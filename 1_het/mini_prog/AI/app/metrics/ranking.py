from app.services.evidence_service import normalize_path
from app.services.pipeline_retrieval import TEST_PATH

MIN_FUNCTION_NLOC = 3
RANKING_SIZE = 10
RANKING_SIGNALS = (("cyclomaticComplexity", "CCN"), ("nloc", "NLOC"), ("fanIn", "fan-in"))


def is_production_path(path: str | None) -> bool:
    path = normalize_path(path)
    return bool(path) and not TEST_PATH.search(path)


def production_hotspots(metrics: dict | None, limit: int) -> dict | None:
    if not metrics:
        return metrics
    functions = [
        f for f in metrics.get("hotspotFunctions") or []
        if is_production_path(f.get("filePath") or f.get("path")) and (f.get("nloc") or 0) >= MIN_FUNCTION_NLOC
    ]
    files = [f for f in metrics.get("hotspotFiles") or [] if is_production_path(f.get("path") or f.get("filePath"))]
    return {**metrics, "hotspotFunctions": functions[:limit], "hotspotFiles": files[:limit],
            "rankingCandidates": functions}


def _percentiles(values: list[float]) -> list[float]:
    if len(values) <= 1:
        return [1.0 for _ in values]
    ordered = sorted(values)
    return [ordered.index(v) / (len(values) - 1) for v in values]


def priority_ranking(functions: list[dict], size: int = RANKING_SIZE) -> list[dict]:
    if not functions:
        return []
    columns = {key: _percentiles([float(f.get(key) or 0) for f in functions]) for key, _ in RANKING_SIGNALS}
    ranked = []
    for index, f in enumerate(functions):
        score = sum(columns[key][index] for key, _ in RANKING_SIGNALS) / len(RANKING_SIGNALS)
        ranked.append({**f, "priorityScore": round(score, 2)})
    ranked.sort(key=lambda f: (-f["priorityScore"], -(f.get("cyclomaticComplexity") or 0)))
    return ranked[:size]


def ranking_text(functions: list[dict]) -> str:
    ranked = priority_ranking(functions)
    if not ranked:
        return ""
    signals = ", ".join(label for _, label in RANKING_SIGNALS)
    lines = [
        f"Priority score = mean percentile rank of {signals} among the {len(functions)} production functions "
        "returned by the metrics backend (1.00 = highest on every signal). Test code is excluded.",
        "rank | function | file | lines | CCN | NLOC | fan-in | fan-out | score",
    ]
    for rank, f in enumerate(ranked, start=1):
        name = f.get("longName") or f.get("name") or "?"
        if f.get("className") and "::" not in name and "." not in name:
            name = f"{f['className']}.{name}"
        lines.append(" | ".join(str(v) for v in (
            rank, name.split("(")[0], normalize_path(f.get("filePath") or f.get("path")),
            f"{f.get('startLine')}-{f.get('endLine')}", f.get("cyclomaticComplexity"), f.get("nloc"),
            f.get("fanIn") if f.get("fanIn") is not None else "n/a",
            f.get("fanOut") if f.get("fanOut") is not None else "n/a", f["priorityScore"],
        )))
    return "\n".join(lines)
