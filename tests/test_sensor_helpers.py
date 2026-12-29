"""Unit tests for sensor helper mapping logic."""

import asyncio
import types

import pytest

from tests.ha_test_helpers import ensure_repo_custom_components_path, ha_test_plugin_available


@pytest.fixture(scope="module", autouse=True)
def _load_modules():
    """Import real entities after conftest has removed collection-time stubs."""
    global binary_sensor_module, sensor_module, update_module, snapshot_types
    global storage_capacity, storage_drives, storage_pools, storage_system
    global storage_throughput, system_metadata

    if not ha_test_plugin_available():
        pytest.skip("Entity tests require Home Assistant")
    ensure_repo_custom_components_path()
    from custom_components.unifi_unas import (
        binary_sensor as binary_sensor_module,
        sensor as sensor_module,
        snapshot_types,
        storage_capacity,
        storage_drives,
        storage_pools,
        storage_system,
        storage_throughput,
        system_metadata,
        update as update_module,
    )


class _FakeEntry:
    entry_id = "entry-1"
    unique_id = "device-1"
    title = "UNAS"
    data = {"snapshot_buttons_enabled": True}


class _FakeUpdateClient:
    def __init__(self) -> None:
        self.unifi_installs = 0
        self.drive_installs = 0
        self.fail_next: Exception | None = None

    async def _maybe_fail(self) -> None:
        if self.fail_next is not None:
            err = self.fail_next
            self.fail_next = None
            raise err

    async def async_install_unifi_os_update(self) -> None:
        await self._maybe_fail()
        self.unifi_installs += 1

    async def async_install_drive_update(self) -> None:
        await self._maybe_fail()
        self.drive_installs += 1


class _FakeUpdateCoordinator:
    def __init__(self, data: dict | None, *, online: bool = True) -> None:
        self.data = data
        self.is_device_online = online
        self.last_update_success = online
        self.client = _FakeUpdateClient()
        self.refresh_count = 0

    async def async_request_refresh(self) -> None:
        self.refresh_count += 1


def test_throughput_aggregates_global_disk_kbps_values() -> None:
    """Per-disk KBPS values should be summed, not taken from the first disk."""
    payload = {
        "pools": [],
        "disks": [
            {"readKBPS": 1200, "writeKBPS": "1500"},
            {"readKBPS": 800, "writeKBPS": "2500"},
        ],
    }

    assert storage_throughput._read_throughput_mb_s(payload) == 2.0
    assert storage_throughput._write_throughput_mb_s(payload) == 4.0


def test_throughput_aggregates_nested_global_disk_kbps_values() -> None:
    """Per-disk KBPS fallback should use nested storage disk lists too."""
    payload = {
        "storage": {
            "disks": [
                {"readKBPS": 1500, "writeKBPS": 3000},
                {"readKBPS": "2500", "writeKBPS": "1000"},
            ],
        },
    }

    assert storage_throughput._read_throughput_mb_s(payload) == 4.0
    assert storage_throughput._write_throughput_mb_s(payload) == 4.0


def test_throughput_prefers_top_level_disk_kbps_over_nested_duplicates() -> None:
    """Duplicate nested disk lists should not double-count disk throughput."""
    payload = {
        "disks": [
            {"poolId": "pool-a", "slotId": "1", "readKBPS": 1200, "writeKBPS": 1500},
            {"poolId": "pool-a", "slotId": "2", "readKBPS": 800, "writeKBPS": 2500},
        ],
        "storage": {
            "disks": [
                {"poolId": "pool-a", "slotId": "1", "readKBPS": 1200, "writeKBPS": 1500},
                {"poolId": "pool-a", "slotId": "2", "readKBPS": 800, "writeKBPS": 2500},
            ],
        },
    }

    assert storage_throughput._read_throughput_mb_s(payload) == 2.0
    assert storage_throughput._write_throughput_mb_s(payload) == 4.0


def test_throughput_uses_network_io_when_storage_reports_zero() -> None:
    """Network I/O should recover live throughput when storage fields stay zero."""
    payload = {
        "readThroughput": 0,
        "writeThroughput": 0,
        "_network_io": {
            "receiveKBPS": 2500,
            "transmitKBPS": 1500,
            "timestamp": "2026-06-20T17:57:44Z",
        },
    }

    assert storage_throughput._read_throughput_mb_s(payload) == 1.5
    assert storage_throughput._write_throughput_mb_s(payload) == 2.5


def test_throughput_keeps_zero_when_no_non_zero_fallback_exists() -> None:
    """Idle zero remains a valid measurement when no fallback has traffic."""
    payload = {
        "readThroughput": 0,
        "writeThroughput": 0,
        "_network_io": {
            "receiveKBPS": 0,
            "transmitKBPS": 0,
        },
    }

    assert storage_throughput._read_throughput_mb_s(payload) == 0
    assert storage_throughput._write_throughput_mb_s(payload) == 0


def test_aggregate_sensor_properties_cover_offline_and_attributes() -> None:
    """Aggregate sensor properties should stay cheap and offline-aware."""
    payload = {
        "pools": [
            {"name": "Primary", "status": "healthy"},
            {"name": "Backup", "status": "degraded"},
        ],
        "_system": {"status": "online"},
    }
    coordinator = _FakeUpdateCoordinator(payload)

    overall = sensor_module.UnifiUnasAggregateSensor(
        coordinator,
        _FakeEntry(),
        next(
            description
            for description in sensor_module.AGGREGATE_SENSOR_TYPES
            if description.key == "overall_status"
        ),
    )
    assert overall.native_value == "degraded"
    assert overall.extra_state_attributes == {
        "pool_count": 2,
        "pool_names": ["Primary", "Backup"],
        "raw_statuses": ["healthy", "degraded"],
    }

    missing_data = sensor_module.UnifiUnasAggregateSensor(
        _FakeUpdateCoordinator(None),
        _FakeEntry(),
        next(
            description
            for description in sensor_module.AGGREGATE_SENSOR_TYPES
            if description.key == "total_storage"
        ),
    )
    assert missing_data.native_value is None
    assert missing_data.extra_state_attributes is None

    offline = sensor_module.UnifiUnasAggregateSensor(
        _FakeUpdateCoordinator({"_system": {"status": "online"}}, online=False),
        _FakeEntry(),
        next(
            description
            for description in sensor_module.AGGREGATE_SENSOR_TYPES
            if description.key == "system_status"
        ),
    )
    assert offline.available is True
    assert offline.native_value == "offline"


def test_pool_and_drive_sensor_properties_follow_current_payload() -> None:
    """Pool and drive entities should survive disappearing dynamic data."""
    pool = {
        "id": "pool-a",
        "name": "Primary",
        "status": "healthy",
        "drives": [
            {"serial": "disk-a", "status": "healthy", "temperature": 31},
            {"serial": "disk-b", "status": "failed", "temperature": 42},
        ],
    }
    coordinator = _FakeUpdateCoordinator({"pools": [pool]})
    pool_key = storage_pools._pool_key(pool, 0)
    drive_key = f"{pool_key}_{storage_drives._drive_key(pool['drives'][0], 0)}"

    pool_sensor = sensor_module.UnifiUnasPoolSensor(
        coordinator,
        _FakeEntry(),
        next(
            description
            for description in sensor_module.POOL_SENSOR_TYPES
            if description.key == "pool_status"
        ),
        pool_key,
        "Primary",
    )
    drive_sensor = sensor_module.UnifiUnasDriveSensor(
        coordinator,
        _FakeEntry(),
        next(
            description
            for description in sensor_module.DRIVE_SENSOR_TYPES
            if description.key == "drive_status"
        ),
        pool_key,
        drive_key,
        "Primary",
        "Disk A",
    )
    legacy_drive_sensor = sensor_module.UnifiUnasDriveSensor(
        coordinator,
        _FakeEntry(),
        next(
            description
            for description in sensor_module.DRIVE_SENSOR_TYPES
            if description.key == "drive_temperature"
        ),
        pool_key,
        "pool_drive_2",
        "Primary",
        "Legacy Disk",
    )

    assert pool_sensor.available is True
    assert pool_sensor.native_value == "healthy"
    assert pool_sensor.extra_state_attributes == {
        "pool_key": "pool_a",
        "pool_name": "Primary",
        "raw_status": "healthy",
    }
    assert drive_sensor.available is True
    assert drive_sensor.native_value == "optimal"
    assert drive_sensor.extra_state_attributes == {
        "pool_key": "pool_a",
        "pool_name": "Primary",
        "drive_key": "pool_a_disk_a",
        "drive_name": "Disk A",
        "raw_health": "healthy",
    }
    assert legacy_drive_sensor.native_value == 42

    coordinator.data = {"pools": []}
    assert pool_sensor.available is False
    assert pool_sensor.native_value is None
    assert pool_sensor.extra_state_attributes is None
    assert drive_sensor.available is False
    assert drive_sensor.native_value is None
    assert drive_sensor.extra_state_attributes is None


