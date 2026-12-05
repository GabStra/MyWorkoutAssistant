import json

import pytest

from exercise_motion_pkg.source_review_observations import (
    parse_source_observation,
    source_observation_schema,
    parse_source_factor,
    source_factor_request,
)


def response():
    # Synthetic protocol fixture only, not a visual ground-truth annotation.
    return {"observations": dict.fromkeys(("beginning", "middle", "ending"), "unclear"),
            "returnVisible": "unclear", "objectShape": "occluded",
            "heelBehavior": "occluded", "uncertainty": "insufficient evidence"}


def test_comparison_schemas_differ_only_in_order():
    assert source_observation_schema(observation_first=True)["properties"] == (
        source_observation_schema(observation_first=False)["properties"])
    assert parse_source_observation(json.dumps(response()), finish_reason="stop") == response()


@pytest.mark.parametrize("failure", ["length", "missing", "extra", "oversized", "duplicate"])
def test_incomplete_or_unbounded_observations_are_not_repaired(failure):
    value = response()
    reason = "stop"
    if failure == "length":
        reason = "length"
    elif failure == "missing":
        del value["observations"]["ending"]
    elif failure == "extra":
        value["approved"] = True
    elif failure == "oversized":
        value["objectShape"] = "x" * 181
    raw = json.dumps(value)
    if failure == "duplicate":
        raw = raw[:-1] + ', "returnVisible": "yes"}'
    with pytest.raises(ValueError):
        parse_source_observation(raw, finish_reason=reason)


def test_factored_protocol_keeps_uncertainty_without_prose_or_admission():
    for factor in ("excursion", "object", "shoes"):
        _, schema = source_factor_request(factor)
        value = dict.fromkeys(schema["required"], "unclear")
        assert parse_source_factor(json.dumps(value), factor=factor, finish_reason="stop") == value
        assert all("enum" in field for field in schema["properties"].values())
        assert not {"approved", "stationary", "equipment"} & value.keys()


@pytest.mark.parametrize("raw,reason", [
    ('{"excursion":"absent","return":"visible"}', "stop"),
    ('{"excursion":"unclear","return":"visible"}', "stop"),
    ('{"excursion":"visible","return":"visible","approved":true}', "stop"),
    ('{"excursion":"visible","return":"visible","return":"absent"}', "stop"),
    ('{"excursion":"visible","return":"vis"}', "stop"),
    ('{"excursion":"visible","return":"visible"}', "length"),
])
def test_factored_protocol_rejects_malformed_or_contradictory_claims(raw, reason):
    with pytest.raises(ValueError):
        parse_source_factor(raw, factor="excursion", finish_reason=reason)
