"""Unit tests for UniFi Drive service helpers."""

from __future__ import annotations

import asyncio
import types
from unittest.mock import Mock

import pytest


@pytest.fixture
def services_module():
    """Import after collection-time stubs have been removed."""
    from custom_components.unifi_unas import services

    return services


class _FakeSnapshotClient:
    def __init__(self, *, targets: list[dict] | None = None) -> None:
        self.targets = list(targets or [])
        self.snapshot_settings_read_supported = True
        self.read_count = 0
        self.created: list[tuple[dict, dict]] = []
        self.updated: list[tuple[dict, dict]] = []

    async def async_get_snapshot_settings(self) -> list[dict]:
        self.read_count += 1
        return list(self.targets)

    async def async_create_snapshot_target(
        self,
        target: dict,
        *,
        description: str = "",
        locked: bool = False,
    ) -> None:
        self.created.append(
            (target, {"description": description, "locked": locked})
        )

    async def async_update_snapshot_target_settings(
        self,
        target: dict,
        **kwargs,
    ) -> None:
        self.updated.append((target, kwargs))


class _FakeServiceClient(_FakeSnapshotClient):
    def __init__(self, *, targets: list[dict] | None = None) -> None:
        super().__init__(targets=targets)
        self.reboot_count = 0
        self.poweroff_count = 0
        self.fan_modes: list[str] = []
        self.fail_next: Exception | None = None
        self.snapshot_settings_read_supported = True

    async def _maybe_fail(self) -> None:
        if self.fail_next is not None:
            err = self.fail_next
            self.fail_next = None
            raise err

    async def async_reboot(self) -> None:
        await self._maybe_fail()
        self.reboot_count += 1

    async def async_poweroff(self) -> None:
        await self._maybe_fail()
        self.poweroff_count += 1

    async def async_set_fan_mode(self, mode: str) -> str:
        await self._maybe_fail()
        self.fan_modes.append(mode)
        return mode


def _coordinator(*, online, snapshot_settings=None, client=None):
    from custom_components.unifi_unas.coordinator import UnifiUnasCoordinator

    return Mock(
        spec=UnifiUnasCoordinator,
        data={},
        last_update_success=online,
        is_device_online=online,
        snapshot_settings=list(snapshot_settings or []),
        client=client or _FakeSnapshotClient(),
        config_entry=None,
        hass=None,
    )


def _call(hass, service, data):
    """Exercise the registered handler with HA's actual call and schema."""
    from custom_components.unifi_unas import services

    handlers = {}

    def register(domain, name, handler, schema):
        assert domain == services.DOMAIN
        handlers[name] = handler, schema

    hass.services = types.SimpleNamespace(has_service=lambda *_: False, async_register=register)
    services.async_register_services(hass)
    handler, schema = handlers[service]
    return handler(services.ServiceCall(hass, services.DOMAIN, service, schema(data)))


def _hass_for_loaded_entry(
    coordinator,
    *,
    entry_id: str = "entry-1",
):
    from custom_components.unifi_unas.const import DOMAIN

    entry = types.SimpleNamespace(
        domain=DOMAIN,
        entry_id=entry_id,
        runtime_data=coordinator,
    )
    return types.SimpleNamespace(
        data={DOMAIN: {entry_id: coordinator}},
        config_entries=types.SimpleNamespace(
            async_get_entry=lambda requested_id: (
                entry if requested_id == entry_id else None
            ),
            async_entries=lambda domain=None: [entry]
            if domain in (None, DOMAIN)
            else [],
        ),
    )


def test_service_offline_guard_blocks_write_actions(services_module) -> None:
    """Service helpers should reject offline write actions before calling clients."""
    coordinator = _coordinator(online=False)

    try:
        services_module._raise_if_device_offline(coordinator, "restart")
    except services_module.ServiceValidationError as err:
        assert "offline" in str(err)
        assert err.translation_domain == services_module.DOMAIN
        assert err.translation_key == "device_offline"
        assert err.translation_placeholders == {"action": "restart"}
    else:
        raise AssertionError("offline services should raise ServiceValidationError")