def _global_drive_payload(count):
    return {
        "pools": [{"id": "pool-a", "name": "Primary", "driveCount": count}],
        "disks": [
            {"serial": f"disk-{index}", "status": "healthy", "temperature": 30 + index}
            for index in range(1, count + 1)
        ],
    }


def _local_drive_payload(count):
    drives = [
        {"serial": "disk-a", "status": "healthy", "temperature": 31},
        {"serial": "disk-b", "status": "healthy", "temperature": 34},
    ]
    return {"pools": [{"id": "pool-a", "name": "Primary", "drives": drives[:count]}]}


@pytest.mark.parametrize(
    "payload,count,existing,added",
    [
        pytest.param(_local_drive_payload, 1, "a", "b", id="pool-drives"),
        pytest.param(_global_drive_payload, 5, "5", "6", id="global-disks"),
    ],
)
def test_sensor_setup_adds_new_drive_entities(payload, count, existing, added) -> None:
    """Refresh adds the new drive's sensors without duplicating pool entities."""
    listeners = []
    unload_callbacks = []
    coordinator = _FakeUpdateCoordinator(payload(count))
    coordinator.snapshot_targets = snapshot_types.SnapshotTargets()

    def _add_listener(listener):
        listeners.append(listener)
        return lambda: None

    coordinator.async_add_listener = _add_listener
    entry = types.SimpleNamespace(
        entry_id="entry-1",
        unique_id="device-1",
        title="UNAS",
        data={"snapshot_buttons_enabled": False},
        runtime_data=coordinator,
        async_on_unload=unload_callbacks.append,
    )
    batches = []

    def _add_entities(entities):
        batches.append(list(entities))

    asyncio.run(sensor_module.async_setup_entry(None, entry, _add_entities))

    initial = {entity.unique_id for batch in batches for entity in batch}
    assert any(f"_pool_a_disk_{existing}_drive_status" in uid for uid in initial)
    assert not any(f"_pool_a_disk_{added}_drive_status" in uid for uid in initial)

    coordinator.data = payload(count + 1)
    listeners[0]()

    added_unique_ids = {entity.unique_id for entity in batches[-1]}
    assert {
        f"device-1_pool_a_disk_{added}_{description.key}"
        for description in sensor_module.DRIVE_SENSOR_TYPES
        if not description.requires_value
    } <= added_unique_ids
    assert not any("_pool_a_pool_status" in uid for uid in added_unique_ids)


def test_binary_sensor_properties_cover_aggregate_and_dynamic_pools() -> None:
    """Binary sensors should expose problem metadata and clear stale pools."""
    pool = {
        "id": "pool-a",
        "name": "Primary",
        "status": "degraded",
        "progress": {"rebuildProgress": 42},
        "drives": [{"status": "failed"}],
    }
    coordinator = _FakeUpdateCoordinator({"pools": [pool]})

    aggregate_problem = binary_sensor_module.UnifiUnasAggregateBinarySensor(
        coordinator,
        _FakeEntry(),
        next(
            description
            for description in binary_sensor_module.AGGREGATE_BINARY_SENSOR_TYPES
            if description.key == "storage_problem"
        ),
    )
    aggregate_maintenance = binary_sensor_module.UnifiUnasAggregateBinarySensor(
        coordinator,
        _FakeEntry(),
        next(
            description
            for description in binary_sensor_module.AGGREGATE_BINARY_SENSOR_TYPES
            if description.key == "maintenance_active"
        ),
    )
    pool_key = binary_sensor_module._pool_key(pool, 0)
    pool_problem = binary_sensor_module.UnifiUnasPoolBinarySensor(
        coordinator,
        _FakeEntry(),
        next(
            description
            for description in binary_sensor_module.POOL_BINARY_SENSOR_TYPES
            if description.key == "pool_problem"
        ),
        pool_key,
        "Primary",
    )

    assert aggregate_problem.is_on is True
    assert aggregate_problem.extra_state_attributes == {
        "overall_status": "degraded",
        "at_risk_disk_count": 1,
    }
    assert aggregate_maintenance.is_on is True
    assert aggregate_maintenance.extra_state_attributes == {
        "pool_count": 1,
        "maintenance_pool_count": 1,
    }
    assert pool_problem.available is True
    assert pool_problem.is_on is True
    assert pool_problem.extra_state_attributes == {
        "pool_key": "pool_a",
        "pool_name": "Primary",
        "raw_status": "degraded",
        "rebuild_progress": 42.0,
        "sync_progress": None,
    }

    coordinator.data = None
    assert aggregate_problem.is_on is None
    assert aggregate_problem.extra_state_attributes is None

    coordinator.data = {"pools": []}
    assert pool_problem.available is False
    assert pool_problem.is_on is None
    assert pool_problem.extra_state_attributes is None


def test_update_entity_properties_and_install_paths() -> None:
    """Update entities should expose metadata and translate install failures."""
    payload = {
        "_system": {
            "hardware": {"firmwareVersion": "v4.1.9+build", "model": "UNAS"},
            "firmware": {"update": {"state": "running", "progress": 42}},
            "apps": {
                "apps": [
                    {
                        "name": "drive",
                        "display_name": "unifi drive",
                        "version": "1.2.3",
                        "latestUpdate": {"latestVersion": "1.4.0"},
                    }
                ]
            },
        }
    }
    coordinator = _FakeUpdateCoordinator(payload)
    unifi_entity = update_module.UnifiDriveUpdateEntity(
        coordinator,
        _FakeEntry(),
        update_module.UPDATE_TYPES[0],
    )
    drive_entity = update_module.UnifiDriveUpdateEntity(
        coordinator,
        _FakeEntry(),
        update_module.UPDATE_TYPES[1],
    )

    assert unifi_entity.available is True
    assert unifi_entity.installed_version == "4.1.9"
    assert unifi_entity.latest_version == "4.1.9"
    assert unifi_entity.title == "UniFi OS / UNAS"
    assert unifi_entity.in_progress is True
    assert unifi_entity.update_percentage == 42
    assert "Experimental" in unifi_entity.release_summary
    assert unifi_entity.extra_state_attributes["firmware_dependent"] is True

    assert drive_entity.latest_version == "1.4.0"
    assert drive_entity.title == "Application / Unifi Drive"

    try:
        asyncio.run(unifi_entity.async_install("9.9.9", False))
    except Exception as err:
        assert getattr(err, "translation_key", None) == "update_version_not_supported"
    else:
        raise AssertionError("version-specific install should fail")

    offline_entity = update_module.UnifiDriveUpdateEntity(
        _FakeUpdateCoordinator(payload, online=False),
        _FakeEntry(),
        update_module.UPDATE_TYPES[0],
    )
    try:
        asyncio.run(offline_entity.async_install(None, False))
    except Exception as err:
        assert getattr(err, "translation_key", None) == "device_offline"
    else:
        raise AssertionError("offline install should fail")

    coordinator.client.fail_next = update_module.CannotConnect("offline")
    try:
        asyncio.run(unifi_entity.async_install(None, False))
    except Exception as err:
        assert getattr(err, "translation_key", None) == "update_install_failed"
    else:
        raise AssertionError("failed install should translate API error")

    asyncio.run(unifi_entity.async_install(None, False))
    asyncio.run(drive_entity.async_install(None, False))
    assert coordinator.client.unifi_installs == 1
    assert coordinator.client.drive_installs == 1
    assert coordinator.refresh_count == 2


def test_update_helpers_cover_metadata_fallbacks() -> None:
    """Update helper functions should handle optional UniFi metadata shapes."""
    assert update_module._clean_version(True) is None
    assert update_module._clean_version("v1.2.3+meta") == "1.2.3"
    assert update_module._clean_text(False) is None
    assert update_module._clean_text("  Drive  ") == "Drive"

    system_device_payload = {
        "_system": {
            "latestUpdate": {"platform": "Fallback Model"},
            "devices": {"unifiOS": [{"updateAvailable": "v5.0.0"}]},
            "apps": {"controllers": [{"name": "drive", "update": {"versionRaw": "2.0.0"}}]},
        }
    }
    assert update_module._unifi_os_latest_version(system_device_payload) == "5.0.0"
    assert update_module._system_model_name(system_device_payload) == "Fallback Model"
    assert update_module._drive_latest_version(system_device_payload) == "2.0.0"
    assert update_module._drive_application_name({"_system": {"apps": {}}}) == "Drive"
    assert update_module._drive_controller({"_system": {"apps": []}}) is None
    assert update_module._nested_version({"availableVersion": "3.0.0"}) == "3.0.0"
    assert update_module._nested_version({}) is None
    assert update_module._unifi_os_update_in_progress({"_system": {}}) is None
    assert (
        update_module._unifi_os_update_in_progress(
            {"_system": {"firmware": {"update": {"state": "done"}}}}
        )
        is False
    )
    assert update_module._unifi_os_update_percentage({"_system": {}}) is None
    assert (
        update_module._unifi_os_update_percentage(
            {"_system": {"firmware": {"update": {"progress": 101}}}}
        )
        is None
    )


