"""The annotation is a list of alternative complete groups, never one flat union."""

import json
from pathlib import Path

import pytest

from scripts.score_evidence import score_unit


def sample():
    return json.loads((Path(__file__).parents[1] / "docs/thesis/mock-run.json").read_text(encoding="utf8"))


def test_complete_group_can_have_alternative_sources():
    run = sample()
    run["traces"].reverse()
    result = score_unit(run, 1, [["old", "new"], ["direct"]])
    assert not result["first_complete_at_5"] and result["final_complete_at_5"]
    assert not score_unit(run, 1, [["old", "missing"], ["new", "missing"]])["final_complete_at_5"]
    assert score_unit(run, 1, [["old"], ["direct"]])["first_complete_at_5"]


def test_score_is_scoped_to_unit_and_rejects_missing_data():
    run = sample()
    run["traces"][1]["sub_item_id"] = "other"
    assert not score_unit(run, 1, [["old", "new"]])["final_complete_at_5"]
    with pytest.raises(ValueError):
        score_unit(run, 1, [[]])
    del run["traces"][0]["payload"]["selected_ev_ids"]
    with pytest.raises(ValueError, match="selected_ev_ids"):
        score_unit(run, 1, [["old"]])
    run["status"] = "FAILED"
    with pytest.raises(ValueError, match="Incomplete"):
        score_unit(run, 1, [["old"]])