def test_service_validation_errors_are_translatable(services_module) -> None:
    """Service validation helpers should keep fallback text and translation keys."""
    try:
        services_module._snapshot_limit_service_value("not-a-number")
    except services_module.ServiceValidationError as err:
        assert "whole number" in str(err)
        assert err.translation_domain == services_module.DOMAIN
        assert err.translation_key == "snapshot_limit_whole_number"
    else:
        raise AssertionError("invalid limit should raise ServiceValidationError")


def test_service_schema_values_normalize_and_reject_invalid_inputs(services_module) -> None:
    """Service schemas should normalize valid values and raise safe schema errors."""
    assert services_module._snapshot_limit_service_value("3") == 3
    assert services_module._snapshot_schedule_service_option("daily") == "Daily"
    assert services_module._snapshot_schedule_time_service_value("12:15 am") == "00:15"
    assert services_module._snapshot_weekday_service_value("Friday") == "5"
    assert services_module._snapshot_weekday_service_value("6") == "6"
    assert services_module._snapshot_monthday_service_value("31") == "31"

    for validator, value, expected in (
        (services_module._snapshot_limit_schema_value, "3", 3),
        (services_module._snapshot_schedule_schema_value, "daily", "Daily"),
        (services_module._snapshot_schedule_time_schema_value, "12:15 am", "00:15"),
        (services_module._snapshot_weekday_schema_value, "Friday", "5"),
        (services_module._snapshot_monthday_schema_value, "31", "31"),
    ):
        assert validator(value) == expected
        with pytest.raises(services_module.vol.Invalid) as exc:
            validator(object())
        assert isinstance(exc.value.__cause__, services_module.ServiceValidationError)

    for value in (1.2, services_module.MAX_SNAPSHOT_LIMIT + 1):
        try:
            services_module._snapshot_limit_service_value(value)
        except services_module.ServiceValidationError:
            pass
        else:
            raise AssertionError("invalid snapshot limit should fail")

    for value in (1.5, 0, 32):
        try:
            services_module._snapshot_monthday_service_value(value)
        except services_module.ServiceValidationError:
            pass
        else:
            raise AssertionError("invalid month day should fail")


def test_service_client_action_does_not_run_while_offline(services_module) -> None:
    """Offline power services should not call into the client action."""
    called = False

    async def _action() -> None:
        nonlocal called
        called = True

    try:
        asyncio.run(
            services_module._async_call_client_action(
                _coordinator(online=False),
                action_name="restart",
                action=_action,
            )
        )
    except services_module.ServiceValidationError:
        pass
    else:
        raise AssertionError("offline client action should fail")

    assert called is False


def test_resolve_entry_and_coordinator_supports_entry_id_and_fallbacks(services_module) -> None:
    """Service targeting should resolve explicit and implicit loaded entries."""
    coordinator = _coordinator(online=True)
    hass = _hass_for_loaded_entry(coordinator)

    entry, resolved = services_module._resolve_entry_and_coordinator(hass, "entry-1")
    assert entry.entry_id == "entry-1"
    assert resolved is coordinator

    entry, resolved = services_module._resolve_entry_and_coordinator(hass, None)
    assert entry.entry_id == "entry-1"
    assert resolved is coordinator

    stale_hass = types.SimpleNamespace(
        data={services_module.DOMAIN: {"entry-1": coordinator}},
        config_entries=types.SimpleNamespace(
            async_get_entry=lambda entry_id: None,
            async_entries=lambda domain=None: [],
        ),
    )
    try:
        services_module._resolve_entry_and_coordinator(stale_hass, "missing")
    except services_module.ServiceValidationError as err:
        assert err.translation_key == "config_entry_not_found"
    else:
        raise AssertionError("missing entry should fail")