def test_update_entity_handles_missing_data_as_unavailable() -> None:
    """Update properties should be cheap and safe while data is missing."""
    entity = update_module.UnifiDriveUpdateEntity(
        _FakeUpdateCoordinator(None),
        _FakeEntry(),
        update_module.UPDATE_TYPES[0],
    )

    assert entity.available is False
    assert entity.installed_version is None
    assert entity.latest_version is None
    assert entity.title == "UniFi OS / UNAS"
    assert entity.in_progress is False
    assert entity.update_percentage is None


def test_storage_drive_helpers_cover_nested_and_fallback_payloads() -> None:
    """Drive helper fallbacks should normalize varied UniFi storage shapes."""
    drive = {
        "details": {
            "temperatureC": "38.4",
            "powerOnHours": "1234.6",
            "health": {"status": "FAILED"},
        }
    }

    assert storage_drives._drive_key({}, 2) == "drive_3"
    assert storage_drives._legacy_drive_index("pool_drive_2") == 1
    assert storage_drives._legacy_drive_index("drive_0") is None
    assert storage_drives._drive_name({"slotId": "4"}, 0) == "Drive 4"
    assert storage_drives._drive_temperature(drive) == 38.4
    assert storage_drives._drive_power_on_hours(drive) == 1235
    assert storage_drives._raw_drive_health(drive) == "FAILED"
    assert storage_drives._drive_health(drive) == "at_risk"
    assert storage_drives._drive_health({"healthScore": 5}) == "optimal"
    assert storage_drives._drive_health({"healthScore": 2}) == "at_risk"
    assert storage_drives._drive_health({"smart": ["not", "scalar"]}) is None
    assert storage_drives._drive_is_at_risk({"status": "SMART failure"}) is True
    assert storage_drives._drive_is_at_risk({"status": "good"}) is False


def test_storage_pool_drive_collection_paths() -> None:
    """Pool drive extraction should cover direct, nested and referenced disks."""
    direct_pool = {"drives": [{"serial": "a"}, "bad"]}
    nested_pool = {"raid": {"disks": [{"serial": "b"}]}}
    raid_tree_pool = {
        "raidGroups": {
            "group": {
                "members": [
                    {
                        "serial": "c",
                        "slotId": "1",
                        "poolId": "pool-c",
                        "healthScore": 5,
                    }
                ]
            }
        }
    }
    global_pool = {
        "id": "pool-d",
        "__global_disks": [
            {"serial": "d", "pool": {"id": "pool-d"}},
            {"serial": "ignored", "poolId": "other"},
        ],
    }
    raid_ref_pool = {
        "activeRaidGroupId": "rg-1",
        "__global_disks": [
            {"serial": "e", "raidGroupId": "rg-1"},
            {"serial": "ignored", "raidGroupId": "rg-2"},
        ],
    }

    assert storage_drives._pool_drives(direct_pool) == [{"serial": "a"}]
    assert storage_drives._pool_drives(nested_pool) == [{"serial": "b"}]
    assert storage_drives._pool_drives(raid_tree_pool)[0]["serial"] == "c"
    assert storage_drives._pool_drives(global_pool)[0]["serial"] == "d"
    assert storage_drives._pool_drives(raid_ref_pool)[0]["serial"] == "e"
    assert storage_drives._pool_drive_count({"diskCount": "4"}) == 4
    assert storage_drives._pool_at_risk_drive_count({}) == 0
    assert storage_drives._pool_average_drive_temperature({}) is None
    assert storage_drives._pool_average_drive_temperature(
        {"disks": [{"temperature": 30}, {"temperature": 32}]}
    ) == 31.0


def test_storage_drive_extraction_uses_single_pool_global_disk_count() -> None:
    """Global disks should backfill single-pool payloads without per-disk refs."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 6,
            }
        ],
        "disks": [
            {
                "serial": f"disk-{index}",
                "temperature": 30 + index,
                "powerOnHours": 1000 + index,
                "healthScore": 5,
            }
            for index in range(1, 7)
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 6
    assert storage_drives._pool_drive_count(pools[0]) == 6
    assert storage_drives._drive_key(drives[5], 5) == "disk_6"
    assert storage_drives._drive_temperature(drives[5]) == 36.0
    assert storage_drives._drive_power_on_hours(drives[5]) == 1006


def test_storage_drive_extraction_filters_single_pool_global_spares() -> None:
    """Single-pool global fallback should ignore spare or unassigned disks."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 6,
                "drives": [
                    {
                        "serial": f"disk-{index}",
                        "temperature": 30 + index,
                    }
                    for index in range(1, 6)
                ],
            }
        ],
        "disks": [
            {
                "serial": f"disk-{index}",
                "temperature": 30 + index,
                "powerOnHours": 1000 + index,
                "healthScore": 5,
            }
            for index in range(1, 7)
        ]
        + [
            {
                "serial": "spare-1",
                "poolId": "pool-a",
                "role": "hot_spare",
                "temperature": 28,
                "healthScore": 5,
            }
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 6
    assert storage_drives._drive_key(drives[5], 5) == "disk_6"
    assert {storage_drives._drive_key(drive, index) for index, drive in enumerate(drives)} == {
        "disk_1",
        "disk_2",
        "disk_3",
        "disk_4",
        "disk_5",
        "disk_6",
    }


def test_storage_drive_extraction_preserves_local_metrics_when_completing_global() -> None:
    """Global completion should keep richer local metrics for known drives."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 6,
                "drives": [
                    {
                        "serial": f"disk-{index}",
                        "temperature": 30 + index,
                        "powerOnHours": 1000 + index,
                        "status": "healthy",
                    }
                    for index in range(1, 6)
                ],
            }
        ],
        "disks": [
            {
                "serial": f"disk-{index}",
                "poolId": "pool-a",
            }
            for index in range(1, 7)
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 6
    assert storage_drives._drive_key(drives[5], 5) == "disk_6"
    assert storage_drives._drive_temperature(drives[0]) == 31.0
    assert storage_drives._drive_power_on_hours(drives[0]) == 1001
    assert storage_drives._drive_health(drives[0]) == "optimal"


def test_storage_drive_extraction_preserves_current_global_metrics() -> None:
    """Global completion should not overwrite current global metrics with stale local data."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 2,
                "drives": [
                    {
                        "serial": "disk-1",
                        "temperature": 31,
                        "status": "healthy",
                    }
                ],
            }
        ],
        "disks": [
            {
                "serial": "disk-1",
                "poolId": "pool-a",
                "temperature": 40,
                "status": "failed",
            },
            {
                "serial": "disk-2",
                "poolId": "pool-a",
                "temperature": 32,
            },
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    disk_1 = next(drive for drive in drives if drive.get("serial") == "disk-1")
    assert storage_drives._drive_temperature(disk_1) == 40.0
    assert storage_drives._drive_health(disk_1) == "at_risk"


def test_storage_drive_extraction_ignores_non_unique_display_names() -> None:
    """Drive display names should not collapse global identity matching."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 6,
                "drives": [
                    {
                        "name": "Drive",
                        "temperature": 30 + index,
                    }
                    for index in range(1, 6)
                ],
            }
        ],
        "disks": [
            {
                "name": "Drive",
                "serial": f"disk-{index}",
                "poolId": "pool-a",
            }
            for index in range(1, 7)
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 6
    assert {storage_drives._drive_key(drive, index) for index, drive in enumerate(drives)} == {
        "disk_1",
        "disk_2",
        "disk_3",
        "disk_4",
        "disk_5",
        "disk_6",
    }


def test_storage_drive_extraction_rejects_foreign_pool_candidates() -> None:
    """Single-pool global fallback should not promote foreign pool disks."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 6,
                "drives": [
                    {
                        "serial": f"disk-{index}",
                        "temperature": 30 + index,
                    }
                    for index in range(1, 6)
                ],
            }
        ],
        "disks": [
            {
                "serial": f"disk-{index}",
                "poolId": "pool-a",
                "temperature": 30 + index,
                "healthScore": 5,
            }
            for index in range(1, 6)
        ]
        + [
            {
                "serial": "foreign-disk",
                "poolId": "pool-b",
                "temperature": 41,
                "healthScore": 5,
            }
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 5
    assert "foreign_disk" not in {
        storage_drives._drive_key(drive, index) for index, drive in enumerate(drives)
    }


def test_storage_drive_extraction_rejects_known_foreign_pool_members() -> None:
    """Known stale local disks should not override explicit foreign pool refs."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 6,
                "drives": [
                    *[
                        {
                            "serial": f"disk-{index}",
                            "temperature": 30 + index,
                        }
                        for index in range(1, 5)
                    ],
                    {
                        "serial": "stale-disk",
                        "temperature": 39,
                    },
                ],
            }
        ],
        "disks": [
            {
                "serial": f"disk-{index}",
                "poolId": "pool-a",
                "healthScore": 5,
            }
            for index in range(1, 5)
        ]
        + [
            {
                "serial": "stale-disk",
                "poolId": "pool-b",
                "healthScore": 5,
            },
            {
                "serial": "disk-5",
                "poolId": "pool-a",
                "healthScore": 5,
            },
            {
                "serial": "disk-6",
                "poolId": "pool-a",
                "healthScore": 5,
            },
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 6
    assert {storage_drives._drive_key(drive, index) for index, drive in enumerate(drives)} == {
        "disk_1",
        "disk_2",
        "disk_3",
        "disk_4",
        "disk_5",
        "disk_6",
    }


def test_storage_drive_extraction_rejects_conflicting_stable_pool_refs() -> None:
    """Stable pool reference conflicts should override weak name matches."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 1,
            }
        ],
        "disks": [
            {
                "serial": "foreign-disk",
                "poolId": "pool-b",
                "poolName": "Primary",
                "temperature": 42,
            }
        ],
    }

    pools = storage_pools._pools(payload)

    assert storage_drives._pool_drives(pools[0]) == []


