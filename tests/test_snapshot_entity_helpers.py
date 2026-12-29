"""Unit tests for snapshot entity helpers."""

from __future__ import annotations

import asyncio
from enum import Enum
import sys
import types

if __package__:
    from tests import module_stubs
else:
    import module_stubs


def _load_snapshot_entities_module():
    class EntityCategory(str, Enum):
        CONFIG = "config"

    class HomeAssistantError(Exception):
        """Base Home Assistant error stub."""

    class ServiceValidationError(HomeAssistantError):
        """Service validation error stub."""

    module_stubs.install_entity_stubs(EntityCategory=EntityCategory)
    module_stubs.install_module_stub(
        "homeassistant.exceptions",
        HomeAssistantError=HomeAssistantError,
        ServiceValidationError=ServiceValidationError,
    )
    module_stubs.install_module_stub(
        "custom_components.unifi_unas.device", build_device_info=lambda *args, **kwargs: {}
    )
    return module_stubs.load_integration_module("snapshot_entities")


snapshot_entities_module = _load_snapshot_entities_module()
snapshot_types_module = sys.modules["custom_components.unifi_unas.snapshot_types"]


def _load_switch_module():
    class SwitchEntity:
        """Switch entity stub."""

    module_stubs.install_module_stub("homeassistant.components.switch", SwitchEntity=SwitchEntity)
    module_stubs.install_module_stub(
        "custom_components.unifi_unas.const",
        CONF_SNAPSHOT_BUTTONS_ENABLED="snapshot_buttons_enabled",
        DEFAULT_SNAPSHOT_BUTTONS_ENABLED=True,
        DOMAIN="unifi_unas",
    )
    return module_stubs.load_integration_module("switch")


switch_module = _load_switch_module()


def _coordinator(*, snapshot_settings=(), **kwargs):
    targets = snapshot_types_module.SnapshotTargets()
    targets.replace(list(snapshot_settings))
    return types.SimpleNamespace(snapshot_targets=targets, **kwargs)


class _FakeEntry:
    data = {"snapshot_buttons_enabled": True}
    entry_id = "entry-1"
    unique_id = "device-1"

    def async_on_unload(self, _unsub) -> None:
        """Accept listener cleanup registration like Home Assistant entries do."""


def test_async_track_snapshot_target_entities_adds_new_targets_once() -> None:
    """Dynamic snapshot entity factories should run once per stable target."""
    added: list[str] = []
    listeners = []
    coordinator = _coordinator(
        snapshot_settings=[{"type": "shared", "id": "shared-1"}],
        async_add_listener=lambda listener: listeners.append(listener),
    )

    snapshot_entities_module.async_track_snapshot_target_entities(
        _FakeEntry(),
        coordinator,
        lambda entities: added.extend(entities),
        lambda target: (target["id"],),
    )

    assert added == ["shared-1"]
    assert len(listeners) == 1

    listeners[0]()
    assert added == ["shared-1"]

    coordinator.snapshot_targets.replace([
        *coordinator.snapshot_targets.settings, {"type": "mydrive", "id": "user-1"}
    ])
    listeners[0]()
    assert added == ["shared-1", "user-1"]


def test_snapshot_target_registry_is_local_and_uses_first_match() -> None:
    target = {"type": "shared", "id": "shared-1", "name": "First"}
    coordinator = _coordinator(snapshot_settings=[target, {**target, "name": "Second"}])
    other = _coordinator(snapshot_settings=[target])
    entity = snapshot_entities_module.UnifiUnasSnapshotTargetEntity(
        coordinator, _FakeEntry(), target, entity_key="enabled"
    )
    assert entity in coordinator.snapshot_targets.entities["shared_shared-1"]
    assert other.snapshot_targets.entities == {}
    assert entity._current_target() == target