@pytest.mark.parametrize("target, reason", [(None, "no_loaded_entries"), ("entry-1", "config_entry_not_loaded")])
def test_service_ignores_stale_coordinator_after_unload(services_module, target, reason) -> None:
    """An old domain mirror must never make an unloaded entry actionable."""
    hass = _hass_for_loaded_entry(_coordinator(online=True))
    hass.config_entries.async_get_entry("entry-1").runtime_data = None
    with pytest.raises(services_module.ServiceValidationError) as err:
        services_module._resolve_entry_and_coordinator(hass, target)
    assert err.value.translation_key == reason


def test_resolve_entry_and_coordinator_rejects_ambiguous_loaded_entries(services_module) -> None:
    """Implicit targeting should require an entry ID when multiple entries are loaded."""
    coordinators = {
        "entry-1": _coordinator(online=True),
        "entry-2": _coordinator(online=True),
    }
    entries = [
        types.SimpleNamespace(
            domain=services_module.DOMAIN,
            entry_id=entry_id,
            runtime_data=coordinator,
        )
        for entry_id, coordinator in coordinators.items()
    ]
    hass = types.SimpleNamespace(
        data={services_module.DOMAIN: coordinators},
        config_entries=types.SimpleNamespace(
            async_get_entry=lambda entry_id: next(
                (entry for entry in entries if entry.entry_id == entry_id),
                None,
            ),
            async_entries=lambda domain=None: entries,
        ),
    )

    try:
        services_module._resolve_entry_and_coordinator(hass, None)
    except services_module.ServiceValidationError as err:
        assert err.translation_key == "multiple_loaded_entries"
    else:
        raise AssertionError("ambiguous loaded entries should fail")


def test_resolve_entry_and_coordinator_requires_loaded_entry(services_module) -> None:
    """Service targeting should reject entries that are known but not loaded."""
    entry = types.SimpleNamespace(domain=services_module.DOMAIN)
    hass = types.SimpleNamespace(
        data={services_module.DOMAIN: {}},
        config_entries=types.SimpleNamespace(
            async_get_entry=lambda entry_id: entry if entry_id == "entry-1" else None
        ),
    )

    try:
        services_module._resolve_entry_and_coordinator(hass, "entry-1")
    except services_module.ServiceValidationError as err:
        assert "not loaded" in str(err)
    else:
        raise AssertionError("unloaded entry should not resolve")


async def test_services_are_registered_once(services_module, hass, monkeypatch) -> None:
    """HA should see all services and no duplicate registration on reload."""
    register = Mock(wraps=hass.services.async_register)
    monkeypatch.setattr(type(hass.services), "async_register", register)
    services_module.async_register_services(hass)
    services_module.async_register_services(hass)
    assert register.call_count == 7
    for name in (
        "wake_on_lan", "reboot", "shutdown", "set_fan_mode", "create_snapshot",
        "set_snapshot_limit", "set_snapshot_schedule",
    ):
        assert hass.services.has_service(services_module.DOMAIN, name)


def test_power_and_fan_service_handlers_call_clients(services_module) -> None:
    """Registered power and fan handlers should resolve entries and call clients."""
    client = _FakeServiceClient()
    coordinator = _coordinator(online=True, client=client)
    hass = _hass_for_loaded_entry(coordinator)

    data = {services_module.ATTR_ENTRY_ID: "entry-1"}
    asyncio.run(_call(hass, services_module.SERVICE_REBOOT, data))
    assert (client.reboot_count, client.poweroff_count) == (1, 0)
    asyncio.run(_call(hass, services_module.SERVICE_SHUTDOWN, data))
    assert (client.reboot_count, client.poweroff_count) == (1, 1)
    coordinator.async_request_refresh.assert_not_awaited()

    data[services_module.ATTR_FAN_MODE] = "Cooling"
    asyncio.run(_call(hass, services_module.SERVICE_SET_FAN_MODE, data))
    assert client.fan_modes == ["Cooling"]
    coordinator.async_request_refresh.assert_awaited_once()


