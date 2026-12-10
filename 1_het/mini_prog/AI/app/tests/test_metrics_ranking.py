from app.metrics.ranking import priority_ranking, production_hotspots, ranking_text


def fn(name, path, ccn, nloc, fan_in=None, start=1):
    return {"name": name, "filePath": path, "cyclomaticComplexity": ccn, "nloc": nloc, "fanIn": fan_in,
            "fanOut": 1, "startLine": start, "endLine": start + nloc}


def test_production_hotspots_drops_tests_and_minified_code():
    metrics = {"hotspotFunctions": [
        fn("testsWithEventMatcher", "src/test/java/org/junit/rules/ErrorCollectorTest.java", 1, 63),
        fn("getPixelValue", "src/site/js/app.min.js", 13, 1),
        fn("arrayEquals", "src/main/java/org/junit/internal/ComparisonCriteria.java", 16, 51),
    ], "hotspotFiles": [{"path": "src/test/java/FooTest.java"}, {"path": "src/main/java/Foo.java"}]}

    result = production_hotspots(metrics, 5)

    assert [f["name"] for f in result["hotspotFunctions"]] == ["arrayEquals"]
    assert [f["path"] for f in result["hotspotFiles"]] == ["src/main/java/Foo.java"]


def test_priority_ranking_combines_complexity_length_and_fan_in():
    functions = [
        fn("long_simple", "a.py", 2, 80, 0),
        fn("complex_central", "b.py", 20, 90, 30),
        fn("tiny", "c.py", 1, 3, 1),
    ]

    ranked = priority_ranking(functions)

    assert [f["name"] for f in ranked] == ["complex_central", "long_simple", "tiny"]
    assert ranked[0]["priorityScore"] == 1.0


def test_ranking_text_lists_measured_values_and_method():
    text = ranking_text([fn("run", "bottle.py", 32, 82, 1, start=3783)])

    assert "mean percentile rank of CCN, NLOC, fan-in" in text
    assert "1 | run | bottle.py | 3783-3865 | 32 | 82 | 1 | 1 | 1.0" in text
    assert ranking_text([]) == ""
