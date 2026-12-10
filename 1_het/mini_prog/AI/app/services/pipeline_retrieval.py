import logging
import re
from typing import Awaitable, Callable

from app.agents.requirements import detect_intents, extract_targets
from app.services.evidence_service import normalize_path, result_location
from app.services.sparse import code_tokens
from app.tools.base import Scope

logger = logging.getLogger(__name__)

CODE_KINDS = {"function", "method", "class"}
MAX_TARGETS = 6
MAX_SEEDS = 6
SEEDS_PER_TARGET = 2
MAX_EXPANSIONS = 4
MAX_TEST_FILES = 6
MAX_TEST_LINES_PER_FILE = 4
MAX_CODE_LINES = 60
MAX_SUMMARY_CHARS = 300
SEED_SCORE = 1.0
EXPANSION_SCORE = 0.5
TEST_SCORE = 0.4
EXPANSION_INTENTS = {"call_flow", "call_path", "dependency"}
TEST_PATH = re.compile(
    r"(^|/)(test|tests|testing|testcases)/|(^|/)test_[^/]*\.py$|_test\.\w+$|[^/]*Tests?\.(java|kt|cs|scala|groovy)$"
)

PayloadLookup = Callable[[Scope, dict], Awaitable[list[dict]]]


def state_scope(state: dict) -> Scope:
    return Scope(state.get("user_id"), state.get("investigation_id"), state.get("project_id"))


def question_texts(state: dict) -> tuple[str, str]:
    question = state.get("question") or ""
    return state.get("question_en") or question, question


def question_targets(state: dict) -> list[str]:
    targets, _ = extract_targets(*question_texts(state))
    return targets[:MAX_TARGETS]


def question_intents(state: dict) -> set[str]:
    return set(detect_intents(*question_texts(state)))


def split_target(target: str) -> tuple[str, str | None]:
    parts = [p for p in re.split(r"\.|::|#", target) if p]
    if not parts:
        return target, None
    return parts[-1], parts[-2] if len(parts) > 1 else None


def result_key(result: dict) -> tuple:
    location = result_location(result)
    return location["filePath"], location["symbolName"], location["startLine"]


def _owner_matches(owners: tuple[str, ...], payload: dict) -> bool:
    path = normalize_path(payload.get("path")).lower()
    stem = path.rsplit("/", 1)[-1].split(".")[0]
    return any(stem == owner or owner in path for owner in owners)


def _rank_seed(owners: tuple[str, ...], hit: dict) -> tuple:
    payload = hit.get("payload") or {}
    path = normalize_path(payload.get("path"))
    return (
        0 if _owner_matches(owners, payload) else 1,
        1 if TEST_PATH.search(path) else 0,
        path,
    )


def _owners(owner: str | None, name: str, targets: list[str]) -> tuple[str, ...]:
    if owner:
        return (owner.lower(),)
    others = [split_target(t)[0] for t in targets]
    return tuple(o.lower() for o in others if o != name and o[:1].isupper())


async def seed_symbol_hits(state: dict, lookup: PayloadLookup) -> list[dict]:
    scope = state_scope(state)
    targets = question_targets(state)
    seeds: list[dict] = []
    seen: set[tuple] = set()
    for target in targets:
        name, owner = split_target(target)
        owners = _owners(owner, name, targets)
        try:
            hits = await lookup(scope, {"qualified_name": f"{owner}.{name}"}) if owner else []
            if not hits:
                hits = await lookup(scope, {"name": name})
        except Exception as e:
            logger.warning("seed_symbol_hits hiba: %s", e)
            continue
        candidates = [h for h in hits if (h.get("payload") or {}).get("kind") in CODE_KINDS]
        candidates.sort(key=lambda h: _rank_seed(owners, h))
        if owner and any(_owner_matches(owners, h.get("payload") or {}) for h in candidates):
            candidates = [h for h in candidates if _owner_matches(owners, h.get("payload") or {})]
        for hit in candidates[:SEEDS_PER_TARGET]:
            key = result_key(hit)
            if key in seen:
                continue
            seen.add(key)
            seeds.append({**hit, "score": SEED_SCORE, "matched_vector": "symbol", "seed_target": target})
        if len(seeds) >= MAX_SEEDS:
            break
    return seeds[:MAX_SEEDS]