@pytest.mark.parametrize(("service", "error", "translation_key"), [
    ("reboot", "InvalidAuth", "system_action_permission"),
    ("shutdown", "UnexpectedResponse", "system_action_failed"),
    ("set_fan_mode", "UnsupportedFeature", "fan_mode_unsupported"),
    ("set_fan_mode", "CannotConnect", "fan_mode_failed"),
    ("set_fan_mode", "InvalidAuth", "fan_mode_permission"),
])
def test_power_and_fan_service_handlers_translate_api_errors(
    services_module, service, error, translation_key
) -> None:
    """Power and fan handlers must preserve API errors without refreshing."""
    client = _FakeServiceClient()
    coordinator = _coordinator(online=True, client=client)
    hass = _hass_for_loaded_entry(coordinator)
    cause = client.fail_next = getattr(services_module, error)("request failed")
    data = {services_module.ATTR_ENTRY_ID: "entry-1"}
    if service == services_module.SERVICE_SET_FAN_MODE:
        data[services_module.ATTR_FAN_MODE] = "Quiet"
    with pytest.raises(services_module.HomeAssistantError) as exc:
        asyncio.run(_call(hass, service, data))
    assert exc.value.translation_key == translation_key
    assert exc.value.__cause__ is cause
    coordinator.async_request_refresh.assert_not_awaited()


def test_wake_on_lan_service_sends_packet_and_reports_configuration_errors(
    services_module,
    monkeypatch,
) -> None:
    """WOL service should stay usable when the device is powered off."""
    coordinator = _coordinator(online=False)
    hass = _hass_for_loaded_entry(coordinator)
    entry = hass.config_entries.async_get_entry("entry-1")
    entry.data = {
        services_module.CONF_WOL_ENABLED: True,
        services_module.CONF_WOL_MAC_ADDRESS: "aa:bb:cc:dd:ee:ff",
        services_module.CONF_WOL_BROADCAST_ADDRESS: "192.0.2.255",
        services_module.CONF_WOL_PORT: 9,
    }
    sent: list[tuple[str, str, int]] = []

    async def _send_magic_packet(mac_address: str, *, broadcast_address: str, port: int):
        sent.append((mac_address, broadcast_address, port))

    monkeypatch.setattr(services_module, "async_send_magic_packet", _send_magic_packet)

    asyncio.run(
        _call(hass, services_module.SERVICE_WAKE_ON_LAN, {services_module.ATTR_ENTRY_ID: "entry-1"})
    )

    assert sent == [("aa:bb:cc:dd:ee:ff", "192.0.2.255", 9)]

    entry.data[services_module.CONF_WOL_ENABLED] = False
    try:
        asyncio.run(
            _call(hass, services_module.SERVICE_WAKE_ON_LAN, {services_module.ATTR_ENTRY_ID: "entry-1"})
        )
    except services_module.ServiceValidationError as err:
        assert err.translation_key == "wake_on_lan_disabled"
    else:
        raise AssertionError("disabled WOL should fail")

    entry.data[services_module.CONF_WOL_ENABLED] = True
    entry.data[services_module.CONF_WOL_MAC_ADDRESS] = ""
    try:
        asyncio.run(
            _call(hass, services_module.SERVICE_WAKE_ON_LAN, {services_module.ATTR_ENTRY_ID: "entry-1"})
        )
    except services_module.ServiceValidationError as err:
        assert err.translation_key == "wake_on_lan_mac_missing"
    else:
        raise AssertionError("missing WOL MAC should fail")


def test_wake_on_lan_service_reports_send_failures(services_module, monkeypatch) -> None:
    """WOL packet send failures should preserve a translatable HA error."""
    coordinator = _coordinator(online=False)
    hass = _hass_for_loaded_entry(coordinator)
    entry = hass.config_entries.async_get_entry("entry-1")
    entry.data = {
        services_module.CONF_WOL_ENABLED: True,
        services_module.CONF_WOL_MAC_ADDRESS: "bad-mac",
    }

    async def _send_magic_packet(*args, **kwargs):
        raise ValueError("invalid target")

    monkeypatch.setattr(services_module, "async_send_magic_packet", _send_magic_packet)

    try:
        asyncio.run(
            _call(hass, services_module.SERVICE_WAKE_ON_LAN, {services_module.ATTR_ENTRY_ID: "entry-1"})
        )
    except services_module.HomeAssistantError as err:
        assert err.translation_key == "wake_on_lan_send_failed"
        assert err.translation_placeholders == {"error": "invalid target"}
    else:
        raise AssertionError("WOL send failure should be translated")


