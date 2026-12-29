# Recorder And Database Growth

UNAS keeps live data available independently of Recorder history. The integration
does not impose a database size limit or change your global Recorder settings.

## Snapshot History

Snapshot preview lists, IDs, names and descriptions remain visible in current
entity attributes but are excluded from Recorder history. Counts and timestamps
remain recordable. Large previews therefore do not duplicate their full contents
in the database on each change.
Snapshot controls also exclude duplicate total/locked counts from recorded
attributes; the inventory sensor retains count history. Live attribute changes
can still generate Recorder state rows even when the recorded attributes are
unchanged. Exclude individual control entities in your Recorder configuration
if you do not need their history.

## History Profiles

- Full: keep the default enabled sensors recorded.
- Reduced detail: exclude read/write throughput and other high-frequency detail
  sensors whose history you do not need. Capacity and storage-health history
  remain useful even when throughput graphs are omitted.

Merge exclusions into your existing `recorder` configuration, not a second block.
Use the actual entity IDs from your installation. These are examples for the
default English device name:

```yaml
recorder:
  exclude:
    entities:
      - sensor.unas_read_throughput
      - sensor.unas_write_throughput
```

Excluded entities remain usable live but stop creating new history/statistics.
Existing history is not removed by adding an exclusion. Disabling an entity is
different: it removes its live state as well.