def test_storage_drive_extraction_keeps_pool_reference_groups_separate() -> None:
    """Pool IDs should not match unrelated RAID-group identifiers."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "activeRaidGroupId": "foreign-pool-id",
                "driveCount": 1,
            }
        ],
        "disks": [
            {
                "serial": "foreign-disk",
                "poolId": "foreign-pool-id",
                "raidGroupId": "raid-b",
                "temperature": 42,
            }
        ],
    }

    pools = storage_pools._pools(payload)

    assert storage_drives._pool_drives(pools[0]) == []


def test_storage_drive_extraction_normalizes_pool_reference_values() -> None:
    """Equivalent pool references should match across case and formatting."""
    payload = {
        "pools": [
            {
                "id": "POOL-A",
                "driveCount": 2,
            }
        ],
        "disks": [
            {
                "serial": "disk-1",
                "poolId": "pool-a",
                "temperature": 31,
            },
            {
                "serial": "disk-2",
                "poolId": "pool-a",
                "temperature": 32,
            },
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 2
    assert {drive.get("serial") for drive in drives} == {"disk-1", "disk-2"}


def test_storage_drive_extraction_allows_uncomparable_reference_fallback() -> None:
    """Uncomparable explicit references should not block single-pool completion."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "driveCount": 2,
                "drives": [
                    {
                        "serial": "disk-1",
                        "temperature": 31,
                    }
                ],
            }
        ],
        "disks": [
            {
                "serial": "disk-1",
                "raidGroupId": "rg-a",
            },
            {
                "serial": "disk-2",
                "raidGroupId": "rg-a",
            },
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 2
    assert {drive.get("serial") for drive in drives} == {"disk-1", "disk-2"}
    disk_1 = next(drive for drive in drives if drive.get("serial") == "disk-1")
    assert storage_drives._drive_temperature(disk_1) == 31.0


def test_storage_drive_extraction_rejects_foreign_raid_group_candidates() -> None:
    """Foreign raid-group disks should not be guessed into a single pool."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "activeRaidGroupId": "raid-a",
                "driveCount": 6,
                "drives": [
                    {
                        "serial": f"disk-{index}",
                        "raidGroupId": "raid-a",
                    }
                    for index in range(1, 6)
                ],
            }
        ],
        "disks": [
            {
                "serial": f"disk-{index}",
                "raidGroupId": "raid-a",
                "healthScore": 5,
            }
            for index in range(1, 6)
        ]
        + [
            {
                "serial": "foreign-disk",
                "raidGroupId": "raid-b",
                "healthScore": 5,
            }
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 5
    assert "foreign_disk" not in {
        storage_drives._drive_key(drive, index) for index, drive in enumerate(drives)
    }


def test_storage_drive_extraction_matches_compatible_identity_fields() -> None:
    """Drive IDs should not match another drive's slot or bay value."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 2,
                "drives": [
                    {
                        "serial": "serial-a",
                        "slotId": "1",
                        "temperature": 31,
                    }
                ],
            }
        ],
        "disks": [
            {
                "id": "1",
                "serial": "serial-b",
                "poolId": "pool-a",
                "healthScore": 5,
            },
            {
                "serial": "serial-a",
                "poolId": "pool-a",
                "healthScore": 5,
            },
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 2
    assert {drive.get("serial") for drive in drives} == {"serial-a", "serial-b"}
    serial_a = next(drive for drive in drives if drive.get("serial") == "serial-a")
    assert storage_drives._drive_temperature(serial_a) == 31.0


def test_storage_drive_extraction_keeps_serial_match_across_id_aliases() -> None:
    """Different stable-id aliases should not block an exact serial match."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 2,
                "drives": [
                    {
                        "uuid": "local-uuid",
                        "serial": "disk-1",
                        "temperature": 31,
                    }
                ],
            }
        ],
        "disks": [
            {
                "id": "global-id",
                "serial": "disk-1",
                "poolId": "pool-a",
            },
            {
                "serial": "disk-2",
                "poolId": "pool-a",
            },
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    disk_1 = next(drive for drive in drives if drive.get("serial") == "disk-1")
    assert storage_drives._drive_temperature(disk_1) == 31.0


def test_storage_drive_extraction_rejects_slot_match_with_serial_conflict() -> None:
    """Stale local slot data should not overwrite a replacement drive."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 2,
                "drives": [
                    {
                        "serial": "old-serial",
                        "slotId": "1",
                        "temperature": 31,
                    }
                ],
            }
        ],
        "disks": [
            {
                "serial": "new-serial",
                "slotId": "1",
                "poolId": "pool-a",
                "temperature": 36,
                "healthScore": 5,
            },
            {
                "serial": "disk-2",
                "slotId": "2",
                "poolId": "pool-a",
                "temperature": 32,
                "healthScore": 5,
            },
        ],
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(drives) == 2
    assert {drive.get("serial") for drive in drives} == {"new-serial", "disk-2"}
    replacement = next(drive for drive in drives if drive.get("serial") == "new-serial")
    assert storage_drives._drive_temperature(replacement) == 36.0


