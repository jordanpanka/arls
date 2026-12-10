import posixpath
import uuid
from collections import defaultdict

import httpx

from app.config import QDRANT_COLLECTION, QDRANT_URL
from app.services.evidence_service import language_for_path, normalize_path
from app.tools.base import Scope
from app.tools.defaults import scope_filter

CODE_KINDS = ["class", "function", "method"]
HIERARCHY_KINDS = ["package", "repository"]
SCROLL_PAGE = 256
MAX_ENTRIES_PER_PACKAGE = 40
MAX_ENTRY_CHARS = 220
MAX_PACKAGES = 150
MAX_PACKAGES_IN_REPOSITORY = 60
ROOT_PACKAGE = "."


def package_of(path: str) -> str:
    return posixpath.dirname(normalize_path(path)) or ROOT_PACKAGE


def group_by_package(points: list[dict]) -> dict[str, list[dict]]:
    packages: dict[str, list[dict]] = defaultdict(list)
    for point in points:
        payload = point.get("payload") or {}
        if payload.get("kind") in CODE_KINDS and payload.get("summary") and payload.get("path"):
            packages[package_of(payload["path"])].append(payload)
    return dict(packages)


def package_prompt(package: str, entries: list[dict]) -> str:
    lines = []
    for entry in sorted(entries, key=lambda e: (e.get("kind") != "class", e.get("path") or "", e.get("start_line") or 0)):
        summary = " ".join((entry.get("summary") or "").split())[:MAX_ENTRY_CHARS]
        lines.append(f"- {entry.get('kind')} {entry.get('name')} ({posixpath.basename(entry.get('path') or '')}): {summary}")
        if len(lines) >= MAX_ENTRIES_PER_PACKAGE:
            break
    listing = "\n".join(lines)
    return f"""
    Summarise the package (directory) "{package}" of a source code repository for a developer.
    Use ONLY the component summaries below. In 4-8 sentences, state the package's responsibility,
    its main classes and functions, and how they work together. Name concrete classes and functions.
    Do not invent components that are not listed. Return only the summary.

    Components:
    {listing}
    """


def repository_prompt(package_summaries: dict[str, str]) -> str:
    listing = "\n".join(f"- {package}: {' '.join(summary.split())[:400]}"
                        for package, summary in list(package_summaries.items())[:MAX_PACKAGES_IN_REPOSITORY])
    return f"""
    Describe the architecture of a source code repository for a developer, using ONLY the package
    summaries below. Name the major subsystems, their responsibilities, the packages that implement
    them and how they depend on each other. Do not invent packages. Return only the description.

    Packages:
    {listing}
    """


async def _scroll(http: httpx.AsyncClient, scope: Scope, kinds: list[str]) -> list[dict]:
    must = scope_filter(scope) + [{"key": "kind", "match": {"any": kinds}}]
    points, offset = [], None
    while True:
        body = {"filter": {"must": must}, "limit": SCROLL_PAGE, "with_payload": True, "with_vector": False}
        if offset is not None:
            body["offset"] = offset
        response = await http.post(f"{QDRANT_URL}/collections/{QDRANT_COLLECTION}/points/scroll", json=body)
        response.raise_for_status()
        result = response.json().get("result") or {}
        points += result.get("points") or []
        offset = result.get("next_page_offset")
        if offset is None:
            return points


async def _delete_hierarchy(http: httpx.AsyncClient, scope: Scope):
    must = scope_filter(scope) + [{"key": "kind", "match": {"any": HIERARCHY_KINDS}}]
    response = await http.post(f"{QDRANT_URL}/collections/{QDRANT_COLLECTION}/points/delete?wait=true",
                               json={"filter": {"must": must}})
    response.raise_for_status()


def hierarchy_point(scope: Scope, kind: str, name: str, summary: str, vector: list[float]) -> dict:
    return {
        "id": str(uuid.uuid4()),
        "vector": {"code": vector, "summary": vector},
        "payload": {
            "userId": scope.user_id,
            "investigationId": scope.investigation_id,
            "projectId": scope.project_id,
            "docName": name,
            "path": name,
            "kind": kind,
            "name": name,
            "summary": summary,
            "language": language_for_path(name),
        },
    }


async def build_hierarchy(scope: Scope, llm, embed) -> dict:
    async with httpx.AsyncClient(timeout=600) as http:
        packages = group_by_package(await _scroll(http, scope, CODE_KINDS))
        ranked = sorted(packages.items(), key=lambda kv: -len(kv[1]))[:MAX_PACKAGES]
        summaries: dict[str, str] = {}
        points = []
        for package, entries in sorted(ranked):
            summary = (await llm(package_prompt(package, entries))).strip()
            vector = await embed(http, summary) if summary else []
            if not vector:
                continue
            summaries[package] = summary
            points.append(hierarchy_point(scope, "package", package, summary, vector))
        if summaries:
            overview = (await llm(repository_prompt(summaries))).strip()
            vector = await embed(http, overview) if overview else []
            if vector:
                points.append(hierarchy_point(scope, "repository", ROOT_PACKAGE, overview, vector))
        await _delete_hierarchy(http, scope)
        if points:
            response = await http.put(f"{QDRANT_URL}/collections/{QDRANT_COLLECTION}/points?wait=true",
                                      json={"points": points})
            response.raise_for_status()
    return {"packages": len(summaries), "repository": any(p["payload"]["kind"] == "repository" for p in points)}
