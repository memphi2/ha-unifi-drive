# Repository Instructions

## Release Reviews

- No PR is required. Validate minimum and latest HA, coverage, HACS, Hassfest,
  typing, repository checks, public surfaces and installation ZIP before release.
  Verify the published tag, notes and ZIP against the reviewed commit.
- Require completed Code Review of the final commit; resolve actionable findings.
- Allow automatic reviews to finish without duplicate manual requests.
- New commits require fresh Code Review; record the SHA and evidence in the release handoff.
- Separate Security Review and full-report access are optional, not release gates.
  Do not request these as a release prerequisite or block publication on access
  to them. This applies to future releases too unless the owner changes the policy.
- Keep CodeQL, Bandit, privacy audits and required CI checks enabled.
- Preserve branch protections and require owner approval before publication.
