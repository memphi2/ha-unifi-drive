# v0.9.0 Stable Release Checklist

Promote the existing beta functionality with the DeviceInfo test correction and
rolling latest-stable HA validation. No runtime rewrite, new client dependency,
destructive snapshot action or config-entry migration is included.

## Candidate Gates

- [ ] Manifest, changelog and release notes agree on `0.9.0`.
- [ ] Minimum and latest-stable HA jobs pass the full suite without skips, with
  matching helpers, consistent dependencies and at least 95% coverage.
- [ ] Repository checks, Ruff, both Mypy gates, Bandit, compileall, whitespace,
  HACS and Hassfest pass on the final PR head.
- [ ] Public GitHub surface audit and installation ZIP privacy/layout checks pass.
- [ ] Code Review completes on the final head; actionable findings are resolved.
- [ ] Record the final SHA, CI and review evidence in the PR. A separate Security
  Report is not required. Preserve branch protections, including the renamed
  latest-stable HA required check.

## Publication

1. After owner approval and completed gates, merge the reviewed tree into main.
2. Verify main matches the reviewed tree and tag its commit `v0.9.0`.
3. Let the Release workflow rerun validation and publish the stable release with
   exactly one installation asset, `unifi_unas.zip`.
4. Run `python scripts/release_check.py --ref v0.9.0 --published` to independently
   verify the tag, release notes and downloaded ZIP against the reviewed source.
5. Confirm GitHub marks `v0.9.0` latest and not a prerelease.

## Evidence Boundaries

December validation is against `2026.12.0b6`, not a later stable release.
Automated HA/HTTP/SQLite tests do not establish new live NAS, Pro-model or
Marketplace lifecycle compatibility. Cached offline readings, Wake-on-LAN and
the experimental status of local controls are preserved. Versions before
`0.8.0` still require the removal/reinstallation procedure in the release notes.