def test_storage_drive_extraction_does_not_guess_ambiguous_single_pool_extras() -> None:
    """Single-pool fallback should not guess when extra global disks are ambiguous."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "label": "Primary",
                "driveCount": 6,
            }
        ],
        "disks": [
            {"serial": f"disk-{index}", "temperature": 30 + index}
            for index in range(1, 8)
        ],
    }

    pools = storage_pools._pools(payload)

    assert storage_drives._pool_drives(pools[0]) == []
    assert storage_drives._pool_drive_count(pools[0]) == 6


def test_storage_drive_extraction_does_not_guess_global_disks_for_multiple_pools() -> None:
    """Unreferenced global disks should not be assigned across multiple pools."""
    payload = {
        "pools": [
            {"id": "pool-a", "driveCount": 2},
            {"id": "pool-b", "driveCount": 1},
        ],
        "disks": [
            {"serial": "disk-1", "temperature": 31},
            {"serial": "disk-2", "temperature": 32},
            {"serial": "disk-3", "temperature": 33},
        ],
    }

    pools = storage_pools._pools(payload)

    assert storage_drives._pool_drives(pools[0]) == []
    assert storage_drives._pool_drives(pools[1]) == []
    assert storage_drives._pool_drive_count(pools[0]) == 2
    assert storage_drives._pool_drive_count(pools[1]) == 1


def test_storage_pool_list_and_identity_fallbacks() -> None:
    """Pool discovery should accept nested and alternate payload shapes."""
    payload = {
        "storage": {
            "volumeList": [
                {"name": "Main", "status": "ok", "capacity": 100},
                {"serial": "disk-only", "status": "ok", "capacity": 100},
                {"data": {"ignored": True}, "name": "wrapper", "status": "ok"},
            ],
            "disks": [
                {"serial": "disk-1", "poolId": "Main", "healthScore": 4},
                {"serial": "disk-1", "temperature": 35},
            ],
        }
    }

    pools = storage_pools._pools(payload)

    assert len(pools) == 1
    assert pools[0]["name"] == "Main"
    assert pools[0]["__global_disks"][0]["temperature"] == 35
    assert storage_pools._pool_key({}, 1) == "pool_2"
    assert storage_pools._pool_from_key(payload, "pool_1")[1] == 0
    assert storage_pools._pool_from_key(payload, "main")[1] == 0
    assert storage_pools._pool_from_key(payload, "missing") == (None, None)
    assert storage_pools._pool_name({"id": "550e8400-e29b-41d4-a716-446655440000"}, 0) == "Pool 1"
    assert storage_pools._pool_name({"poolId": "tank"}, 0) == "tank"


def test_storage_pool_status_progress_and_aggregates() -> None:
    """Pool status and progress helpers should cover nested variants."""
    healthy = {"status": {"state": "OK"}, "capacity": 10, "used": 1}
    degraded = {
        "condition": "Disk failure",
        "drives": [{"health": "ok"}, {"health": "failed"}],
        "progress": {"rebuildProgress": "42"},
    }
    syncing = {
        "state": "Synchronizing",
        "raid": "RAID5",
        "sync": {"percentComplete": "55"},
    }
    payload = {"pools": [healthy, degraded, syncing]}

    assert storage_pools._pool_status(healthy) == "healthy"
    assert storage_pools._pool_status(degraded) == "degraded"
    assert storage_pools._pool_status({"status": ["bad"]}) is None
    assert storage_pools._aggregate_status(payload) == "degraded"
    assert storage_pools._aggregate_status({"pools": [{"name": "Unknown"}]}) is None
    assert storage_pools._degraded_pool_count(payload) == 1
    assert storage_pools._at_risk_disk_count(payload) == 1
    assert storage_pools._pool_has_problem(degraded) is True
    assert storage_pools._pool_in_maintenance(degraded) is True
    assert storage_pools._pool_in_maintenance(syncing) is True
    assert storage_pools._pool_raid_level(syncing) == "RAID5"
    assert storage_pools._pool_raid_level({"raid": {"level": "RAID1"}}) == "RAID1"
    assert storage_pools._pool_rebuild_progress(degraded) == 42.0
    assert storage_pools._pool_sync_progress(syncing) == 55.0
    assert storage_pools._pool_progress(
        {"tree": {"rebuild": {"pct": "bad"}}},
        primary_keys=("missing",),
        context_hints=("rebuild",),
    ) is None


def test_throughput_parses_nested_units_and_invalid_values() -> None:
    """Throughput helpers should parse dict/list/unit variants defensively."""
    assert storage_throughput._parse_throughput_value(1200, key_norm="readkbps") == 1.2
    assert storage_throughput._parse_throughput_value("1.5 GiB/s") == 1610.612736
    assert storage_throughput._parse_throughput_value("9 XB/s") == 9
    assert storage_throughput._parse_throughput_value({"rate": 2, "unit": "KiB/s"}) == 0.002048
    assert storage_throughput._parse_throughput_value({"unit": "MB/s"}) is None
    assert storage_throughput._parse_throughput_value(["bad"]) is None

    nested = {
        "data": [
            {"ignored": "bad"},
            {"metrics": {"networkRead": {"value": 3, "unit": "MB/s"}}},
        ]
    }
    assert storage_throughput._read_throughput_mb_s(nested) == 3
    assert storage_throughput._read_throughput_mb_s(
        {"disks": [{"readKBPS": "bad"}]},
    ) is None


def test_snapshot_inventory_sensor_exposes_compact_inventory_metadata() -> None:
    """Snapshot inventory sensors should expose count plus compact metadata."""
    target = {
        "id": "shared-1",
        "type": "shared",
        "name": "Shared",
        "enabled": True,
        "total_count": 1,
    }
    targets = snapshot_types.SnapshotTargets()
    targets.replace([target])
    coordinator = types.SimpleNamespace(
        is_device_online=True,
        snapshot_targets=targets,
        snapshot_inventory={
            "shared_shared-1": {
                "snapshot_count": 2,
                "snapshot_count_source": "inventory_total",
                "returned_snapshot_count": 2,
                "locked_count": 1,
                "inventory_total": 2,
                "inventory_offset": 0,
                "inventory_limit": 256,
                "inventory_truncated": False,
                "latest_snapshot_time": "2026-05-16T12:00:00Z",
                "oldest_snapshot_time": "2026-05-15T12:00:00Z",
                "latest_snapshot_id": "new",
                "oldest_snapshot_id": "old",
                "latest_snapshot_name": "New",
                "oldest_snapshot_name": "Old",
                "latest_snapshot_description": "Before maintenance",
                "oldest_snapshot_description": None,
                "snapshot_ids": ["new", "old"],
                "snapshot_names": ["New", "Old"],
                "snapshot_descriptions": ["Before maintenance"],
                "snapshot_metadata_truncated": False,
                "snapshot_metadata_limit": 10,
                "recent_snapshots": [
                    {
                        "id": "new",
                        "name": "New",
                        "description": "Before maintenance",
                        "locked": True,
                        "created_at": "2026-05-16T12:00:00Z",
                    }
                ],
                "recent_snapshot_count": 1,
                "recent_snapshot_limit": 10,
            }
        },
        snapshot_inventory_errors={},
    )

    entity = sensor_module.UnifiUnasSnapshotInventorySensor(
        coordinator,
        _FakeEntry(),
        target,
    )

    assert entity.native_value == 2
    assert entity._attr_unique_id == "device-1_snapshot_shared_shared_1_inventory"
    attributes = entity.extra_state_attributes
    assert attributes["snapshot_inventory_available"] is True
    assert attributes["snapshot_inventory_status"] == "ok"
    assert attributes["snapshot_count_source"] == "inventory_total"
    assert attributes["returned_snapshot_count"] == 2
    assert attributes["inventory_locked_count"] == 1
    assert attributes["inventory_total"] == 2
    assert attributes["latest_snapshot_id"] == "new"
    assert attributes["latest_snapshot_description"] == "Before maintenance"
    assert attributes["snapshot_ids"] == ["new", "old"]
    assert attributes["snapshot_metadata_truncated"] is False
    assert attributes["snapshot_metadata_limit"] == 10
    assert attributes["recent_snapshots"][0]["id"] == "new"


def test_snapshot_inventory_sensor_falls_back_to_settings_count() -> None:
    """Inventory sensors should still show settings count when list reads fail."""
    target = {
        "id": "mydrive-1",
        "type": "mydrive",
        "name": "Backup User",
        "enabled": True,
        "total_count": 3,
    }
    targets = snapshot_types.SnapshotTargets()
    targets.replace([target])
    coordinator = types.SimpleNamespace(
        is_device_online=True,
        snapshot_targets=targets,
        snapshot_inventory={},
        snapshot_inventory_errors={"mydrive_mydrive-1": "unsupported"},
    )
    entity = sensor_module.UnifiUnasSnapshotInventorySensor(
        coordinator,
        _FakeEntry(),
        target,
    )

    assert entity.native_value == 3
    assert entity.extra_state_attributes["snapshot_inventory_available"] is False
    assert entity.extra_state_attributes["snapshot_inventory_status"] == "unsupported"
    assert (
        entity.extra_state_attributes["snapshot_count_source"]
        == "snapshot_settings_total_count"
    )


def test_snapshot_inventory_sensor_tolerates_malformed_inventory_state() -> None:
    """Malformed inventory runtime data should fall back to settings metadata."""
    target = {
        "id": "shared-2",
        "type": "shared",
        "name": "Shared",
        "enabled": True,
        "total_count": 4,
    }
    targets = snapshot_types.SnapshotTargets()
    targets.replace([target])
    coordinator = types.SimpleNamespace(
        is_device_online=True,
        snapshot_targets=targets,
        snapshot_inventory=["bad"],
        snapshot_inventory_errors=["also bad"],
    )
    entity = sensor_module.UnifiUnasSnapshotInventorySensor(
        coordinator,
        _FakeEntry(),
        target,
    )

    assert entity.native_value == 4
    attributes = entity.extra_state_attributes
    assert attributes["snapshot_inventory_available"] is False
    assert attributes["snapshot_inventory_status"] == "fallback"
    assert attributes["recent_snapshots"] == []
    assert attributes["snapshot_metadata_truncated"] is False
    assert attributes["snapshot_metadata_limit"] == 10


def test_throughput_keeps_explicit_aggregate_values() -> None:
    """Explicit aggregate throughput should still take precedence over disk sums."""
    payload = {
        "readThroughput": "31.5 MB/s",
        "writeThroughput": "67.25 MB/s",
        "disks": [
            {"readKBPS": 1200, "writeKBPS": 1500},
            {"readKBPS": 800, "writeKBPS": 2500},
        ],
    }

    assert storage_throughput._read_throughput_mb_s(payload) == 31.5
    assert storage_throughput._write_throughput_mb_s(payload) == 67.25


def test_storage_parser_matches_global_disks_to_multiple_pools() -> None:
    """Pool helpers should map global disks to their owning pool."""
    payload = {
        "pools": [
            {
                "id": "pool-a",
                "name": "Pool A",
                "capacity": 10_000,
                "used": 4_000,
                "state": "healthy",
            },
            {
                "id": "pool-b",
                "name": "Pool B",
                "size": 20_000,
                "used": 5_000,
                "status": "degraded",
            },
        ],
        "disks": [
            {"poolId": "pool-a", "temperature": 31, "healthScore": 5},
            {"poolId": "pool-a", "temperature": 35, "healthScore": 5},
            {"poolId": "pool-b", "temperature": 40, "healthScore": 2},
        ],
    }

    pools = storage_pools._pools(payload)

    assert len(pools) == 2
    assert storage_drives._pool_drive_count(pools[0]) == 2
    assert storage_drives._pool_drive_count(pools[1]) == 1
    assert storage_drives._pool_average_drive_temperature(pools[0]) == 33.0
    assert storage_drives._pool_at_risk_drive_count(pools[1]) == 1
    assert storage_pools._aggregate_status(payload) == "degraded"


def test_storage_capacity_uses_nested_storage_summaries() -> None:
    """Capacity helpers should handle nested summary payload variants."""
    payload = {
        "storage": {
            "totalStorageBytes": 20_000,
            "usedStorageBytes": 8_000,
            "availableStorageBytes": 12_000,
        },
        "pools": [
            {
                "name": "Pool A",
                "summary": {
                    "totalSize": 10_000,
                    "freeSize": 6_000,
                },
            }
        ],
    }
    pool = storage_pools._pools(payload)[0]

    assert storage_capacity._aggregate_capacity(payload) == 20_000
    assert storage_capacity._aggregate_usage(payload) == 8_000
    assert storage_capacity._aggregate_available(payload) == 12_000
    assert storage_capacity._pool_capacity(pool) == 10_000
    assert storage_capacity._pool_usage(pool) == 4_000
    assert storage_capacity._pool_available(pool) == 6_000


def test_aggregate_capacity_ignores_generic_response_metadata() -> None:
    """Generic root total/used/free counters must not override pool bytes."""
    payload = {
        "total": 2,
        "used": 1,
        "free": 1,
        "pools": [
            {
                "name": "Pool A",
                "totalBytes": 10_000,
                "usedBytes": 4_000,
            },
            {
                "name": "Pool B",
                "totalBytes": 20_000,
                "usedBytes": 6_000,
            },
        ],
    }

    assert storage_capacity._aggregate_capacity(payload) == 30_000
    assert storage_capacity._aggregate_usage(payload) == 10_000
    assert storage_capacity._aggregate_available(payload) == 20_000


def test_aggregate_capacity_ignores_nested_generic_response_metadata() -> None:
    """Generic nested counters should not override pool-derived byte values."""
    payload = {
        "storage": {
            "total": 2,
            "used": 1,
            "free": 1,
        },
        "pools": [
            {
                "name": "Pool A",
                "totalBytes": 10_000,
                "usedBytes": 4_000,
            }
        ],
    }

    assert storage_capacity._aggregate_capacity(payload) == 10_000
    assert storage_capacity._aggregate_usage(payload) == 4_000
    assert storage_capacity._aggregate_available(payload) == 6_000


def test_storage_parser_reads_nested_volume_payloads() -> None:
    """Pool discovery should support nested volume-style payloads."""
    payload = {
        "storage": {
            "volumes": [
                {
                    "id": "pool-a",
                    "label": "Main",
                    "state": "healthy",
                    "usage": {
                        "total": 50_000,
                        "used": 25_000,
                    },
                }
            ],
            "disks": [
                {
                    "serial": "SLOT1",
                    "pool": {"id": "pool-a"},
                    "slotId": "1",
                    "smart": {"temperature": "41.2", "powerOnHours": 1234},
                }
            ],
        },
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(pools) == 1
    assert storage_pools._pool_name(pools[0], 0) == "Main"
    assert storage_pools._pool_status(pools[0]) == "healthy"
    assert storage_capacity._pool_usage(pools[0]) == 25_000
    assert len(drives) == 1
    assert storage_drives._drive_key(drives[0], 0) == "slot1"
    assert storage_drives._drive_temperature(drives[0]) == 41.2
    assert storage_drives._drive_power_on_hours(drives[0]) == 1234


def test_storage_parser_recurses_into_data_list_wrappers() -> None:
    """Data/result list wrappers should not become synthetic pool entries."""
    payload = {
        "data": [
            {
                "volumes": [
                    {
                        "id": "pool-a",
                        "label": "Main",
                        "state": "healthy",
                        "usage": {
                            "total": 50_000,
                            "used": 25_000,
                        },
                    }
                ],
                "disks": [
                    {
                        "serial": "SLOT1",
                        "pool": {"id": "pool-a"},
                        "slotId": "1",
                        "smart": {"temperature": "41.2"},
                    }
                ],
            }
        ]
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert len(pools) == 1
    assert storage_pools._pool_name(pools[0], 0) == "Main"
    assert storage_capacity._pool_capacity(pools[0]) == 50_000
    assert len(drives) == 1
    assert storage_drives._drive_key(drives[0], 0) == "slot1"


def test_storage_parser_keeps_direct_and_nested_pool_list_items() -> None:
    """Mixed explicit pool lists should keep direct pools and nested wrappers."""
    payload = {
        "storagePools": [
            {"id": "pool-a", "label": "A", "state": "healthy"},
            {
                "volumes": [
                    {"id": "pool-b", "label": "B", "state": "degraded"}
                ]
            },
        ]
    }

    pools = storage_pools._pools(payload)

    assert len(pools) == 2
    assert storage_pools._pool_name(pools[0], 0) == "A"
    assert storage_pools._pool_name(pools[1], 1) == "B"


def test_storage_parser_preserves_outer_explicit_pool_entries() -> None:
    """Explicit pool entries should not be replaced by nested child lists."""
    payload = {
        "storagePools": [
            {
                "id": "pool-a",
                "label": "A",
                "state": "healthy",
                "volumes": [
                    {"id": "child-volume", "label": "Child", "state": "degraded"}
                ],
            }
        ]
    }

    pools = storage_pools._pools(payload)

    assert len(pools) == 1
    assert storage_pools._pool_name(pools[0], 0) == "A"


def test_storage_parser_filters_metadata_from_explicit_pool_lists() -> None:
    """Explicit pool lists should ignore metadata wrappers without pool shape."""
    payload = {
        "storagePools": [
            {"metadata": {"total": 1}},
            {
                "volumes": [
                    {"id": "pool-a", "label": "A", "state": "healthy"}
                ]
            },
        ]
    }

    pools = storage_pools._pools(payload)

    assert len(pools) == 1
    assert storage_pools._pool_name(pools[0], 0) == "A"


def test_storage_parser_collects_disks_from_all_data_wrappers() -> None:
    """Every wrapper's disk list should be available to parsed pools."""
    payload = {
        "data": [
            {
                "volumes": [
                    {"id": "pool-a", "label": "A", "state": "healthy"},
                ],
                "disks": [
                    {
                        "serial": "SLOT1",
                        "pool": {"id": "pool-a"},
                        "slotId": "1",
                        "smart": {"temperature": 31},
                    }
                ],
            },
            {
                "volumes": [
                    {"id": "pool-b", "label": "B", "state": "healthy"},
                ],
                "disks": [
                    {
                        "serial": "SLOT2",
                        "pool": {"id": "pool-b"},
                        "slotId": "2",
                        "smart": {"temperature": 42},
                    }
                ],
            },
        ]
    }

    pools = storage_pools._pools(payload)

    assert len(pools) == 2
    assert storage_drives._pool_drive_count(pools[0]) == 1
    assert storage_drives._pool_drive_count(pools[1]) == 1
    assert storage_drives._pool_average_drive_temperature(pools[0]) == 31.0
    assert storage_drives._pool_average_drive_temperature(pools[1]) == 42.0