def merge_results(first: list[dict], rest: list[dict], limit: int) -> list[dict]:
    merged: list[dict] = []
    seen: set[tuple] = set()
    for result in [*first, *rest]:
        key = result_key(result)
        if key in seen:
            continue
        seen.add(key)
        merged.append(result)
        if len(merged) >= limit:
            break
    return merged


def lexical_terms(state: dict) -> set[str]:
    terms = set()
    for target in question_targets(state):
        name, owner = split_target(target)
        terms.add(name.lower())
        if owner:
            terms.add(owner.lower())
    return terms


def lexical_score(result: dict, terms: set[str]) -> int:
    if not terms:
        return 0
    location = result_location(result)
    name = (location["symbolName"] or "").lower()
    stem = location["filePath"].lower().rsplit("/", 1)[-1].split(".")[0]
    return sum(2 if term == name else 1 if term == stem or (term and term in name) else 0 for term in terms)


def code_text(payload: dict, max_lines: int = MAX_CODE_LINES) -> str:
    kind = payload.get("kind")
    code = payload.get("code") if kind in CODE_KINDS or kind == "test_reference" else None
    if isinstance(code, str) and code.strip():
        lines = code.splitlines()
        if len(lines) > max_lines:
            hidden = len(lines) - max_lines
            return "\n".join(lines[:max_lines]) + f"\n... ({hidden} more lines not shown)"
        return code
    return (
        payload.get("content")
        or payload.get("chunk")
        or payload.get("page_content")
        or payload.get("text")
        or payload.get("summary")
        or payload.get("code")
        or payload.get("description")
        or ""
    )


def short_summary(payload: dict) -> str:
    if payload.get("kind") not in CODE_KINDS or not payload.get("code"):
        return ""
    summary = (payload.get("summary") or "").strip().replace("\n", " ")
    return summary[:MAX_SUMMARY_CHARS]


def _callee_refs(subgraph: dict) -> list[tuple[str, str]]:
    root = str(subgraph.get("root"))
    nodes = {str(n.get("id")): n for n in subgraph.get("nodes") or []}
    refs = []
    for edge in subgraph.get("edges") or []:
        if edge.get("type") != "CALLS" or str(edge.get("source")) != root:
            continue
        node = nodes.get(str(edge.get("target"))) or {}
        props = node.get("props") or {}
        name, path = props.get("name"), props.get("filePath")
        if name and path:
            refs.append((name, normalize_path(path)))
    return refs


async def expansion_hits(state: dict, lookup: PayloadLookup, existing: list[dict]) -> list[dict]:
    if not question_intents(state) & EXPANSION_INTENTS:
        return []
    scope = state_scope(state)
    seen = {result_key(r) for r in existing}
    hits: list[dict] = []
    for subgraph in state.get("graph_subgraphs") or []:
        for name, path in _callee_refs(subgraph):
            try:
                found = await lookup(scope, {"name": name, "path": path})
            except Exception as e:
                logger.warning("expansion_hits hiba: %s", e)
                continue
            for hit in found:
                if (hit.get("payload") or {}).get("kind") not in CODE_KINDS:
                    continue
                key = result_key(hit)
                if key in seen:
                    continue
                seen.add(key)
                hits.append({**hit, "score": EXPANSION_SCORE, "matched_vector": "graph_expansion"})
                break
            if len(hits) >= MAX_EXPANSIONS:
                return hits
    return hits


async def related_test_hits(state: dict, search) -> list[dict]:
    if "impact" not in question_intents(state):
        return []
    scope = state_scope(state)
    files: dict[str, list[str]] = {}
    for target in question_targets(state)[:3]:
        name, _ = split_target(target)
        try:
            data = await search(scope, name, False, None, [], 200)
        except Exception as e:
            logger.warning("related_test_hits hiba: %s", e)
            continue
        for match in data.get("matches") or []:
            path = normalize_path(match.get("path"))
            if not path or not TEST_PATH.search(path):
                continue
            if path not in files and len(files) >= MAX_TEST_FILES:
                continue
            lines = files.setdefault(path, [])
            if len(lines) < MAX_TEST_LINES_PER_FILE:
                lines.append(f"{match.get('line')} | {(match.get('text') or '').strip()[:200]}")
    hits = []
    for path, lines in list(files.items())[:MAX_TEST_FILES]:
        hits.append({
            "score": TEST_SCORE,
            "matched_vector": "keyword",
            "payload": {"path": path, "kind": "test_reference", "name": "", "code": "\n".join(lines)},
        })
    return hits


