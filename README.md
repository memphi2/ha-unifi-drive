# Home Assistant integration for UniFi Drive / UNAS (Unofficial)

[![GitHub Release](https://img.shields.io/github/v/release/memphi2/ha-unifi-drive?display_name=tag&sort=semver&label=release)](https://github.com/memphi2/ha-unifi-drive/releases/latest)
[![Marketplace](https://img.shields.io/badge/Home_Assistant-Marketplace-41BDF5?style=flat-square)](https://contributors.home-assistant.io/marketplace/)
[![License MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Monitor your UniFi Drive / UNAS storage in Home Assistant and automate the local
actions you choose to enable. The integration connects directly to your NAS;
normal operation does not use UniFi cloud services.

<p align="center">
  <img src="docs/images/drive-storage-card.png" alt="Example UniFi Drive storage dashboard" width="420">
</p>

## Features and options

| Feature | What you can do |
| --- | --- |
| Storage | Track pool health, capacity, disk temperatures and read/write throughput. |
| System | Monitor uptime, firmware and online status. |
| Discovery | Find a NAS via local UniFi discovery or mDNS, or enter its address manually. |
| Wake-on-LAN | Start a powered-off NAS from Home Assistant. |
| Snapshots | Check inventory and, where supported, create snapshots or adjust retention and schedules. |
| Other controls | Set the fan mode, run backup tasks, install updates, restart or shut down the NAS. |

Under **Settings > Devices & services > UniFi Drive / UNAS > Configure**, choose
the polling interval, enable fan or snapshot entities, set up Wake-on-LAN or
temporarily enable discovery diagnostics. Other controls can be disabled
individually in the entity list.

**Controls are experimental** and depend on firmware and permissions.
Lowering snapshot retention may expire older snapshots. Delete and restore
are not offered.

**Compatibility:** UNAS2 has been tested on hardware. UNAS4 users have
confirmed throughput readings. UNAS Pro, Pro4 and Pro8 are unverified;
non-UniFi NAS devices are unsupported. See [tested firmware and hardware
reports](docs/hardware_validation.md).

## Install and connect

Requires Home Assistant `2026.6.0` or newer and local network access to the NAS.

[![Open your Home Assistant instance and open this repository in the Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=memphi2&repository=ha-unifi-drive&category=integration)

1. Find **UniFi Drive / UNAS** by **memphi2** in **Settings > Marketplace**
   (Home Assistant `2026.11+`) or **HACS** on older versions. No custom
   repository is needed. Install it and follow any restart request.
2. Go to **Settings > Devices & services > Add integration**. Select
   **UniFi Drive / UNAS** and choose a discovered NAS or enter its host and
   port manually. Prefer HTTPS with certificate verification.
3. Use a dedicated local account or a supported API key.

See [installation and setup](docs/installation.md) for manual installation,
connection settings and options.

## Updates and removal

Back up Home Assistant and check the [release notes](https://github.com/memphi2/ha-unifi-drive/releases).
**Upgrading from a version older than 0.8.0?** Follow the [removal and reinstall
steps](docs/installation.md#upgrading-from-before-080). For `0.8.0+`, keep
existing entries, including when moving from HACS to Marketplace.

To remove the integration, delete its entries under **Devices & services**.
Uninstall the code separately through Marketplace or HACS, or follow the
[manual removal guide](docs/installation.md#removal). This does not delete
NAS data or revoke credentials.

## Monitoring and controls

- The minimum polling interval is 30 seconds. After two consecutive connection
  failures, readings can remain visible offline. Check **Device online**
  before using them in automations.
- A powered-off NAS does not trigger a repair just for being offline.
  Wake-on-LAN remains available when configured. See the [automation
  examples](docs/examples.md) for starting the NAS before a backup.
- See [entities and actions](docs/entities.md) for available controls and
  `unifi_unas` services. With multiple NAS devices, specify `entry_id`.

## Help and privacy

If discovery fails across VLANs, add the host manually. Use **Reconfigure**
for address changes and reauthenticate for changed credentials. Check
[known limitations](docs/known_limitations.md) and [troubleshooting](docs/troubleshooting.md)
before [reporting an issue](https://github.com/memphi2/ha-unifi-drive/issues).

Review [privacy and diagnostics](PRIVACY.md) before sharing attachments.
Never post credentials or raw API responses. Snapshot names and previews
remain visible in live attributes even when excluded from [Recorder history](docs/recorder.md).

## Legal Notes

This is an unofficial community integration. It does not claim affiliation,
sponsorship or endorsement by Ubiquiti Inc., Home Assistant or HACS. Product names
are used only as descriptive compatibility references.

Ubiquiti and UniFi product names and marks belong to Ubiquiti Inc.; other marks
belong to their respective owners.

The repository does not include official Ubiquiti logos or proprietary Ubiquiti
source code. See the [legal and asset policy](docs/legal.md).

Licensed under the [MIT License](LICENSE).