def test_snapshot_target_entity_tracks_missing_target_lifecycle() -> None:
    """Missing snapshot targets should be counted and repaired without deletion."""
    repair_calls: list[dict] = []
    clear_calls: list[dict] = []
    original_repair = snapshot_entities_module.async_update_snapshot_target_missing_issue
    original_clear = snapshot_entities_module.async_clear_snapshot_target_missing_issue
    snapshot_entities_module.async_update_snapshot_target_missing_issue = (
        lambda *args, **kwargs: repair_calls.append(kwargs)
    )
    snapshot_entities_module.async_clear_snapshot_target_missing_issue = (
        lambda *args, **kwargs: clear_calls.append(kwargs)
    )
    target = {"type": "shared", "id": "shared-1", "name": "Shared"}
    coordinator = _coordinator(
        hass=object(),
        snapshot_settings=[target],
        async_add_listener=lambda listener: None,
    )

    try:
        entity = snapshot_entities_module.UnifiUnasSnapshotTargetEntity(
            coordinator,
            _FakeEntry(),
            target,
            entity_key="enabled",
            icon="mdi:camera-switch",
        )

        same_list = []
        coordinator.snapshot_settings_available = False
        for _ in range(3):
            snapshot_entities_module._update_snapshot_target_missing_state(coordinator, _FakeEntry())
        assert entity._snapshot_target_missing_count == 0
        assert repair_calls == []
        coordinator.snapshot_settings_available = True
        for expected_count in (1, 2, 3):
            coordinator.snapshot_targets.replace(same_list)
            snapshot_entities_module._update_snapshot_target_missing_state(
                coordinator,
                _FakeEntry(),
            )
            snapshot_entities_module._update_snapshot_target_missing_state(coordinator, _FakeEntry())
            assert len(repair_calls) == expected_count
            attrs = entity.extra_state_attributes
            assert attrs["snapshot_target_present"] is False
            assert attrs["snapshot_target_missing_count"] == expected_count
            assert repair_calls[-1]["missing_count"] == expected_count

        assert coordinator.snapshot_targets.missing == {
            "shared_shared-1": {
                "missing_count": 3,
                "target_name": "Shared",
                "target_type": "shared",
            }
        }

        coordinator.snapshot_targets.replace([target])
        snapshot_entities_module._update_snapshot_target_missing_state(
            coordinator,
            _FakeEntry(),
        )

        assert clear_calls[-1]["target_key"] == "shared_shared-1"
        assert entity.extra_state_attributes["snapshot_target_missing_count"] == 0
        assert coordinator.snapshot_targets.missing == {}
    finally:
        snapshot_entities_module.async_update_snapshot_target_missing_issue = (
            original_repair
        )
        snapshot_entities_module.async_clear_snapshot_target_missing_issue = (
            original_clear
        )


def test_snapshot_target_key_normalizes_type_aliases() -> None:
    """Entity keys should not drift when UniFi exposes equivalent target aliases."""
    assert (
        snapshot_types_module.snapshot_target_key(
            {"type": "personal", "id": "user-1"}
        )
        == "mydrive_user-1"
    )
    assert (
        snapshot_types_module.snapshot_target_key(
            {"type": "shared_drive", "id": "shared-1"}
        )
        == "shared_shared-1"
    )


def test_snapshot_target_name_prefers_alias_fields() -> None:
    """Fallback name resolution should prefer stable alias fields."""
    assert snapshot_types_module.snapshot_target_name(
        {"type": "shared", "id": "shared-1", "name": "Main", "display_name": "ignored"}
    ) == "Main"
    assert snapshot_types_module.snapshot_target_name(
        {"type": "shared", "id": "shared-1", "display_name": "Display"}
    ) == "Display"
    assert snapshot_types_module.snapshot_target_name(
        {"type": "mydrive", "id": "user-1", "shared_drive_name": "Drive"}
    ) == "Drive"
    assert snapshot_types_module.snapshot_target_name(
        {"type": "mydrive", "id": "user-1", "user_name": "Alice"}
    ) == "Alice"
    assert snapshot_types_module.snapshot_target_name(
        {"type": "shared", "id": "shared-1"}
    ) == "shared-1"