def test_storage_parser_merges_duplicate_global_disk_records() -> None:
    """Deduped disk records should keep richer pool and SMART fields."""
    payload = {
        "pools": [{"id": "pool-a", "label": "A", "state": "healthy"}],
        "disks": [
            {
                "serial": "SLOT1",
                "poolId": "pool-a",
                "temperature": 31,
                "healthScore": 5,
            }
        ],
        "storage": {
            "disks": [
                {
                    "serial": "SLOT1",
                    "slotId": "1",
                }
            ]
        },
    }

    pools = storage_pools._pools(payload)

    assert storage_drives._pool_drive_count(pools[0]) == 1
    assert storage_drives._pool_average_drive_temperature(pools[0]) == 31.0


def test_storage_parser_matches_global_disks_by_pool_uuid() -> None:
    """Global disk matching should use pool UUID/name references, not only id."""
    payload = {
        "pools": [{"uuid": "pool-uuid", "label": "A", "state": "healthy"}],
        "disks": [
            {
                "serial": "SLOT1",
                "poolUuid": "pool-uuid",
                "temperature": 31,
            }
        ],
    }

    pools = storage_pools._pools(payload)

    assert storage_drives._pool_drive_count(pools[0]) == 1
    assert storage_drives._pool_average_drive_temperature(pools[0]) == 31.0


