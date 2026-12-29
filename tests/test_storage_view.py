"""Regression checks for bounded per-refresh normalization."""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from tests.storage_fixtures import multi_pool_storage


@pytest.mark.parametrize("drive_count", [4, 7, 8])
@pytest.mark.parametrize("nested", [False, True], ids=["global", "pool-local"])
def test_multi_pool_layout_keeps_data_and_cache_identity_separate(drive_count, nested):
    """Exercise invented layouts without treating them as real-model fixtures."""
    from custom_components.unifi_unas import storage_drives, storage_view as module

    payload = multi_pool_storage(drive_count, nested=nested)
    coordinator = SimpleNamespace(data=payload)
    with patch.object(storage_drives, "_normalize_drives", wraps=storage_drives._normalize_drives) as normalize:
        view = module.storage_view(coordinator)
        for _ in range(10):
            for index, pool in enumerate(view.pools):
                members = view.drives(pool)
                assert {disk["id"] for disk in members} == {
                    f"disk-{slot}" for slot in range(index, drive_count, 2)
                }
                assert all(disk["poolId"] == pool["id"] for disk in members)
        assert normalize.call_count == 2
        assert set(view.cache_drives) == {"id_disk_0", "id_disk_1"}
        assert sum(len(view.drives(pool)) for pool in view.pools) == drive_count


def test_multi_pool_layout_does_not_guess_membership_for_extra_global_disks():
    """Spare, unassigned, empty and foreign-pool disks cannot fill another pool."""
    from custom_components.unifi_unas.storage_view import StorageView

    payload = multi_pool_storage()
    payload["disks"].extend([
        {"id": "spare", "isHotSpare": True},
        {"id": "unassigned", "temperature": 32},
        {"slotId": 9, "state": "empty"},
        {"id": "foreign", "poolId": "another-pool", "temperature": 32},
    ])
    view = StorageView(payload)
    assert [len(view.drives(pool)) for pool in view.pools] == [4, 4]


def test_storage_view_reuses_normalization_and_preserves_legacy_lookup():
    from custom_components.unifi_unas import storage_drives, storage_view as module

    payload = {"pools": [{"id": "pool-a", "name": "Primary", "drives": [
        {"serial": "drive-a", "temperature": 31},
    ]}]}
    coordinator = SimpleNamespace(data=payload)
    with patch.object(storage_drives, "_normalize_drives", wraps=storage_drives._normalize_drives) as normalize:
        view = module.storage_view(coordinator)
        pool = view.pool("pool_a")
        assert pool is view.pool("Primary")
        assert pool is view.pool("pool_1")
        assert pool is not None
        for _ in range(72):
            assert module.storage_view(coordinator) is view
            assert view.drives(pool)[0]["temperature"] == 31
        assert normalize.call_count == 1
        assert view.pool("missing") is None

    assert "__global_disks" not in payload["pools"][0]
    coordinator.data = {"pools": []}
    replacement = module.storage_view(coordinator)
    assert replacement is not view
    assert replacement.pool("pool_a") is None
    assert replacement.pools == []


def test_storage_view_explicit_invalidation_handles_in_place_updates():
    from custom_components.unifi_unas.storage_view import storage_view

    coordinator = SimpleNamespace(data={"pools": []})
    previous = storage_view(coordinator)
    coordinator.data["pools"].append({"id": "new-pool"})
    coordinator._storage_view = None
    assert storage_view(coordinator) is not previous
    assert storage_view(coordinator).pool("new_pool") is not None


def test_aggregate_and_pool_sensors_share_one_refresh_without_stale_values():
    from custom_components.unifi_unas import storage_drives, storage_pools, storage_view

    payload = multi_pool_storage(8, nested=True)
    payload["pools"][0]["raid"] = {"rebuild": [{"pct": "17"}]}
    coordinator = SimpleNamespace(data=payload)
    with (
        patch.object(storage_pools, "_pool_list", wraps=storage_pools._pool_list) as pools,
        patch.object(storage_drives, "_normalize_drives", wraps=storage_drives._normalize_drives) as drives,
    ):
        view = storage_view.storage_view(coordinator)
        for _ in range(3):
            assert storage_pools._maintenance_pool_count(view.aggregate_data) == 1
            assert storage_pools._pool_rebuild_progress(view.pools[0]) == 17
            storage_pools._at_risk_disk_count(view.aggregate_data)
            for pool in view.pools:
                assert len(view.drives(pool)) == 4
        assert pools.call_count == 1
        assert drives.call_count == 2

    payload["pools"][0]["raid"]["rebuild"][0]["pct"] = "51"
    coordinator._storage_view = None
    fresh = storage_view.storage_view(coordinator)
    assert storage_pools._pool_rebuild_progress(fresh.pools[0]) == 51
    assert "progress" not in payload["pools"][0]
    assert "__global_disks" not in payload["pools"][0]


def test_drive_index_preserves_lookup_priority_and_is_refresh_local():
    from custom_components.unifi_unas import storage_view as module

    coordinator = SimpleNamespace(data=multi_pool_storage(4, nested=True))
    with patch.object(module, "_drive_key", wraps=module._drive_key) as key:
        view = module.storage_view(coordinator)
        for _ in range(3):
            assert view.drive("pool_a", "pool_a_disk_2")["temperature"] == 32
            assert view.drive("pool_a", "disk-2")["temperature"] == 32
            assert view.drive("pool_a", "pool_a_drive_2")["temperature"] == 32
        assert key.call_count == 2
        assert view.drive("pool_b", "pool_b_disk_2") is None
        assert view.drive("missing", "drive_1") is None
    coordinator.data = multi_pool_storage(2, nested=True)
    assert module.storage_view(coordinator).drive("pool_a", "pool_a_disk_2") is None


def test_drive_index_prefers_first_exact_match_over_legacy_position():
    from custom_components.unifi_unas.storage_view import StorageView

    view = StorageView({"pools": [{"id": "p", "drives": [
        {"id": "drive_2", "temperature": 31},
        {"id": "drive-2", "temperature": 39},
    ]}]})
    assert view.drive("p", "p_drive_2")["temperature"] == 31


def test_throughput_is_shared_only_within_one_refresh():
    from custom_components.unifi_unas import storage_throughput as throughput
    from custom_components.unifi_unas.storage_view import StorageView

    raw = {"disks": [{"readKBPS": 1200, "writeKBPS": 700}]}
    data = StorageView(raw).aggregate_data
    with patch.object(throughput, "_throughput_disk_lists", wraps=throughput._throughput_disk_lists) as scans:
        assert throughput._read_throughput_mb_s(data) == 1.2
        assert throughput._write_throughput_mb_s(data) == 0.7
        assert throughput._throughput_values(data)["read"].source == "storage"
        scans.assert_called_once()
    assert "throughput" not in data
    raw["disks"][0]["readKBPS"] = 200
    assert throughput._read_throughput_mb_s(StorageView(raw).aggregate_data) == 0.2