def test_snapshot_target_key_and_name_are_safe_on_invalid_input() -> None:
    """Non-mapping snapshot targets must not crash the normalizers."""
    assert snapshot_types_module.snapshot_target_type(None) == ""
    assert snapshot_types_module.snapshot_target_key(None) == ""
    assert snapshot_types_module.snapshot_target_name(None) == "Snapshot Target"


def test_snapshot_switch_setup_adds_only_enable_switch_per_target() -> None:
    """Snapshot switches should not create per-day registry entries."""
    target = {
        "type": "shared",
        "id": "shared-1",
        "name": "Shared",
        "enabled": True,
    }
    listeners = []
    coordinator = _coordinator(
        is_device_online=True,
        snapshot_settings=[target],
        async_add_listener=lambda listener: listeners.append(listener),
    )
    hass = types.SimpleNamespace(
        data={"unifi_unas": {_FakeEntry.entry_id: coordinator}},
    )
    entry = _FakeEntry()
    entry.runtime_data = coordinator
    added: list[object] = []

    asyncio.run(
        switch_module.async_setup_entry(
            hass,
            entry,
            lambda entities: added.extend(entities),
        )
    )

    assert [entity.__class__.__name__ for entity in added] == [
        "UnifiUnasSnapshotEnabledSwitch"
    ]
    assert added[0]._attr_unique_id == "device-1_snapshot_shared_shared_1_enabled"
    assert len(listeners) == 1


def test_async_track_snapshot_target_entities_with_missing_snapshot_settings() -> None:
    """Missing snapshot_settings should not break entity tracking."""
    added: list[str] = []
    listeners = []
    coordinator = _coordinator(
        async_add_listener=lambda listener: listeners.append(listener),
    )

    snapshot_entities_module.async_track_snapshot_target_entities(
        _FakeEntry(),
        coordinator,
        lambda entities: added.extend(entities),
        lambda target: (target["id"],),
    )

    assert added == []
    assert len(listeners) == 1

    listeners[0]()
    assert added == []


def test_async_track_snapshot_target_entities_skips_invalid_targets_for_filter() -> None:
    """Invalid snapshot targets should be skipped before applying filters."""
    added: list[str] = []
    listeners: list = []
    calls: list[dict[str, str]] = []

    coordinator = _coordinator(
        snapshot_settings=[
            None,
            123,
            "bad",
            ["not", "a", "mapping"],
            {"type": "shared", "id": "shared-1"},
        ],
        async_add_listener=lambda listener: listeners.append(listener),
    )

    def _factory(target: dict[str, str]) -> tuple[str]:
        calls.append(target)
        return (target["id"],)

    snapshot_entities_module.async_track_snapshot_target_entities(
        _FakeEntry(),
        coordinator,
        lambda entities: added.extend(entities),
        _factory,
        target_filter=lambda target: target.get("type") == "shared",
    )

    assert added == ["shared-1"]
    assert calls == [{"type": "shared", "id": "shared-1"}]

    listeners[0]()
    assert added == ["shared-1"]


