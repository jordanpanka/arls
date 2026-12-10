import pytest

from app.services import hierarchy_service
from app.services.sparse import code_tokens, sparse_vector
from app.services.symbol_metadata import annotations, owner_index, owner_of, qualified_name
from app.tools.base import Scope


def test_code_tokens_split_identifiers():
    tokens = code_tokens("BlockJUnit4ClassRunner.methodBlock(get_cookie)")

    assert {"blockjunit4classrunner", "methodblock", "method", "block", "get_cookie", "cookie"} <= set(tokens)


def test_sparse_vector_is_sorted_and_weighted():
    vector = sparse_vector("run run run stop")

    assert vector["indices"] == sorted(vector["indices"])
    assert len(vector["indices"]) == 2
    assert max(vector["values"]) > min(vector["values"])


def test_symbol_metadata_resolves_owner_and_annotations():
    owners = owner_index([{"class": "BlockJUnit4ClassRunner", "method": "withBefores", "start_line": 373, "end_line": 379}])
    code = "@Deprecated\n@Override\nprotected Statement withBefores(FrameworkMethod m) {\n  @SuppressWarnings x\n}"

    owner = owner_of("withBefores", 373, owners)

    assert qualified_name("withBefores", owner) == "BlockJUnit4ClassRunner.withBefores"
    assert qualified_name("run", None) == "run"
    assert annotations(code, "withBefores") == ["Deprecated", "Override"]


def test_group_by_package_and_prompts():
    points = [
        {"payload": {"kind": "class", "name": "Router", "path": "bottle.py", "summary": "Matches routes."}},
        {"payload": {"kind": "function", "name": "add", "path": "pkg/a.py", "summary": "Adds."}},
        {"payload": {"kind": "package", "name": "pkg", "path": "pkg", "summary": "old"}},
    ]

    packages = hierarchy_service.group_by_package(points)

    assert set(packages) == {".", "pkg"}
    assert "class Router (bottle.py): Matches routes." in hierarchy_service.package_prompt(".", packages["."])
    assert "- pkg: Adds things." in hierarchy_service.repository_prompt({"pkg": "Adds things."})


@pytest.mark.asyncio
async def test_build_hierarchy_writes_package_and_repository_points(monkeypatch):
    written = {}

    async def fake_scroll(http, scope, kinds):
        return [{"payload": {"kind": "function", "name": "add", "path": "pkg/a.py", "summary": "Adds numbers."}}]

    async def fake_delete(http, scope):
        written["deleted"] = True

    class FakeResponse:
        def raise_for_status(self):
            pass

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            pass

        async def put(self, url, json):
            written["points"] = json["points"]
            return FakeResponse()

    async def llm(prompt):
        return "Repository overview." if "architecture" in prompt else "Package pkg adds numbers."

    async def embed(http, text):
        return [0.1, 0.2]

    monkeypatch.setattr(hierarchy_service, "_scroll", fake_scroll)
    monkeypatch.setattr(hierarchy_service, "_delete_hierarchy", fake_delete)
    monkeypatch.setattr(hierarchy_service.httpx, "AsyncClient", FakeClient)

    result = await hierarchy_service.build_hierarchy(Scope(2, 3, 4), llm, embed)

    assert result == {"packages": 1, "repository": True}
    assert written["deleted"]
    assert [p["payload"]["kind"] for p in written["points"]] == ["package", "repository"]
    assert written["points"][0]["payload"]["projectId"] == 4
    assert written["points"][0]["vector"] == {"code": [0.1, 0.2], "summary": [0.1, 0.2]}
