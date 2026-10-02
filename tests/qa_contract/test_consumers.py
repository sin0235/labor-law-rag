import copy

from contracts.qa.v1.examples.consumer_demo import (
    evaluate,
    generate_direct,
    render_citations,
    run_all,
)
from contracts.qa.v1.loader import cases, consumer_input


def test_four_consumers_share_one_fixture():
    item = next(item for item in cases() if item["case_id"] == "direct_answer")
    source = consumer_input(item)
    generated = generate_direct(source)
    assert evaluate(item, generated)["structural"]["verdict"] == "PASS"
    assert len(render_citations(source, generated)) == 1
    assert len(run_all()) == len(cases())


def test_citation_renderer_rejects_forged_locator():
    item = next(item for item in cases() if item["case_id"] == "direct_answer")
    response = copy.deepcopy(item["expected"]["qa_response"])
    response["citations"][0]["source_locator"] = "$.forged"
    try:
        render_citations(consumer_input(item), response)
    except ValueError:
        pass
    else:
        raise AssertionError("forged locator was rendered")
