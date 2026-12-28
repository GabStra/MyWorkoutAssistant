from exercise_motion_v2.orchestrate import generate


def test_reports_each_missing_asset_before_work(tmp_path, monkeypatch):
    monkeypatch.setattr(generate, "BODY_MODELS", tmp_path / "body_models")
    three = tmp_path / "three.js"
    assert len(generate.missing_assets(three, skip_review=False)) == 2
    (tmp_path / "body_models").mkdir()
    assert generate.missing_assets(three, skip_review=True) == []
    three.write_text("")
    assert generate.missing_assets(three, skip_review=False) == []