def test_snapshot_target_from_call_data_resolves_stable_key(services_module) -> None:
    """Service target filters should resolve dynamic snapshot targets."""
    targets = [
        {"id": "shared-1", "type": "shared", "name": "Shared Drive"},
        {"id": "backup-user", "type": "mydrive", "name": "Backup User"},
    ]

    target = services_module._snapshot_target_from_call_data(
        targets,
        {services_module.ATTR_SNAPSHOT_TARGET_KEY: "mydrive_backup-user"},
    )

    assert target["name"] == "Backup User"


def test_snapshot_target_from_call_data_resolves_all_filter_types(services_module) -> None:
    """Snapshot target filters should match keys, IDs, names and canonical types."""
    targets = [
        {
            "id": "shared-1",
            "type": "shared",
            "name": "Shared Drive",
            "shared_drive_name": "Shared Drive",
        },
        {
            "id": "backup-user",
            "user_id": "user-1",
            "type": "mydrive",
            "name": "Backup User",
        },
    ]

    assert (
        services_module._snapshot_target_from_call_data(
            targets,
            {services_module.ATTR_SNAPSHOT_TARGET_ID: "user-1"},
        )["id"]
        == "backup-user"
    )
    assert (
        services_module._snapshot_target_from_call_data(
            targets,
            {services_module.ATTR_SNAPSHOT_TARGET_NAME: "shared drive"},
        )["id"]
        == "shared-1"
    )
    assert (
        services_module._snapshot_target_from_call_data(
            targets,
            {services_module.ATTR_SNAPSHOT_TARGET_TYPE: "personal"},
        )["id"]
        == "backup-user"
    )

    for data, translation_key in (
        ({}, "snapshot_targets_ambiguous"),
        ({services_module.ATTR_SNAPSHOT_TARGET_ID: "missing"}, "snapshot_target_no_match"),
        ({services_module.ATTR_SNAPSHOT_TARGET_TYPE: "invalid"}, "snapshot_target_type"),
    ):
        try:
            services_module._snapshot_target_from_call_data(targets, data)
        except services_module.ServiceValidationError as err:
            assert err.translation_key == translation_key
        else:
            raise AssertionError(f"{translation_key} should be raised")

    try:
        services_module._snapshot_target_from_call_data([], {})
    except services_module.ServiceValidationError as err:
        assert err.translation_key == "snapshot_targets_empty"
    else:
        raise AssertionError("empty target list should fail")


def test_snapshot_target_from_call_data_rejects_ambiguous_targets(services_module) -> None:
    """Ambiguous service calls should require a more specific target filter."""
    targets = [
        {"id": "shared-1", "type": "shared", "name": "Shared Drive"},
        {"id": "shared-2", "type": "shared", "name": "Archive"},
    ]

    try:
        services_module._snapshot_target_from_call_data(
            targets,
            {services_module.ATTR_SNAPSHOT_TARGET_TYPE: "shared"},
        )
    except services_module.ServiceValidationError as err:
        assert "Multiple" in str(err)
    else:
        raise AssertionError("ambiguous snapshot target should not resolve")


def test_snapshot_target_from_call_fetches_targets_when_not_cached(services_module) -> None:
    """Snapshot services should work even when snapshot entities are not cached."""
    target = {"id": "backup-user", "type": "mydrive", "name": "Backup User"}
    client = _FakeSnapshotClient(targets=[target])
    coordinator = _coordinator(online=True, client=client)

    resolved = asyncio.run(
        services_module._async_snapshot_target_from_call(
            coordinator,
            {services_module.ATTR_SNAPSHOT_TARGET_NAME: "Backup User"},
            action_name="create a snapshot",
        )
    )

    assert resolved == target
    assert client.read_count == 1
    assert coordinator.snapshot_settings == [target]