def test_snapshot_create_button_filter_hides_foreign_personal_targets() -> None:
    """Foreign personal snapshot targets should not get create buttons."""
    assert snapshot_types_module.snapshot_create_button_supported(
        {"type": "shared", "id": "shared-1"}
    )
    assert snapshot_types_module.snapshot_create_button_supported(
        {"type": "shared_drive", "id": "shared-1"}
    )
    assert snapshot_types_module.snapshot_create_button_supported(
        {"type": "mydrive", "id": "current-user", "is_current_user": True}
    )
    assert not snapshot_types_module.snapshot_create_button_supported(
        {"type": "personal", "id": "backup-user", "is_current_user": False}
    )
    assert not snapshot_types_module.snapshot_create_button_supported(
        {"type": "mydrive", "id": "backup-user"}
    )
    assert snapshot_types_module.snapshot_create_button_supported(
        {"type": "mydrive", "id": "api-key-user", "is_current_user": False},
        preserve_inventory_unknown=True,
    )
    assert snapshot_types_module.snapshot_create_button_supported(
        {"type": "mydrive", "id": "api-key-user", "is_current_user": False},
        inventory_available=True,
    )
    assert not snapshot_types_module.snapshot_create_button_supported(
        {"type": "mydrive", "id": "backup-user", "is_current_user": False},
        inventory_error_reason="unsupported",
        preserve_inventory_unknown=True,
    )


def test_snapshot_create_button_filter_uses_inventory_context() -> None:
    """Inventory context should keep button decisions consistent across callers."""
    target = {"type": "mydrive", "id": "api-key-user", "is_current_user": False}

    assert snapshot_types_module.snapshot_create_button_supported_for_inventory(target)
    assert snapshot_types_module.snapshot_create_button_supported_for_inventory(
        target,
        snapshot_inventory={"mydrive_api-key-user": {"snapshot_count": 1}},
    )
    assert not snapshot_types_module.snapshot_create_button_supported_for_inventory(
        target,
        snapshot_inventory_errors={"mydrive_api-key-user": "permission"},
    )
    assert not snapshot_types_module.snapshot_create_button_supported_for_inventory(
        {"type": "mydrive"},
    )


def test_snapshot_entity_blocks_writes_while_offline() -> None:
    """Snapshot entities should reject writes while keeping metadata inspectable."""
    target = {
        "type": "shared",
        "id": "shared-1",
        "name": "Shared",
        "enabled": True,
    }
    coordinator = _coordinator(
        is_device_online=False,
        snapshot_settings=[target],
    )
    entity = snapshot_entities_module.UnifiUnasSnapshotTargetEntity(
        coordinator,
        _FakeEntry(),
        target,
        entity_key="enabled",
        icon="mdi:camera-switch",
    )

    assert entity.available is False
    assert entity.extra_state_attributes["snapshot_target_present"] is True

    try:
        entity._validated_target("change snapshot settings")
    except Exception as err:  # noqa: BLE001 - lightweight HA exception stub
        assert "offline" in str(err)
        assert err.translation_key == "device_offline"
    else:
        raise AssertionError("offline snapshot writes should fail")


def test_snapshot_entity_with_invalid_target_key_has_absent_state() -> None:
    """Entity created from malformed target keeps a safe unavailable state."""
    coordinator = _coordinator(
        is_device_online=True,
        snapshot_settings=[],
    )
    entity = snapshot_entities_module.UnifiUnasSnapshotTargetEntity(
        coordinator,
        _FakeEntry(),
        {},
        entity_key="enabled",
        icon="mdi:camera-switch",
    )

    assert entity.extra_state_attributes["snapshot_target_present"] is False
    assert entity._current_target() is None


def test_snapshot_entity_current_target_skips_invalid_snapshot_settings_entries() -> None:
    """Current-target lookup should ignore malformed entries and still find valid ones."""
    coordinator = _coordinator(
        is_device_online=True,
        snapshot_settings=[
            None,
            "bad",
            ["list", "entry"],
            {"type": "shared", "id": "shared-1", "enabled": False},
        ],
    )
    entity = snapshot_entities_module.UnifiUnasSnapshotTargetEntity(
        coordinator,
        _FakeEntry(),
        {"type": "shared", "id": "shared-1", "name": "Shared"},
        entity_key="enabled",
        icon="mdi:camera-switch",
    )

    assert entity._current_target() == {
        "type": "shared",
        "id": "shared-1",
        "enabled": False,
    }
    assert entity.extra_state_attributes["snapshot_target_present"] is True
