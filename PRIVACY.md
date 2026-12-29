# Your data in UniFi Drive / UNAS

## What leaves your network?

Home Assistant connects directly to your NAS for monitoring and control.
The integration does not send telemetry to the project. Discovery and
Wake-on-LAN send packets on your local network. The NAS's own online services,
software downloads and any remote access you set up are separate.

Use a trusted network and a dedicated local account with only the permissions
you need. HTTP does not encrypt credentials. Prefer HTTPS with certificate
verification enabled. With verification off, the connection is encrypted but
Home Assistant cannot verify the identity of the NAS.

## What stays in Home Assistant?

- Setup stores the device address, login credentials or API key and your
  options. Discovery can retain host aliases, network identifiers and timestamps.
- Device and entity details can reveal drive identifiers, storage use,
  backup tasks, share names and snapshot targets to people with access.
- Recorder may keep readings and attributes. Excluding preview lists from
  history does not hide them from live entity states. See [history settings](docs/recorder.md).
- Backups may contain credentials, identifiers and history. Protect them.

[Removing the integration](docs/installation.md#removal) does not purge
existing backups or history. Revoke unused keys and accounts on the NAS.

## Asking for help

Diagnostics summarize capabilities, runtime health and discovery. Sharing is
optional. Check the file before posting it publicly. Remove private names,
addresses and identifiers from screenshots and logs. Never post credentials,
cookies, raw API responses, Home Assistant storage files or backups.
