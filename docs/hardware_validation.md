# Device Compatibility And Hardware Reports

Check your model and software versions below. An unverified device may work, but its features have not been confirmed.

## Status Meanings

| Status | Meaning |
| --- | --- |
| `tested` | reproduced on real hardware with Home Assistant; limited to the recorded scope |
| `community_confirmed` | reported working by a user with device/software versions; not reproduced on the maintainer's hardware |
| `unverified` | no direct evidence for this integration and model yet |

## Tested Models And Firmware

| Device scope | UniFi OS firmware | Feature scope | Status | Coverage notes |
| --- | --- | --- | --- | --- |
| UNAS2 | 5.1.8 | integration lifecycle | tested | setup/reload/reconfigure/reauth, offline/WOL recovery, diagnostics privacy |
| UNAS2 | 5.1.10 | integration lifecycle and optional controls | tested | update-entity flow, post-update recovery, diagnostics, optional feature checks |
| UNAS2 | 5.1.19, Drive 4.3.6 | throughput | tested | read/write throughput confirmed |
| UNAS2 | 6.0.20, Drive 4.6.8 | monitoring and OS update | tested | pool and drive readings, throughput, fan mode, shared-drive snapshot inventory and update to 6.1.12 from Home Assistant |
| UNAS2 | 6.1.12, Drive 4.6.8 | recovery and monitoring | tested | automatic reconnection after the OS update, device firmware, pool and drive readings, throughput, fan mode and shared-drive snapshot inventory |
| UNAS2 | 6.1.12, Drive 4.7.13 | Drive update and monitoring | tested | Drive update from Home Assistant, automatic reconnection, throughput, fan mode and shared-drive snapshot inventory |
| UNAS2 | 6.1.13, Drive 4.7.13 | OS update and recovery | tested | download percentage and installation status during the update from 6.1.12, automatic reconnection, pool and drive readings, throughput, fan mode and shared-drive snapshot inventory |
| UNAS4 | 5.1.16, Drive 4.3.6 | throughput | community_confirmed | throughput sensors were reported stuck at zero on 0.8.2 while the device UI showed SMB traffic; the 0.8.4 network I/O fallback was confirmed to restore read/write throughput |
| UNAS Pro | not recorded | general compatibility | unverified | no user report yet |
| UNAS Pro4 | not recorded | general compatibility, multiple pools and SSD cache where present | unverified | no user report yet |
| UNAS Pro8 | not recorded | general compatibility, multiple pools and SSD cache where present | unverified | no user report yet |
| Other UniFi Drive / UNAS models | not recorded | general compatibility | unverified | depends on actual endpoint shapes and permissions |

Optional controls are experimental. A confirmed reading does not establish
that every control works with the same firmware or account.

On the tested UniFi OS 6.x combinations, the NAS returned HTTP 404 for
backup tasks and My Drive snapshot inventory. Shared-drive inventory worked.
An unavailable inventory does not mean that no snapshots exist.

## Report Your Hardware

Reports from UNAS Pro, Pro4 and Pro8 owners are especially helpful. Working
setups are as useful as failures. Report only what you observed with
**memphi2/ha-unifi-drive**.

Use the [hardware compatibility form](https://github.com/memphi2/ha-unifi-drive/issues/new?template=hardware_report.yml).
Record:

- Exact model, Home Assistant and integration versions, UniFi OS and Drive versions.
- Authentication method and account permission role, never the username or key.
- Number of populated data bays, HDD/SSD types, pool count and disks per pool.
- Number of cache SSDs and NVMe/SATA type, if known. Do not list serials or IDs.
- Observed results, observation date and anything not tested.

For example: `8 data HDDs, 2 pools of 4 disks, 2 NVMe cache SSDs`. This describes
a layout, not a confirmed hardware/firmware combination.

## Read-Only Checks

Use an already configured integration where possible. Keep experimental controls
disabled and leave normal workloads running; no special stress test is required.

| Check | What to compare |
| --- | --- |
| Device details | Model and OS/Drive versions agree with the device UI. |
| Pools | Each pool appears once; capacity, usage and health match the UI. Compare capacity using the same units. |
| Data disks | Every populated data bay belongs to the correct pool. Empty bays and spares must not appear as another pool's members. |
| Cache | Cache SSDs are distinct from data disks, including when bay/slot numbers overlap. Only metrics the device reports should appear. |
| SMART | Temporarily enable only the diagnostics needed for comparison. Missing or unsupported fields must not be invented as zero. Disable unneeded entities afterwards to avoid extra Recorder history. |
| Throughput | Compare during an existing transfer, allowing for polling/averaging differences. No transfer is needed if you mark this untested. |
| Stable inventory | Observe several polls. Pool/drive counts and entity IDs should not multiply. |
| Diagnostics | Export diagnostics and inspect them locally before sharing. The file should contain support summaries, not raw device data. |

An integration reload is optional and may briefly interrupt monitoring. Record
whether entities retain their IDs and readings return afterwards. Offline/WOL,
HA restart, firmware updates and all write controls are separate, owner-approved
tests, not prerequisites for a hardware report. Do not remove disks, alter RAID,
delete snapshots or shut down a production NAS for this checklist.

## Privacy

Download diagnostics through `Settings` -> `Devices & services` -> the integration
entry's menu -> `Download diagnostics`. Review the attachment and every pasted
line for private data before submitting. Do not publish raw API responses,
device exports, debug dumps or unredacted screenshots.

Diagnostics deliberately omit payload values and model/firmware details, so
provide the versions separately in the form. They help identify endpoint shape
and capability gaps but cannot reproduce an exact device response by themselves.
