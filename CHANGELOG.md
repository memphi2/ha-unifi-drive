# Changelog

## v1.0.0 - UniFi Drive / UNAS

- Requires Home Assistant 2026.6.0 or newer.
- Monitor pool health, capacity, drive temperatures and throughput locally.
- Reuse pool and drive lookups and throughput readings within each poll.
- See UniFi OS and Drive update progress in Home Assistant when the NAS
  reports it. The download and installation phases can show different details.
- Use Wake-on-LAN with an intentionally powered-off NAS. Check Device online
  before using cached readings in automations.
- Diagnostics now omit unknown settings, identifiers in unexpected fields and
  unrecognized snapshot error text.
- Optional fan, snapshot, backup and system controls remain experimental.
- Tested on UNAS2 through UniFi OS 6.1.13 with Drive 4.7.13. On the tested
  6.x combinations, shared-drive snapshot inventory worked, but backup tasks
  and My Drive inventory were unavailable. See the [compatibility matrix](docs/hardware_validation.md).

Existing `unifi_unas` installations keep their configuration. For versions before
0.8.0, follow the [reinstallation guide](docs/installation.md#upgrading-from-before-080).