def test_storage_parser_matches_disks_by_alternate_pool_identifiers() -> None:
    """Alternative firmware pool and disk identifiers should be matched."""
    payload = {
        "storagePools": [
            {
                "poolId": "pool-a",
                "state": "healthy",
                "capacity": 10_000,
            }
        ],
        "disks": [
            {
                "storagePoolId": "pool-a",
                "slotId": "1",
                "temperature": 31,
            }
        ],
    }

    pools = storage_pools._pools(payload)

    assert len(pools) == 1
    assert storage_pools._pool_key(pools[0], 0) == "pool_a"
    assert storage_drives._pool_drive_count(pools[0]) == 1
    assert storage_drives._pool_average_drive_temperature(pools[0]) == 31.0


def test_pool_key_keeps_legacy_name_precedence_over_new_pool_ids() -> None:
    """New firmware pool ids should not rewrite existing name-based entity ids."""
    pool = {
        "name": "Primary Pool",
        "label": "Primary Label",
        "poolId": "firmware-pool-id",
        "storagePoolId": "firmware-storage-pool-id",
        "volumeId": "firmware-volume-id",
        "state": "healthy",
        "capacity": 10_000,
    }

    assert storage_pools._pool_key(pool, 0) == "primary_pool"


def test_storage_parser_rejects_disk_shaped_pool_reference_records() -> None:
    """Pool-reference disk records in wrappers must not become pool entries."""
    payload = {
        "data": [
            {
                "slotId": "1",
                "poolId": "pool-a",
                "status": "healthy",
                "capacity": 10_000,
            }
        ]
    }

    assert storage_pools._pools(payload) == []


def test_explicit_pool_list_rejects_sparse_disk_reference_records() -> None:
    """Explicit pool lists should not promote sparse disk reference records."""
    payload = {
        "storagePools": [
            {
                "slotId": "1",
                "storagePoolId": "pool-a",
                "status": "healthy",
            }
        ]
    }

    assert storage_pools._pools(payload) == []


