"""Bounded pool/drive normalization shared by entities for one refresh."""

from __future__ import annotations

from typing import Any

from .storage_drives import _cache_drive_key, _cache_drives, _drive_key, _legacy_drive_index, _pool_drives
from .storage_pools import StorageSnapshot, _pool_from_key, _pool_key
from .system_metadata import normalized_token


class StorageView:
    """Keep only the current payload's normalized pools and requested drives."""

    def __init__(self, data: dict[str, Any] | None) -> None:
        self.data = data
        self.aggregate_data = StorageSnapshot(data)
        self.pools = self.aggregate_data.pools
        self._pools: dict[str, dict[str, Any]] = {}
        self._drives: dict[str, dict[str, dict[str, Any]]] = {}
        for index, pool in enumerate(self.pools):
            self._pools.setdefault(_pool_key(pool, index), pool)
        self.cache_drives = {
            key: drive for drive in _cache_drives(data)
            if (key := _cache_drive_key(drive)) is not None
        }

    def pool(self, key: str) -> dict[str, Any] | None:
        """Preserve canonical and legacy pool lookup behavior."""
        if key in self._pools:
            return self._pools[key]
        return _pool_from_key(None, key, pools=self.pools)[0]

    def drive(self, pool_key: str, key: str) -> dict[str, Any] | None:
        """Prefer exact IDs, then legacy positions and normalized suffixes."""
        pool = self.pool(pool_key)
        if pool is None:
            return None
        if pool_key not in self._drives:
            indexed: dict[str, dict[str, Any]] = {}
            for index, drive in enumerate(self.drives(pool)):
                indexed.setdefault(f"{pool_key}_{_drive_key(drive, index)}", drive)
            self._drives[pool_key] = indexed
        members = self._drives[pool_key]
        if key in members:
            return members[key]

        position = _legacy_drive_index(key)
        if position is not None and position < len(self.drives(pool)):
            return self.drives(pool)[position]
        prefix = f"{pool_key}_"
        suffix = normalized_token(key.removeprefix(prefix))
        if suffix:
            for full_key, member in members.items():
                if normalized_token(full_key.removeprefix(prefix)) == suffix:
                    return member
        return None

    def drives(self, pool: dict[str, Any]) -> list[dict[str, Any]]:
        """Normalize each pool's drives only once within this view."""
        return _pool_drives(pool)


def storage_view(coordinator: object) -> StorageView:
    """Return an owner-local cache, never a global payload cache."""
    data = getattr(coordinator, "data", None)
    view = getattr(coordinator, "_storage_view", None)
    if not isinstance(view, StorageView) or view.data is not data:
        view = StorageView(data)
        setattr(coordinator, "_storage_view", view)
    return view
