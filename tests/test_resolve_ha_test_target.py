"""Keep rolling HA CI current without mixing runtime and helper versions."""

from unittest.mock import Mock

import pytest

from scripts import resolve_ha_test_target as resolver


def test_minimum_needs_no_network(monkeypatch):
    read = Mock(side_effect=AssertionError("Unexpected network request"))
    monkeypatch.setattr(resolver, "_read_json", read)
    assert resolver.resolve_target("2024.8.0") == ("2024.8.0", "")
    read.assert_not_called()


def test_latest_resolves_matching_tag_without_sending_token_to_pypi(monkeypatch):
    commit = "a" * 40
    read = Mock(side_effect=[{"info": {"version": "2026.12.1"}}, {"sha": commit}])
    monkeypatch.setattr(resolver, "_read_json", read)
    assert resolver.resolve_target("latest", token="test-token") == ("2026.12.1", commit)
    assert read.call_args_list[0].args == ("https://pypi.org/pypi/homeassistant/json",)
    assert read.call_args_list[0].kwargs == {}
    read.assert_called_with(
        "https://api.github.com/repos/home-assistant/core/commits/2026.12.1",
        token="test-token",
    )


@pytest.mark.parametrize("version", ["2026.12.0b6", "2026.12.0rc1", "main", "2026.12.0\n", None])
def test_latest_rejects_nonstable_or_invalid_metadata(monkeypatch, version):
    read = Mock(return_value={"info": {"version": version}})
    monkeypatch.setattr(resolver, "_read_json", read)
    with pytest.raises(ValueError, match="stable"):
        resolver.resolve_target("latest")
    assert read.call_count == 1


@pytest.mark.parametrize("commit", ["main", "a" * 39, "a" * 40 + "\n", None])
def test_latest_rejects_invalid_helper_commit(monkeypatch, commit):
    monkeypatch.setattr(resolver, "_read_json", Mock(side_effect=[
        {"info": {"version": "2026.12.0"}}, {"sha": commit},
    ]))
    with pytest.raises(ValueError, match="commit SHA"):
        resolver.resolve_target("latest")


def test_resolution_failure_does_not_fall_back_to_old_ha(monkeypatch):
    monkeypatch.setattr(resolver, "_read_json", Mock(side_effect=OSError("offline")))
    with pytest.raises(OSError):
        resolver.resolve_target("latest")


def test_main_appends_step_outputs(monkeypatch, tmp_path):
    output = tmp_path / "output"
    output.write_text("existing=yes\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setattr("sys.argv", ["resolve_ha_test_target.py", "2024.8.0"])
    resolver.main()
    assert output.read_text(encoding="utf-8") == (
        "existing=yes\nversion=2024.8.0\nhelper_commit=\n"
    )