def test_storage_parser_preserves_nested_smart_when_deduping_disks() -> None:
    """Scalar SMART state should not replace richer nested SMART metrics."""
    payload = {
        "pools": [{"id": "pool-a", "label": "A", "state": "healthy"}],
        "disks": [
            {
                "serial": "SLOT1",
                "poolId": "pool-a",
                "smart": "passed",
            }
        ],
        "storage": {
            "disks": [
                {
                    "serial": "SLOT1",
                    "smart": {"temperature": 41, "powerOnHours": 1234},
                }
            ]
        },
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert storage_drives._drive_temperature(drives[0]) == 41.0
    assert storage_drives._drive_power_on_hours(drives[0]) == 1234
    assert storage_drives._drive_health(drives[0]) == "optimal"


def test_storage_parser_uses_later_duplicate_disk_scalar_values() -> None:
    """Conflicting duplicate disk scalars should use the later payload value."""
    payload = {
        "pools": [{"id": "pool-a", "label": "A", "state": "healthy"}],
        "disks": [
            {
                "serial": "SLOT1",
                "poolId": "pool-a",
                "health": "healthy",
            }
        ],
        "storage": {
            "disks": [
                {
                    "serial": "SLOT1",
                    "health": "failed",
                }
            ]
        },
    }

    pools = storage_pools._pools(payload)
    drives = storage_drives._pool_drives(pools[0])

    assert storage_drives._drive_health(drives[0]) == "at_risk"
    assert storage_drives._pool_at_risk_drive_count(pools[0]) == 1


def test_storage_parser_falls_back_when_top_level_pools_is_empty() -> None:
    """Empty top-level pools should not block nested pool discovery."""
    payload = {
        "pools": [],
        "storage": {
            "volumes": [
                {
                    "id": "pool-a",
                    "label": "Main",
                    "state": "healthy",
                    "usage": {"total": 50_000, "used": 25_000},
                }
            ]
        },
    }

    pools = storage_pools._pools(payload)

    assert len(pools) == 1
    assert storage_pools._pool_name(pools[0], 0) == "Main"
    assert storage_capacity._pool_usage(pools[0]) == 25_000


def test_storage_parser_does_not_treat_state_only_disk_records_as_pools() -> None:
    """Weak disk-shaped objects in data wrappers should not become pools."""
    payload = {
        "data": [
            {"id": "disk-0", "state": "online"},
            {"serial": "disk-1", "slotId": "1", "state": "online"},
            {"serial": "disk-2", "slotId": "2", "size": 10_000, "state": "online"},
        ]
    }

    assert storage_pools._pools(payload) == []


def test_storage_parser_accepts_sparse_explicit_pool_lists() -> None:
    """Explicit pool list keys should not need the generic wrapper signature."""
    payload = {"storagePools": [{"id": "pool-a", "state": "healthy"}]}

    pools = storage_pools._pools(payload)

    assert len(pools) == 1
    assert storage_pools._pool_status(pools[0]) == "healthy"


def test_pool_status_extracts_nested_health_status() -> None:
    """Mapping-valued health fields should not become literal state strings."""
    assert storage_pools._pool_status({"health": {"status": "healthy"}}) == "healthy"
    assert storage_pools._pool_status({"health": {"state": "degraded"}}) == "degraded"


def test_drive_like_filter_ignores_container_like_nodes() -> None:
    """Only drive-like nested entries should be collected from raid payloads."""
    payload = {
        "raidGroups": [
            {
                "id": "rg-main",
                "status": "active",
                "state": "online",
                "slotId": "1",
                "poolId": "pool-1",
            },
            {
                "name": "Bay 1",
                "poolId": "pool-1",
                "slotId": "1",
                "temperature": 34.0,
                "healthScore": 5,
            },
            {"children": [{"serial": "SLOT2", "poolId": "pool-1", "temp": 31.0}]},
        ]
    }

    drives = storage_drives._collect_drive_like_dicts(payload["raidGroups"])

    assert len(drives) == 2
    assert any(drive.get("serial") == "SLOT2" for drive in drives)
    assert any(drive.get("name") == "Bay 1" and drive.get("healthScore") == 5 for drive in drives)
    assert not any(
        not item.get("serial") and item.get("status") == "online"
        for item in drives
    )


def test_drive_like_filter_keeps_identity_only_raid_members() -> None:
    """Drive entries with identity and placement should not require metrics."""
    payload = {
        "raidGroups": [
            {
                "id": "rg-main",
                "status": "active",
                "state": "online",
                "slotId": "1",
                "poolId": "pool-1",
            },
            {"serial": "SLOT2", "poolId": "pool-1", "slotId": "2"},
        ]
    }

    drives = storage_drives._collect_drive_like_dicts(payload["raidGroups"])

    assert drives == [{"serial": "SLOT2", "poolId": "pool-1", "slotId": "2"}]


@pytest.mark.parametrize("progress,expected", [
    (0, 0), (0.5, 0.5), (1, 1), (25, 25), (100, 100), ("42.5", 42.5),
    (-1, None), (101, None), (True, None), ({}, None), ([], None),
    ("invalid", None), (float("nan"), None), (float("inf"), None),
])
def test_raid_group_progress_is_bounded_percent_not_a_guessed_fraction(progress, expected):
    pool = {"raidGroups": [{"progress": progress}]}
    assert storage_pools._pool_rebuild_progress(pool) == expected


def test_raid_progress_uses_slowest_active_data_group_and_preserves_direct_field():
    pool = {"raidGroups": [
        {"progress": 0}, {"progress": 100}, {"progress": 35}, {"progress": 80},
        {"progress": 1, "isSSDCache": True}, "invalid",
    ]}
    assert storage_pools._pool_rebuild_progress(pool) == 35
    assert storage_pools._pool_in_maintenance(pool)
    pool["rebuildProgress"] = 60
    assert storage_pools._pool_rebuild_progress(pool) == 60
    pool = {"raidGroups": [{"status": "rebuilding"}, {"progress": 80}]}
    assert storage_pools._pool_rebuild_progress(pool) is None
    assert storage_pools._pool_in_maintenance(pool)


@pytest.mark.parametrize("scrub,active", [
    ({"status": "running", "progress": 0}, True),
    ({"status": "running"}, True),
    ({"progress": 40}, True),
    ({"status": "idle", "progress": 40}, False),
    ({"status": "completed", "progress": 100}, False),
    ({"status": "failed", "progress": 40}, False),
    ({"status": "unknown"}, False), ({}, False), (None, False),
])
def test_scrubbing_is_maintenance_not_sync_or_rebuild(scrub, active):
    pool = {"dataScrubbing": scrub}
    assert storage_pools._pool_in_maintenance(pool) is active
    assert storage_pools._pool_sync_progress(pool) is None
    assert storage_pools._pool_rebuild_progress(pool) is None


def test_idle_raid_group_ignores_stale_progress_and_cache_only_is_not_data_maintenance():
    pool = {"raidGroups": [{"status": "fullyOperational", "progress": 30}]}
    assert storage_pools._pool_rebuild_progress(pool) == 0
    assert not storage_pools._pool_in_maintenance(pool)
    pool = {"raidGroups": [{"progress": 50, "isSSDCache": True}]}
    assert storage_pools._pool_rebuild_progress(pool) is None
    assert not storage_pools._pool_in_maintenance(pool)


def test_system_metadata_helpers_extract_unifi_os_values() -> None:
    """System metadata should expose the values shown in UniFi OS."""
    payload = {
        "_system": {
            "ip": "192.0.2.10",
            "uptime": 41724.48,
            "deviceState": "updateAvailable",
            "hardware": {"firmwareVersion": "5.0.17"},
            "cpu": {"temperature": 52.9},
            "apps": {
                "controllers": [
                    {
                        "name": "drive",
                        "version": "4.1.16",
                        "versionRaw": "4.1.16",
                    }
                ]
            },
        }
    }

    assert storage_system._system_ip(payload) == "192.0.2.10"
    assert storage_system._system_uptime_hours(payload) == 11.6
    assert system_metadata.unifi_os_version(payload) == "5.0.17"
    assert system_metadata.drive_version(payload) == "4.1.16"
    assert storage_system._cpu_temperature(payload) == 52.9
    assert storage_system._system_status(payload) == "update_available"


def test_system_metadata_helpers_handle_alternate_network_and_app_shapes() -> None:
    """System metadata should tolerate common UniFi OS payload variants."""
    payload = {
        "_system": {
            "interfaces": [
                {"ipv4": "127.0.0.1"},
                {"ipAddress": "198.51.100.20/24"},
            ],
            "uptimeMs": 7_200_000,
            "cpuTemperature": "48.5",
            "firmware_version": "5.0.18",
            "applications": [
                {
                    "slug": "unifi-drive",
                    "currentVersion": "4.2.0",
                }
            ],
        }
    }

    assert storage_system._system_ip(payload) == "198.51.100.20"
    assert storage_system._system_uptime_hours(payload) == 2.0
    assert storage_system._cpu_temperature(payload) == 48.5
    assert system_metadata.unifi_os_version(payload) == "5.0.18"
    assert system_metadata.drive_version(payload) == "4.2.0"


def test_cpu_temperature_is_rounded_to_recorded_precision() -> None:
    """CPU temperature states should not churn on insignificant payload jitter."""
    assert (
        storage_system._cpu_temperature({"_system": {"cpuTemperature": 48.54}})
        == 48.5
    )
    assert storage_system._cpu_temperature({"_system": {"cpu": {"temp": 48.55}}}) == 48.5
    assert (
        storage_system._cpu_temperature(
            {"_system": {"thermal": {"temperature": 48.56}}}
        )
        == 48.6
    )


def test_system_ip_accepts_ipv6_literals() -> None:
    """System IP monitoring should support IPv6 payload shapes."""
    payload = {"_system": {"ip": "[2001:0db8::10]"}}

    assert storage_system._system_ip(payload) == "2001:db8::10"


def test_system_ip_falls_back_to_nested_ipv6_interfaces() -> None:
    """Nested network interfaces should expose IPv6 when IPv4 is unavailable."""
    payload = {
        "_system": {
            "interfaces": [
                {"ipv4": "127.0.0.1"},
                {"ipv6Address": "2001:0db8::20/64"},
            ]
        }
    }

    assert storage_system._system_ip(payload) == "2001:db8::20"


def test_system_ip_reads_deep_network_address_lists() -> None:
    """System IP monitoring should handle network wrappers with address lists."""
    payload = {
        "_system": {
            "network": {
                "interfaces": [
                    {"addresses": ["127.0.0.1/8", "[2001:0db8::30]/64"]},
                ]
            }
        }
    }

    assert storage_system._system_ip(payload) == "2001:db8::30"


def test_drive_version_skips_matching_app_entries_without_versions() -> None:
    """Drive version lookup should keep scanning after empty matching entries."""
    payload = {
        "_system": {
            "applications": [
                {"slug": "unifi-drive"},
                {"id": "drive", "currentVersion": "4.2.1"},
            ],
        }
    }

    assert system_metadata.drive_version(payload) == "4.2.1"


def test_system_status_prefers_device_online_offline() -> None:
    """Device online/offline status should override generic deviceState text."""
    payload_online = {
        "_system": {
            "deviceState": "setup",
            "devices": {"unifiOS": [{"status": "online"}]},
        }
    }
    payload_offline = {
        "_system": {
            "deviceState": "updateAvailable",
            "devices": {"unifiOS": [{"status": "offline"}]},
        }
    }

    assert storage_system._system_status(payload_online) == "online"
    assert storage_system._system_status(payload_offline) == "offline"


def test_system_status_uses_offline_system_marker() -> None:
    """Synthetic offline marker on `_system` should force offline status."""
    payload = {"_system": {"status": "offline", "deviceState": "online"}}
    assert storage_system._system_status(payload) == "offline"


def test_system_status_prefers_nested_offline_over_top_level_online() -> None:
    """Nested device offline status should override stale top-level online."""
    payload = {
        "_system": {
            "status": "online",
            "devices": {"unifiOS": [{"status": "offline"}]},
        }
    }

    assert storage_system._system_status(payload) == "offline"


def test_system_status_preserves_top_level_status_when_nested_status_is_unknown() -> None:
    """Unknown nested device status should not erase top-level status."""
    payload = {
        "_system": {
            "status": "online",
            "devices": {"unifiOS": [{"status": "setup"}]},
        }
    }

    assert storage_system._system_status(payload) == "online"


def test_system_status_prefers_device_state_over_top_level_online() -> None:
    """Richer deviceState should override a generic top-level online marker."""
    payload = {
        "_system": {
            "status": "online",
            "deviceState": "updateAvailable",
            "devices": {"unifiOS": [{"status": "setup"}]},
        }
    }

    assert storage_system._system_status(payload) == "update_available"


def test_system_status_maps_updateavailable_status_field() -> None:
    """`_system.status` should map update-available to the sensor state."""
    payload = {"_system": {"status": "updateAvailable"}}
    assert storage_system._system_status(payload) == "update_available"


def test_system_status_prefers_device_state_over_stale_updateavailable_status() -> None:
    """Device state should override a stale top-level update-available marker."""
    payload = {
        "_system": {
            "status": "updateAvailable",
            "deviceState": "offline",
        }
    }

    assert storage_system._system_status(payload) == "offline"


def test_system_status_maps_setup_state() -> None:
    """Setup deviceState should map to setup when online/offline is unavailable."""
    payload_setup = {"_system": {"deviceState": "setup"}}
    assert storage_system._system_status(payload_setup) == "setup"


def test_system_status_accepts_state_field_variants() -> None:
    """Alternate firmware payloads may expose system state without deviceState."""
    payload_update = {"_system": {"state": "updateAvailable"}}
    payload_online = {"_system": {"state": "online"}}

    assert storage_system._system_status(payload_update) == "update_available"
    assert storage_system._system_status(payload_online) == "online"


def test_system_status_ignores_structured_state_payloads() -> None:
    """Structured state metadata should not override scalar status fields."""
    payload = {"_system": {"status": "online", "state": {"status": "setup"}}}

    assert storage_system._system_status(payload) == "online"


def test_system_status_preserves_known_status_over_unknown_state() -> None:
    """Unknown state tokens should not replace recognized status values."""
    payload = {"_system": {"status": "online", "state": "ready"}}

    assert storage_system._system_status(payload) == "online"


def test_update_helpers_extract_unifi_os_and_drive_versions() -> None:
    """Update entities should use UniFi OS and Drive update metadata."""
    payload = {
        "_system": {
            "latestUpdate": {"version": "v5.1.8+d8da07a"},
            "apps": {
                "controllers": [
                    {
                        "name": "drive",
                        "versionRaw": "4.1.16",
                        "updateAvailable": "4.2.2",
                    }
                ]
            },
        }
    }

    assert update_module._unifi_os_latest_version(payload) == "5.1.8"
    assert update_module._drive_latest_version(payload) == "4.2.2"
    assert update_module._system_model_name(
        {"_system": {"hardware": {"shortname": "UNAS2"}}}
    ) == "UNAS2"
    assert update_module._drive_application_name(payload) == "Drive"


def test_update_helpers_ignore_boolean_update_available() -> None:
    """Boolean no-update markers should not become display versions."""
    payload = {
        "_system": {
            "apps": {
                "controllers": [
                    {
                        "name": "drive",
                        "versionRaw": "4.1.16",
                        "updateAvailable": False,
                    }
                ]
            },
        }
    }

    assert update_module._drive_latest_version(payload) is None


def test_pool_maintenance_evaluation_requires_positive_in_progress_value() -> None:
    """Maintenance detection should not treat 0% as active maintenance."""
    pool_idle = {"rebuildProgress": 0}
    pool_running = {"rebuildProgress": 42}
    pool_done = {"rebuildProgress": 100}

    assert storage_pools._pool_in_maintenance(pool_idle) is False
    assert storage_pools._pool_in_maintenance(pool_running) is True
    assert storage_pools._pool_in_maintenance(pool_done) is False