BACKTICKED = re.compile(r"`([^`\n]{2,80})`")
CODE_LIKE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+|[a-z]+[A-Z][A-Za-z0-9]*|[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+|[a-z0-9]+_[a-z0-9_]+)\b")
MIN_UNSUPPORTED = 2
MAX_LISTED_UNSUPPORTED = 12


def _identifier_parts(token: str) -> list[str]:
    token = token.strip().lstrip("@").removesuffix("()").split("(")[0]
    if "/" in token or " " in token or not CODE_LIKE.fullmatch(token) and not token[:1].isupper():
        return []
    return [p for p in re.split(r"\.|::|#", token) if len(p) > 2]


def unsupported_identifiers(answer: str, context: str, question: str = "") -> list[str]:
    known = f"{context}\n{question}"
    found: list[str] = []
    candidates = [m.group(1) for m in BACKTICKED.finditer(answer or "")]
    candidates += [m.group(1) for m in CODE_LIKE.finditer(answer or "")]
    for token in candidates:
        parts = _identifier_parts(token)
        if not parts or re.fullmatch(r"(SOURCE|GRAPH|METRIC|HISTORY)_\d+", token):
            continue
        if all(part in known for part in parts):
            continue
        if token not in found:
            found.append(token)
    return found


def needs_answer_check(unsupported: list[str]) -> bool:
    return len(unsupported) >= MIN_UNSUPPORTED


def answer_check_prompt(answer: str, unsupported: list[str]) -> str:
    listed = ", ".join(unsupported[:MAX_LISTED_UNSUPPORTED])
    return f"""
    The ANSWER below was written from a code CONTEXT, but it mentions identifiers
    that do not appear in that context: {listed}

    Rewrite the ANSWER so that:
    - every statement that depends on those identifiers is removed, or is clearly
      marked as "not shown in the context";
    - everything else, including the source references in square brackets, the
      structure and the order, stays exactly as it is;
    - nothing new is added.

    Return only the rewritten answer.

    ANSWER:
    {answer}
    """


GRAPH_TEST_DEPTH = 2
GRAPH_TEST_LIMIT = 300
MAX_TEST_METHODS_PER_FILE = 6


def _graph_test_refs(graph, name: str) -> dict[str, list[str]]:
    starts = []
    for node in graph.find(name):
        starts.append(node)
        if node.kind == "class":
            starts.extend(graph.members(node))
    sources: list[str] = []
    for node in starts:
        edges, _ = graph.callers(node.id, GRAPH_TEST_DEPTH, GRAPH_TEST_LIMIT)
        sources += [e.source for e in edges]
        if node.kind == "class":
            sources += [e.source for e in graph.type_usages(node.id)]
    files: dict[str, list[str]] = {}
    for source in sources:
        caller = graph.nodes.get(source)
        if caller is None or not TEST_PATH.search(normalize_path(caller.path)):
            continue
        methods = files.setdefault(normalize_path(caller.path), [])
        label = caller.qualified_name
        if label not in methods and len(methods) < MAX_TEST_METHODS_PER_FILE:
            methods.append(label)
    return files


async def graph_test_hits(state: dict, graph_loader) -> list[dict]:
    if "impact" not in question_intents(state):
        return []
    try:
        graph = await graph_loader(state_scope(state))
    except Exception as e:
        logger.warning("graph_test_hits hiba: %s", e)
        return []
    files: dict[str, list[str]] = {}
    for target in question_targets(state)[:3]:
        name, _ = split_target(target)
        for path, methods in _graph_test_refs(graph, name).items():
            merged = files.setdefault(path, [])
            merged += [m for m in methods if m not in merged]
    ranked = sorted(files.items(), key=lambda kv: -len(kv[1]))[:MAX_TEST_FILES]
    return [{
        "score": TEST_SCORE,
        "matched_vector": "graph_tests",
        "payload": {"path": path, "kind": "test_reference", "name": "",
                    "code": "Test methods that call or use the target (knowledge graph):\n" + "\n".join(methods)},
    } for path, methods in ranked]


