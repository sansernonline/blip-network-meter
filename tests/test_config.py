import json

import blip


def test_creates_config_file_with_all_default_keys(tmp_path):
    # TC-040 / FR-601, FR-602
    path = tmp_path / "config.json"
    blip.Config(path)
    assert path.exists()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert set(saved.keys()) == set(blip.DEFAULT_CONFIG.keys())
    assert saved["process_monitor"] is False


def test_does_not_touch_an_existing_config_file(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"unit": "bits"}), encoding="utf-8")
    cfg = blip.Config(path)
    assert cfg["unit"] == "bits"
    # missing keys still fall back to their defaults
    assert cfg["poll_idle"] == blip.DEFAULT_CONFIG["poll_idle"]


def test_corrupt_config_falls_back_to_defaults_without_overwriting_file(tmp_path):
    # TC-048 / FR-603
    path = tmp_path / "config.json"
    path.write_text("{not valid json", encoding="utf-8")
    cfg = blip.Config(path)
    assert cfg["unit"] == "bytes"
    assert cfg["poll_idle"] == 5
    # the broken file on disk must be left exactly as the user had it
    assert path.read_text(encoding="utf-8") == "{not valid json"


def test_config_with_non_object_json_falls_back_to_defaults(tmp_path):
    path = tmp_path / "config.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")
    cfg = blip.Config(path)
    assert cfg["unit"] == "bytes"


def test_unknown_keys_in_config_are_ignored(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"unit": "bytes", "made_up_key": 123}), encoding="utf-8")
    cfg = blip.Config(path)
    assert "made_up_key" not in cfg.data
