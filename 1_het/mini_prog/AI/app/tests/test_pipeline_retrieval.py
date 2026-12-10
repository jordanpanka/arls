import pytest

from app.services import rag_graph
from app.services.pipeline_retrieval import (
    code_text,
    expansion_hits,
    lexical_score,
    seed_symbol_hits,
    split_target,
    related_test_hits,
)


def hit(name, path, kind="method", code="def x():\n    pass", start=1):
    return {"payload": {"name": name, "path": path, "kind": kind, "code": code, "summary": f"summary of {name}",
                        "start_line": start, "end_line": start + 1}, "score": None}


def fake_lookup(index):
    async def lookup(scope, match, limit=50):
        return [h for h in index if all(h["payload"].get(k) == v for k, v in match.items())][:limit]
    return lookup


def test_split_target_handles_qualified_names():
    assert split_target("BlockJUnit4ClassRunner.methodBlock") == ("methodBlock", "BlockJUnit4ClassRunner")
    assert split_target("RuleChain") == ("RuleChain", None)


@pytest.mark.asyncio
async def test_seed_hits_prefer_the_owner_class_and_skip_tests():
    index = [
        hit("methodBlock", "src/test/java/org/junit/FooTest.java"),
        hit("methodBlock", "src/main/java/org/junit/runners/BlockJUnit4ClassRunner.java"),
        hit("methodBlock", "src/main/java/org/junit/runners/Other.java"),
    ]
    state = {"question_en": "Which statements does BlockJUnit4ClassRunner.methodBlock wrap?"}

    seeds = await seed_symbol_hits(state, fake_lookup(index))

    assert [s["payload"]["path"] for s in seeds] == ["src/main/java/org/junit/runners/BlockJUnit4ClassRunner.java"]
    assert seeds[0]["matched_vector"] == "symbol"
    assert seeds[0]["score"] == 1.0


@pytest.mark.asyncio
async def test_seed_hits_ignore_failing_lookups():
    async def broken(scope, match):
        raise RuntimeError("qdrant down")

    assert await seed_symbol_hits({"question_en": "What does RuleChain do?"}, broken) == []


def test_code_text_prefers_code_and_truncates():
    payload = {"kind": "method", "code": "\n".join(f"line {i}" for i in range(100)), "summary": "short"}

    text = code_text(payload, max_lines=10)

    assert text.startswith("line 0")
    assert "line 9" in text and "line 10\n" not in text
    assert "90 more lines not shown" in text


def test_code_text_falls_back_to_summary_without_code():
    assert code_text({"kind": "function", "summary": "only summary"}) == "only summary"


def test_lexical_score_rewards_exact_symbol_names():
    terms = {"methodblock", "blockjunit4classrunner"}
    exact = hit("methodBlock", "src/main/java/org/junit/runners/BlockJUnit4ClassRunner.java")
    other = hit("run", "src/main/java/org/junit/runner/JUnitCore.java")

    assert lexical_score(exact, terms) > lexical_score(other, terms) == 0


@pytest.mark.asyncio
async def test_expansion_adds_callee_code_for_call_flow_questions():
    index = [hit("runLeaf", "src/ParentRunner.java", start=10)]
    subgraph = {
        "root": "r",
        "nodes": [{"id": "r", "props": {"name": "runChild", "filePath": "src/Block.java"}},
                  {"id": "c", "props": {"name": "runLeaf", "filePath": "src/ParentRunner.java"}}],
        "edges": [{"source": "r", "target": "c", "type": "CALLS"}],
    }
    state = {"question_en": "Trace the execution path of runChild", "graph_subgraphs": [subgraph]}

    hits = await expansion_hits(state, fake_lookup(index), [])

    assert [h["payload"]["name"] for h in hits] == ["runLeaf"]
    assert hits[0]["matched_vector"] == "graph_expansion"


@pytest.mark.asyncio
async def test_expansion_is_skipped_for_other_questions():
    state = {"question_en": "What is the purpose of RuleChain?", "graph_subgraphs": [{"root": "r", "nodes": [], "edges": []}]}

    assert await expansion_hits(state, fake_lookup([]), []) == []


@pytest.mark.asyncio
async def test_test_references_keep_only_test_files_for_impact_questions():
    async def search(scope, pattern, is_regex, glob, extensions, max_results):
        return {"matches": [
            {"path": "src/main/java/org/junit/rules/RuleChain.java", "line": 5, "text": "class RuleChain"},
            {"path": "src/test/java/org/junit/rules/RuleChainTest.java", "line": 12, "text": "RuleChain.outerRule(a)"},
        ]}

    state = {"question_en": "Which components and tests are affected by changing RuleChain?"}

    hits = await related_test_hits(state, search)

    assert [h["payload"]["path"] for h in hits] == ["src/test/java/org/junit/rules/RuleChainTest.java"]
    assert "outerRule" in hits[0]["payload"]["code"]


@pytest.mark.asyncio
async def test_filter_results_puts_seeds_before_vector_hits():
    seed = {**hit("methodBlock", "src/Block.java"), "score": 1.0, "matched_vector": "symbol"}
    state = {
        "seed_results": [seed],
        "results": [{"score": 0.9, "payload": {"path": "a.py", "name": "a", "kind": "function"}},
                    {"score": 0.2, "payload": {"path": "b.py", "name": "b", "kind": "function"}}],
    }

    result = await rag_graph.filter_results(state)

    assert [r["payload"]["name"] for r in result["top_results"]] == ["methodBlock", "a"]


@pytest.mark.asyncio
async def test_build_context_shows_code_with_summary_line():
    state = {"top_results": [{"score": 0.8, "matched_vector": "summary",
                              "payload": {"path": "src/a.py", "kind": "function", "name": "f",
                                          "code": "def f():\n    return 1", "summary": "Returns one."}}]}

    result = await rag_graph.build_context(state)

    assert "def f():" in result["context"]
    assert "Summary: Returns one." in result["context"]


