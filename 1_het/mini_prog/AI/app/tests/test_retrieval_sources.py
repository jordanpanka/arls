import pytest

from app.services.pipeline_retrieval import annotation_hits, hierarchy_hits, seed_symbol_hits, sparse_results


def hit(name, path, kind="method", start=1, end=None):
    return {"payload": {"name": name, "path": path, "kind": kind, "code": "x", "summary": f"summary of {name}",
                        "start_line": start, "end_line": end or start + 1}, "score": None}


def fake_lookup(index):
    async def lookup(scope, match, limit=50):
        return [h for h in index if all(h["payload"].get(k) == v for k, v in match.items())][:limit]
    return lookup


@pytest.mark.asyncio
async def test_seed_hits_prefer_qualified_names_when_indexed():
    index = [
        hit("methodBlock", "src/main/java/org/junit/experimental/theories/Theories.java", start=168),
        hit("methodBlock", "src/main/java/org/junit/runners/BlockJUnit4ClassRunner.java", start=303),
    ]
    index[1]["payload"]["qualified_name"] = "BlockJUnit4ClassRunner.methodBlock"
    state = {"question_en": "What does BlockJUnit4ClassRunner.methodBlock build?"}

    seeds = await seed_symbol_hits(state, fake_lookup(index))

    assert [s["payload"]["start_line"] for s in seeds] == [303]


@pytest.mark.asyncio
async def test_annotation_hits_map_class_literals_to_enclosing_production_methods():
    path = "src/main/java/org/junit/runners/BlockJUnit4ClassRunner.java"
    index = [hit("withBefores", path, start=373, end=379), hit("BlockJUnit4ClassRunner", path, kind="class", start=63, end=473)]

    async def search(scope, pattern, is_regex, glob, extensions, max_results):
        assert pattern == "Before.class"
        return {"matches": [{"path": "src/test/java/org/junit/SomeTest.java", "line": 5}, {"path": path, "line": 375}]}

    hits = await annotation_hits({"question_en": "How are methods annotated with @Before executed?"}, search, fake_lookup(index))

    assert [h["payload"]["name"] for h in hits] == ["withBefores"]
    assert hits[0]["matched_vector"] == "annotation"


@pytest.mark.asyncio
async def test_annotation_hits_skip_questions_without_annotations():
    async def search(*a):
        raise AssertionError("must not search")

    assert await annotation_hits({"question_en": "What does RuleChain do?"}, search, fake_lookup([])) == []


@pytest.mark.asyncio
async def test_hierarchy_hits_only_for_architecture_questions():
    index = [
        {"payload": {"kind": "repository", "path": ".", "name": ".", "summary": "Ant has a parser and an engine."}},
        {"payload": {"kind": "package", "path": "src/main/org/apache/tools/ant/helper", "name": "helper",
                     "summary": "ProjectHelper2 parses build files."}},
        {"payload": {"kind": "package", "path": "src/main/org/apache/tools/ant/types", "name": "types",
                     "summary": "FileSet and PatternSet."}},
    ]

    hits = await hierarchy_hits({"question_en": "Why are ProjectHelper2 and Project separate responsibilities?"}, fake_lookup(index))
    none = await hierarchy_hits({"question_en": "What does ProjectHelper2 parse?"}, fake_lookup(index))

    assert [h["payload"]["kind"] for h in hits] == ["repository", "package"]
    assert hits[1]["payload"]["name"] == "helper"
    assert none == []


def test_sparse_results_get_rank_based_scores():
    results = sparse_results([{"payload": {"name": "a"}}, {"payload": {"name": "b"}}])

    assert [r["score"] for r in results] == [0.6, 0.58]
    assert {r["matched_vector"] for r in results} == {"bm25"}
