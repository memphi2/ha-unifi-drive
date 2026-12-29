# Troubleshooting

## Installation Or Update Not Visible

- Use Marketplace on Home Assistant `2026.11+`, HACS on older HA versions.
- Search the shared catalog for `UniFi Drive / UNAS`; a custom repository is not needed.
- Check the release's minimum HA version and allow time for catalog refreshes.
- Follow any restart request after replacing loaded integration code.
- Keep working config entries. See [installation and recovery](installation.md)
  for manual layouts and the separate pre-`0.8.0` upgrade procedure.

## Device Cannot Be Reached

- Verify host/IP, port, SSL and certificate settings.
- Confirm Home Assistant host can reach the UNAS host on the local network.
- A redirected API/login request is rejected to protect credentials. Configure
  the final console address, correct port and SSL setting rather than a redirecting proxy.

## Discovery

- If the NAS does not appear, enter its address manually. mDNS may not cross
  VLANs, and missing MAC addresses or conflicting aliases can prevent matching.

- Check diagnostics discovery health fields (confidence/conflicts/source).
- In mixed VLAN or multi-interface environments, manual confirmation can still
  be expected by design.

## Authentication Fails

- Validate local account credentials or API key validity.
- Use the reauthentication prompt for changed credentials, or Reconfigure for
  connection changes. Do not add a second entry for the same device.

## Missing Storage Readings

Some firmware omits device details, RAID status or SSD health. A missing
reading does not mean zero. Check the [compatibility table](hardware_validation.md)
and enable only the [drive diagnostics](entities.md#optional-drive-diagnostics)
you need to avoid extra history.

## Monitoring Works But Controls Fail

- Controls are experimental. Firmware may not support a particular action
  even when monitoring works.
- Verify account/API key privileges for fan/update/snapshot/backup actions.

## Sharing Diagnostics

Open the integration entry's menu under **Settings > Devices & services** and
select **Download diagnostics**. The export summarizes runtime, discovery and
capabilities. Credentials, local addresses, device identifiers and snapshot
or share names are redacted or reduced to presence flags. Review the file
before sharing it and follow the [privacy guidance](../PRIVACY.md).

## Response Exceeds The Safety Limit

- Responses above 8 MiB are rejected, including chunked or compressed bodies.
  Check device load and whether a proxy or unexpected endpoint is returning an
  unusually large page or inventory.
- Report the integration, HA and firmware versions with redacted diagnostics;
  do not attach raw API responses or credentials.
- After an action fails, check its actual state on the NAS before retrying. A
  rejected response does not prove that the NAS did not execute the action.

## Snapshot Targets Missing Or Unavailable

- Enable snapshot controls in options/reconfigure.
- Verify snapshot endpoint permissions for the configured identity.
- Use inventory status attributes to distinguish unsupported vs. permission
  failures.
- Failed reads retain the last known targets and make snapshot entities
  unavailable. A missing-target repair requires successful reads without that target.
- Slow optional polling is bounded; check console load before reducing the poll interval.

Previously seen targets stay registered for automations and repairs. New target
IDs grow the registry; repeated polls of the same targets should not.

The integration does not offer snapshot deletion or restore. Lowering retention
can still cause the NAS to expire older snapshots. Review the limit first.

## Device Powered Off

- Powering off the NAS does not by itself trigger a repair.
- Use Wake-on-LAN when configured to recover normal monitoring.
  It uses IPv4 UDP broadcast. Across VLANs your network may need to support
  directed broadcasts.
- Monitoring sensors retain cached values. Check Device online/System status;
  do not treat cached temperatures, throughput or capacity as live measurements.