@pytest.mark.asyncio
async def test_expand_context_respects_overrides(monkeypatch):
    called = []

    async def fake_expansion(state, lookup, existing):
        called.append("expansion")
        return []

    async def fake_tests(state, search):
        called.append("tests")
        return []

    monkeypatch.setattr(rag_graph, "expansion_hits", fake_expansion)
    monkeypatch.setattr(rag_graph, "related_test_hits", fake_tests)
    state = {"top_results": [hit("f", "a.py")], "use_graph_expansion": False, "use_test_references": False}

    await rag_graph.expand_context(state)

    assert called == []


@pytest.mark.asyncio
async def test_seed_hits_use_other_question_targets_as_owner():
    index = [
        hit("methodBlock", "src/main/java/org/junit/experimental/theories/Theories.java", start=168),
        hit("methodBlock", "src/main/java/org/junit/runners/BlockJUnit4ClassRunner.java", start=303),
    ]
    state = {"question_en": "Which statements does BlockJUnit4ClassRunner wrap around a test in methodBlock?"}

    seeds = await seed_symbol_hits(state, fake_lookup(index))

    method_seeds = [s for s in seeds if s["payload"]["name"] == "methodBlock"]
    assert method_seeds[0]["payload"]["path"].endswith("BlockJUnit4ClassRunner.java")


def test_test_path_ignores_production_classes_named_test():
    from app.services.pipeline_retrieval import TEST_PATH

    assert TEST_PATH.search("src/test/java/org/junit/rules/RuleChainTest.java")
    assert TEST_PATH.search("test/test_router.py")
    assert TEST_PATH.search("src/tests/junit/org/apache/tools/ant/ProjectTest.java")
    assert not TEST_PATH.search("src/main/java/org/junit/runners/model/TestClass.java")
    assert not TEST_PATH.search("src/main/java/org/junit/rules/TestWatchman.java")


def test_unsupported_identifiers_flags_only_code_missing_from_context():
    from app.services.pipeline_retrieval import needs_answer_check, unsupported_identifiers

    context = "class BlockJUnit4ClassRunner { Statement methodBlock(FrameworkMethod m) { withBefores(m); } }"
    answer = ("`methodBlock` calls `withBefores` [SOURCE_1]; the `expected` value is checked by "
              "`ExpectException` and JUnit 5 uses `@BeforeEach`.")

    unsupported = unsupported_identifiers(answer, context)

    assert "methodBlock" not in unsupported and "withBefores" not in unsupported
    assert "expected" not in unsupported and "SOURCE_1" not in unsupported
    assert "ExpectException" in unsupported and "@BeforeEach" in unsupported
    assert needs_answer_check(unsupported)


@pytest.mark.asyncio
async def test_generate_answer_revises_answers_with_unsupported_identifiers(monkeypatch):
    prompts = []

    async def fake_llm(prompt, *a, **k):
        prompts.append(prompt)
        if len(prompts) == 1:
            return "`run` calls `FooRunner` and `BarHelper` [SOURCE_1]."
        return "`run` is shown [SOURCE_1]; the rest is not shown in the context."

    monkeypatch.setattr(rag_graph, "call_llm", fake_llm)
    state = {"question": "What does run do?", "context": "[SOURCE_1]\ndef run(): pass", "retrieval_time_ms": 0}

    result = await rag_graph.generate_answer(state)

    assert len(prompts) == 2
    assert "FooRunner" in prompts[1]
    assert result["answer_en"].endswith("not shown in the context.")


@pytest.mark.asyncio
async def test_generate_answer_skips_revision_when_answer_is_supported(monkeypatch):
    prompts = []

    async def fake_llm(prompt, *a, **k):
        prompts.append(prompt)
        return "`run` returns nothing [SOURCE_1]."

    monkeypatch.setattr(rag_graph, "call_llm", fake_llm)
    state = {"question": "What does run do?", "context": "[SOURCE_1]\ndef run(): pass", "retrieval_time_ms": 0}

    await rag_graph.generate_answer(state)

    assert len(prompts) == 1


@pytest.mark.asyncio
async def test_graph_test_hits_collect_test_callers_of_the_target():
    from app.services.pipeline_retrieval import graph_test_hits
    from app.tools.code_graph import CodeGraph, CodeGraphData

    data = CodeGraphData(
        classes=[
            {"id": "c1", "name": "BaseRequest", "path": "bottle.py", "startLine": 1, "endLine": 50},
            {"id": "c2", "name": "TestSignedCookies", "path": "test/test_securecookies.py", "startLine": 1, "endLine": 40},
        ],
        functions=[
            {"id": "f1", "name": "get_cookie", "path": "bottle.py", "startLine": 10, "endLine": 20},
            {"id": "t1", "name": "testValid", "path": "test/test_securecookies.py", "startLine": 5, "endLine": 9},
            {"id": "p1", "name": "helper", "path": "bottle.py", "startLine": 90, "endLine": 95},
        ],
        calls=[
            {"callerId": "t1", "calleeId": "f1", "calleePath": "bottle.py", "calleeName": "get_cookie"},
            {"callerId": "p1", "calleeId": "f1", "calleePath": "bottle.py", "calleeName": "get_cookie"},
        ],
    )
    graph = CodeGraph(data)

    async def loader(scope):
        return graph

    state = {"question_en": "Which components are affected when changing get_cookie verification?"}

    hits = await graph_test_hits(state, loader)

    assert [h["payload"]["path"] for h in hits] == ["test/test_securecookies.py"]
    assert "TestSignedCookies.testValid" in hits[0]["payload"]["code"]