ANNOTATION_TOKEN = re.compile(r"@([A-Z][A-Za-z0-9_]*)")
MAX_ANNOTATIONS = 3
ANNOTATION_HITS_PER_NAME = 3
ANNOTATION_SCORE = 0.9
PATH_LOOKUP_LIMIT = 500
ANNOTATION_SEARCH_LIMIT = 200
HIERARCHY_SCORE = 0.95
MAX_PACKAGE_HITS = 3
SUMMARY_INTENTS = {"architecture"}


def question_annotations(state: dict) -> list[str]:
    found = []
    for text in question_texts(state):
        for match in ANNOTATION_TOKEN.finditer(text or ""):
            if match.group(1) not in found:
                found.append(match.group(1))
    return found[:MAX_ANNOTATIONS]


def _enclosing_chunk(hits: list[dict], line: int) -> dict | None:
    containing = []
    for hit in hits:
        payload = hit.get("payload") or {}
        start, end = payload.get("start_line"), payload.get("end_line")
        if payload.get("kind") in ("function", "method") and start and end and start <= line <= end:
            containing.append((end - start, hit))
    return min(containing, key=lambda pair: pair[0])[1] if containing else None


GENERIC_WORDS = {"test", "tests", "method", "methods", "class", "classes", "annotation", "annotated", "execute",
                 "executed", "each", "with", "from", "what", "which", "does", "this", "that", "when", "order"}


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 4 and word.endswith("s") else word


def _annotation_rank(chunk: dict, annotation: str, words: set[str]) -> int:
    name = ((chunk.get("payload") or {}).get("name") or "")
    parts = {_stem(p) for p in code_tokens(name)} - GENERIC_WORDS
    contains = 2 if annotation.lower() in name.lower() else 0
    return contains + 3 * len(parts & (words - {annotation.lower()}))


async def annotation_hits(state: dict, search, lookup: PayloadLookup) -> list[dict]:
    names = question_annotations(state)
    if not names:
        return []
    scope = state_scope(state)
    words = {_stem(w) for text in question_texts(state) for w in code_tokens(text) if len(w) > 3} - GENERIC_WORDS
    by_path: dict[str, list[dict]] = {}
    hits: list[dict] = []
    seen: set[tuple] = set()
    for name in names:
        try:
            data = await search(scope, f"{name}.class", False, None, [], ANNOTATION_SEARCH_LIMIT)
        except Exception as e:
            logger.warning("annotation_hits hiba: %s", e)
            continue
        chunks: dict[tuple, dict] = {}
        for match in data.get("matches") or []:
            path = normalize_path(match.get("path"))
            if not path or TEST_PATH.search(path) or not match.get("line"):
                continue
            try:
                if path not in by_path:
                    by_path[path] = await lookup(scope, {"path": path}, limit=PATH_LOOKUP_LIMIT)
            except Exception as e:
                logger.warning("annotation_hits hiba: %s", e)
                continue
            chunk = _enclosing_chunk(by_path[path], int(match["line"]))
            if chunk is not None:
                chunks.setdefault(result_key(chunk), chunk)
        ranked = sorted(chunks.values(), key=lambda c: -_annotation_rank(c, name, words))
        for chunk in [c for c in ranked if result_key(c) not in seen][:ANNOTATION_HITS_PER_NAME]:
            seen.add(result_key(chunk))
            hits.append({**chunk, "score": ANNOTATION_SCORE, "matched_vector": "annotation", "seed_target": f"@{name}"})
    return hits


async def hierarchy_hits(state: dict, lookup: PayloadLookup) -> list[dict]:
    if not question_intents(state) & SUMMARY_INTENTS:
        return []
    scope = state_scope(state)
    try:
        repository = await lookup(scope, {"kind": "repository"})
        packages = await lookup(scope, {"kind": "package"}) if question_targets(state) else []
    except Exception as e:
        logger.warning("hierarchy_hits hiba: %s", e)
        return []
    terms = {t.lower() for t in lexical_terms(state)}
    matching = [p for p in packages
                if any(term in ((p.get("payload") or {}).get("summary") or "").lower() for term in terms)]
    selected = repository[:1] + matching[:MAX_PACKAGE_HITS]
    return [{**h, "score": HIERARCHY_SCORE, "matched_vector": "hierarchy"} for h in selected]


def sparse_results(raw: list[dict]) -> list[dict]:
    results = []
    for rank, hit in enumerate(raw):
        results.append({**hit, "score": round(0.6 - 0.02 * rank, 3), "matched_vector": "bm25"})
    return results