def test_snapshot_target_fetch_errors_are_translated_and_create_repairs(
    services_module,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On-demand snapshot target reads should translate endpoint failures."""
    created_read_issues: list[str] = []
    updated_read_issues: list[bool | None] = []

    monkeypatch.setattr(
        services_module,
        "async_create_snapshot_read_issue",
        lambda hass, entry, err: created_read_issues.append(type(err).__name__),
    )
    monkeypatch.setattr(
        services_module,
        "async_update_snapshot_read_issue",
        lambda hass, entry, supported: updated_read_issues.append(supported),
    )

    for api_error, translation_key in (
        (services_module.InvalidAuth("forbidden"), "snapshot_targets_permission"),
        (services_module.UnsupportedFeature("missing"), "snapshot_targets_read_failed"),
        (services_module.CannotConnect("offline"), "snapshot_targets_read_failed"),
    ):
        client = _FakeServiceClient()
        client.async_get_snapshot_settings = _raise_async(api_error)
        coordinator = _coordinator(online=True, client=client)
        coordinator.config_entry = types.SimpleNamespace(entry_id="entry-1")
        coordinator.hass = object()

        try:
            asyncio.run(services_module._async_snapshot_targets_for_service(coordinator))
        except services_module.HomeAssistantError as err:
            assert err.translation_key == translation_key
        else:
            raise AssertionError(f"{translation_key} should be raised")

    client = _FakeServiceClient(targets=[{"id": "shared-1", "type": "shared"}])
    coordinator = _coordinator(online=True, client=client)
    coordinator.config_entry = types.SimpleNamespace(entry_id="entry-1")
    coordinator.hass = object()

    assert asyncio.run(services_module._async_snapshot_targets_for_service(coordinator)) == [
        {"id": "shared-1", "type": "shared"}
    ]
    assert updated_read_issues == [True]
    assert "InvalidAuth" in created_read_issues
    assert "UnsupportedFeature" in created_read_issues


def _raise_async(err: Exception):
    async def _raiser(*args, **kwargs):
        raise err

    return _raiser


def test_snapshot_schedule_update_from_call_data_normalizes_payload(services_module) -> None:
    """Schedule service data should map to the same API update fields as entities."""
    update = services_module._snapshot_schedule_update_from_call_data(
        {
            services_module.ATTR_SNAPSHOT_SCHEDULE: "weekly",
            services_module.ATTR_SNAPSHOT_SCHEDULE_TIME: "12:00 am",
            services_module.ATTR_SNAPSHOT_WEEKDAY: "Wednesday",
        }
    )

    assert update == {
        "schedule_frequency": "Weekly",
        "schedule_time": "00:00",
        "schedule_weekdays": "3",
    }


def test_snapshot_monthly_schedule_update_from_call_data(services_module) -> None:
    """Monthly schedule service data should normalize month-day selectors."""
    update = services_module._snapshot_schedule_update_from_call_data(
        {
            services_module.ATTR_SNAPSHOT_SCHEDULE: "Monthly",
            services_module.ATTR_SNAPSHOT_MONTHDAY: 15,
        }
    )

    assert update == {
        "schedule_frequency": "Monthly",
        "schedule_monthdays": "15",
    }


def test_snapshot_action_refreshes_after_success(services_module) -> None:
    """Snapshot services should refresh coordinator data after successful writes."""
    target = {"id": "shared-1", "type": "shared", "name": "Shared Drive"}
    client = _FakeSnapshotClient()
    coordinator = _coordinator(
        online=True,
        snapshot_settings=[target],
        client=client,
    )

    async def _action() -> None:
        await client.async_create_snapshot_target(
            target,
            description="Before maintenance",
            locked=True,
        )

    asyncio.run(
        services_module._async_call_snapshot_action(
            coordinator,
            target,
            repair_action="create",
            action_name="create snapshot",
            action=_action,
        )
    )

    assert client.created == [
        (target, {"description": "Before maintenance", "locked": True})
    ]
    coordinator.request_snapshot_inventory_refresh.assert_called_once()
    coordinator.async_request_refresh.assert_awaited_once()


def test_snapshot_service_handlers_update_targets(services_module) -> None:
    """Snapshot service handlers should normalize service data and call the client."""
    target = {"id": "shared-1", "type": "shared", "name": "Shared Drive"}
    client = _FakeServiceClient()
    coordinator = _coordinator(
        online=True,
        snapshot_settings=[target],
        client=client,
    )
    hass = _hass_for_loaded_entry(coordinator)

    entry = {services_module.ATTR_ENTRY_ID: "entry-1"}
    asyncio.run(_call(hass, services_module.SERVICE_CREATE_SNAPSHOT, {
        **entry,
        services_module.ATTR_DESCRIPTION: "Before update",
        services_module.ATTR_LOCKED: True,
    }))
    asyncio.run(_call(hass, services_module.SERVICE_SET_SNAPSHOT_LIMIT, {
        **entry,
        services_module.ATTR_SNAPSHOT_LIMIT: "9",
    }))
    asyncio.run(_call(hass, services_module.SERVICE_SET_SNAPSHOT_SCHEDULE, {
        **entry,
        services_module.ATTR_SNAPSHOT_SCHEDULE: "weekly",
        services_module.ATTR_SNAPSHOT_WEEKDAY: "Monday",
        services_module.ATTR_SNAPSHOT_SCHEDULE_TIME: "01:30",
    }))

    assert client.created == [
        (target, {"description": "Before update", "locked": True})
    ]
    assert client.updated == [
        (target, {"max_count": 9}),
        (
            target,
            {
                "schedule_frequency": "Weekly",
                "schedule_weekdays": "1",
                "schedule_time": "01:30",
            },
        ),
    ]


def test_snapshot_action_errors_are_translated_and_repaired(
    services_module,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Snapshot write helpers should translate API errors and update repairs."""
    from custom_components.unifi_unas import snapshot_entities as snapshot_entities_module
    target = {"id": "shared-1", "type": "shared", "name": "Shared Drive"}
    created_action_issues: list[tuple[str, str]] = []
    cleared_action_issues: list[tuple[str, str]] = []
    monkeypatch.setattr(
        snapshot_entities_module,
        "async_create_snapshot_action_issue",
        lambda hass, entry, *, action, target, err: created_action_issues.append(
            (action, type(err).__name__)
        ),
    )
    monkeypatch.setattr(
        snapshot_entities_module,
        "async_clear_snapshot_action_issues",
        lambda hass, entry, *, action, target: cleared_action_issues.append(
            (action, str(target.get("id")))
        ),
    )

    for api_error, translation_key in (
        (services_module.InvalidAuth("forbidden"), "snapshot_action_permission"),
        (services_module.UnsupportedFeature("missing"), "snapshot_action_unsupported"),
        (services_module.CannotConnect("offline"), "snapshot_action_failed"),
    ):
        coordinator = _coordinator(online=True)
        coordinator.config_entry = types.SimpleNamespace(entry_id="entry-1")
        coordinator.hass = object()
        try:
            asyncio.run(
                services_module._async_call_snapshot_action(
                    coordinator,
                    target,
                    repair_action="create",
                    action_name="create snapshot",
                    action=_raise_async(api_error),
                )
            )
        except services_module.HomeAssistantError as err:
            assert err.translation_key == translation_key
        else:
            raise AssertionError(f"{translation_key} should be raised")
        coordinator.request_snapshot_inventory_refresh.assert_not_called()
        coordinator.async_request_refresh.assert_not_awaited()

    coordinator = _coordinator(online=True)
    coordinator.config_entry = types.SimpleNamespace(entry_id="entry-1")
    coordinator.hass = object()

    async def _success() -> None:
        return None

    asyncio.run(
        services_module._async_call_snapshot_action(
            coordinator,
            target,
            repair_action="settings",
            action_name="change snapshot schedule",
            action=_success,
        )
    )

    assert created_action_issues == [("create", "InvalidAuth"), ("create", "UnsupportedFeature")]
    assert cleared_action_issues == [("settings", "shared-1")]
