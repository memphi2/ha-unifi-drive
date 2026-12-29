"""Throughput extraction helper functions."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
import re
from typing import Any

from .storage_common import _first_number, _text
from .storage_pools import StorageSnapshot
from .system_metadata import normalized_token as _normalized_token

THROUGHPUT_DISK_LIST_KEYS = ("disks", "drives", "hdds")
THROUGHPUT_CONTAINER_KEYS = ("storage", "storageInfo", "storage_info", "data", "result")


_DISK_KEYS = {
    "read": ("readKBPS", "read_kbps", "readKBs", "read_kbs"),
    "write": ("writeKBPS", "write_kbps", "writeKBs", "write_kbs"),
}
_UNIT_HINTS = {
    "B/s": 1 / 1_000_000,
    "KB/s": 1 / 1000,
    "KiB/s": 1024 / 1_000_000,
    "MB/s": 1.0,
    "MiB/s": 1024**2 / 1_000_000,
    "GB/s": 1000.0,
    "GiB/s": 1024**3 / 1_000_000,
}


@dataclass(slots=True)
class _Throughput:
    """Track combined and isolated values in payload order."""

    hints: tuple[str, ...]
    selected: float | None = None
    storage: float | None = None
    network: float | None = None

    @property
    def source(self) -> str:
        """Attribute rounded values conservatively when both sources report I/O."""
        if self.selected is None:
            return "none"
        if self.network and self.selected == self.network and not self.storage:
            return "network_io"
        return "storage"


def _read_throughput_mb_s(data: dict[str, Any]) -> float | None:
    """Return read throughput in MB/s."""
    return _throughput_values(data)["read"].selected


def _write_throughput_mb_s(data: dict[str, Any]) -> float | None:
    """Return write throughput in MB/s."""
    return _throughput_values(data)["write"].selected


def _throughput_values(data: dict[str, Any]) -> dict[str, _Throughput]:
    """Share one scan across both sensors and diagnostics for this refresh."""
    if isinstance(data, StorageSnapshot) and data.throughput is not None:
        return data.throughput
    results = {name: _Throughput(_throughput_key_hints(name)) for name in _DISK_KEYS}
    for key, child in data.items():
        for norm, value in _throughput_fields(key, child):
            for result in results.values():
                if not any(hint in norm for hint in result.hints):
                    continue
                parsed = _parse_throughput_value(value, key_norm=norm)
                if parsed is None:
                    continue
                result.selected = _prefer_non_zero_throughput(result.selected, parsed)
                if key != "_network_io":
                    result.storage = _prefer_non_zero_throughput(result.storage, parsed)
                elif isinstance(child, dict):
                    result.network = _prefer_non_zero_throughput(result.network, parsed)

    disk_lists = None
    for direction, result in results.items():
        # Disk lists are storage-only fallbacks, applied before rounding.
        if not result.storage:
            if disk_lists is None:
                disk_lists = _throughput_disk_lists(data)
            disks = _throughput_from_disks_mb_s(disk_lists, direction)
            result.storage = _prefer_non_zero_throughput(result.storage, disks)
            result.selected = _prefer_non_zero_throughput(result.selected, disks)
        result.selected = _rounded(result.selected)
        result.storage = _rounded(result.storage)
        result.network = _rounded(result.network)
    if isinstance(data, StorageSnapshot):
        data.throughput = results
    return results


def _rounded(value: float | None) -> float | None:
    return round(value, 2) if value is not None else None


def _throughput_fields(key: object, value: Any) -> Iterator[tuple[str, Any]]:
    """Yield normalized fields depth-first, excluding aggregate-only disk lists."""
    norm = _normalized_token(str(key))
    yield norm, value
    if norm in {"disks", "drives"} and isinstance(value, list):
        return
    if isinstance(value, (dict, list)):
        yield from _nested_fields(value)


def _nested_fields(value: Any) -> Iterator[tuple[str, Any]]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield from _throughput_fields(key, child)
    elif isinstance(value, list):
        for item in value:
            yield from _nested_fields(item)


def _prefer_non_zero_throughput(
    first: float | None, candidate: float | None
) -> float | None:
    """Keep the first non-zero value, or the first idle reading."""
    if first is None or (first == 0 and candidate):
        return candidate
    return first


def _throughput_key_hints(direction: str) -> tuple[str, ...]:
    """Return normalized key hints for throughput extraction."""
    if direction == "read":
        return (
            "readthroughput",
            "readspeed",
            "readrate",
            "readbandwidth",
            "readmbps",
            "readmibs",
            "readkbps",
            "rxspeed",
            "rxrate",
            "rxthroughput",
            "networkread",
            "transmitkbps",
        )
    return (
        "writethroughput",
        "writespeed",
        "writerate",
        "writebandwidth",
        "writembps",
        "writemibs",
        "writekbps",
        "txspeed",
        "txrate",
        "txthroughput",
        "networkwrite",
        "receivekbps",
    )


def _parse_throughput_value(
    value: Any,
    *,
    key_norm: str = "",
) -> float | None:
    """Parse numeric or structured throughput value and return MB/s."""
    if isinstance(value, (int, float)):
        return _parse_throughput_numeric(float(value), key_norm=key_norm)
    if isinstance(value, str):
        return _parse_throughput_string(value, key_norm=key_norm)
    if isinstance(value, dict):
        return _parse_throughput_dict(value)
    return None


def _parse_throughput_numeric(value: float, *, key_norm: str = "") -> float:
    """Parse scalar throughput values with optional kB/s hint."""
    if "kbps" in key_norm:
        return value / 1000
    return value


def _parse_throughput_string(
    text: str,
    *,
    key_norm: str,
) -> float | None:
    """Parse string throughput values in the form '<number> <unit>'."""
    stripped = text.strip()
    # Examples: "31.48 MB/s", "1200 KB/s"
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*([A-Za-z/]+)?$", stripped)
    if not match:
        return None

    amount = float(match.group(1))
    unit_token = match.group(2)
    if unit_token is None:
        return _parse_throughput_numeric(amount, key_norm=key_norm)

    unit = unit_token.replace(" ", "")
    factor = _UNIT_HINTS.get(unit)
    if factor is None:
        return amount
    return amount * factor


def _parse_throughput_dict(value: dict[str, Any]) -> float | None:
    """Parse throughput dictionaries with amount + unit fields."""
    amount = _first_number(value, ("value", "rate", "speed", "throughput"))
    if amount is None:
        return None

    unit_text = (
        _text(value.get("unit"))
        or _text(value.get("units"))
        or "MB/s"
    ).replace(" ", "")
    factor = _UNIT_HINTS.get(unit_text)
    if factor is None:
        return amount
    return amount * factor


def _throughput_from_disks_mb_s(
    disk_lists: list[list[dict[str, Any]]], direction: str
) -> float | None:
    """Aggregate the first disk list with metrics for this direction."""
    keys = _DISK_KEYS[direction]
    for disks in disk_lists:
        result = _throughput_from_disk_list(disks, keys=keys)
        if result is not None:
            return result
    return None


def _throughput_disk_lists(data: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """Return candidate disk lists ordered from direct to nested payloads."""
    disk_lists: list[list[dict[str, Any]]] = []
    for key in THROUGHPUT_DISK_LIST_KEYS:
        value = data.get(key)
        if isinstance(value, list):
            disks = [item for item in value if isinstance(item, dict)]
            if disks:
                disk_lists.append(disks)

    for key in THROUGHPUT_CONTAINER_KEYS:
        value = data.get(key)
        if isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    disk_lists.extend(_throughput_disk_lists(item))
        elif isinstance(value, dict):
            disk_lists.extend(_throughput_disk_lists(value))
    return disk_lists


def _throughput_from_disk_list(
    disks: list[dict[str, Any]],
    *,
    keys: tuple[str, ...],
) -> float | None:
    """Aggregate throughput from one disk list if it has per-disk fields."""
    values_mb_s: list[float] = []
    for disk in disks:
        for key in keys:
            value = disk.get(key)
            if value is None:
                continue
            try:
                # KB/s -> MB/s
                values_mb_s.append(float(value) / 1000)
                break
            except (TypeError, ValueError):
                continue

    if not values_mb_s:
        return None
    return sum(values_mb_s)
