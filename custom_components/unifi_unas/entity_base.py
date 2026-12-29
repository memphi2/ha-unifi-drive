"""Shared entity helpers for UniFi Drive platforms."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import UnifiUnasCoordinator
from .device import build_device_info
from .runtime import UnifiDriveConfigEntry
from .storage_view import storage_view

if TYPE_CHECKING:
    from homeassistant.helpers.entity import EntityDescription


class UnifiUnasDeviceInfoMixin:
    """Mixin for entities that expose the dynamic UniFi Drive device."""

    coordinator: UnifiUnasCoordinator
    _entry: UnifiDriveConfigEntry
    _device_identifier: str

    def _set_device_context(self, entry: UnifiDriveConfigEntry) -> None:
        """Store config-entry context for device info and unique IDs."""
        self._entry = entry
        self._device_identifier = entry.unique_id or entry.entry_id

    @property
    def device_info(self) -> DeviceInfo:
        """Build dynamic device info from the latest coordinator payload."""
        return build_device_info(
            self.coordinator,
            self._entry,
            self._device_identifier,
        )


class UnifiUnasStorageEntity(
    UnifiUnasDeviceInfoMixin,
    CoordinatorEntity[UnifiUnasCoordinator],  # type: ignore[misc]
):
    """Shared device context for storage sensors and binary sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: UnifiUnasCoordinator,
        entry: UnifiDriveConfigEntry,
        description: EntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self._set_device_context(entry)
        self.entity_description = description
        self._attr_unique_id = f"{self._device_identifier}_{description.key}"


class UnifiUnasPoolEntity(UnifiUnasStorageEntity):
    """Storage entity available only while its pool is present."""

    def __init__(
        self,
        coordinator: UnifiUnasCoordinator,
        entry: UnifiDriveConfigEntry,
        description: EntityDescription,
        pool_key: str,
        pool_name: str,
    ) -> None:
        super().__init__(coordinator, entry, description)
        self._pool_key = pool_key
        self._pool_name = pool_name
        self._attr_translation_placeholders = {"pool_name": pool_name}
        self._attr_unique_id = f"{self._device_identifier}_{pool_key}_{description.key}"

    @property
    def available(self) -> bool:
        """Return if the pool still exists."""
        return bool(super().available) and self._pool() is not None

    def _pool(self) -> dict[str, Any] | None:
        """Return the currently matching pool by key."""
        return storage_view(self.coordinator).pool(self._pool_key)
