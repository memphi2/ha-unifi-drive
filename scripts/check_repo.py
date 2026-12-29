#!/usr/bin/env python3
"""Repository checks for HA/HACS compatibility and baseline quality."""

from __future__ import annotations

import configparser
import hashlib
import json
import re
# This script only uses fixed argv lists.
import subprocess  # nosec B404
import shutil
import sys
from pathlib import Path
from string import Formatter
from typing import Any

import yaml

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from repo_hygiene import (  # noqa: E402
    FORBIDDEN_MARKERS_ENV as FORBIDDEN_MARKERS_ENV,
    _tracked_file_hygiene_issues,
    fail,
    ok,
)
from release_version import validate_version  # noqa: E402


ROOT = Path(__file__).resolve().parents[1]
INTEGRATION_DIR = ROOT / "custom_components" / "unifi_unas"
MANIFEST_PATH = INTEGRATION_DIR / "manifest.json"
HACS_PATH = ROOT / "hacs.json"
README_PATH = ROOT / "README.md"
CHANGELOG_PATH = ROOT / "CHANGELOG.md"
RELEASE_NOTES_DIR = ROOT / ".github" / "release-notes"
LICENSE_PATH = ROOT / "LICENSE"
LEGAL_PATH = ROOT / "docs" / "legal.md"
INSTALLATION_PATH = ROOT / "docs" / "installation.md"
STRINGS_PATH = INTEGRATION_DIR / "strings.json"
ICONS_PATH = INTEGRATION_DIR / "icons.json"
TRANSLATION_DIR = INTEGRATION_DIR / "translations"
QUALITY_SCALE_PATH = INTEGRATION_DIR / "quality_scale.yaml"
CONFIG_FLOW_PATH = INTEGRATION_DIR / "config_flow.py"
PY_TYPED_PATH = INTEGRATION_DIR / "py.typed"
COVERAGE_PATH = ROOT / ".coveragerc"
MYPY_PATH = ROOT / "mypy.ini"
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
VALIDATE_WORKFLOW_PATH = WORKFLOWS_DIR / "validate.yml"
RELEASE_WORKFLOW_PATH = WORKFLOWS_DIR / "release.yml"
RELEASE_ZIP_CHECK_PATH = ROOT / "scripts" / "check_release_zip.py"
GITHUB_SURFACE_AUDIT_PATH = ROOT / "scripts" / "audit_github_public_surfaces.py"
CI_TOOL_REQUIREMENTS_PATH = ROOT / "requirements" / "ci" / "requirements.txt"

QUALITY_RULES_BY_TIER = {
    "bronze": (
        "action-setup",
        "appropriate-polling",
        "brands",
        "common-modules",
        "config-flow-test-coverage",
        "config-flow",
        "dependency-transparency",
        "docs-actions",
        "docs-conditions",
        "docs-triggers",
        "docs-high-level-description",
        "docs-installation-instructions",
        "docs-removal-instructions",
        "entity-event-setup",
        "entity-unique-id",
        "has-entity-name",
        "runtime-data",
        "test-before-configure",
        "test-before-setup",
        "unique-config-entry",
    ),
    "silver": (
        "action-exceptions",
        "config-entry-unloading",
        "docs-configuration-parameters",
        "docs-installation-parameters",
        "entity-unavailable",
        "integration-owner",
        "log-when-unavailable",
        "parallel-updates",
        "reauthentication-flow",
        "test-coverage",
    ),
    "gold": (
        "devices",
        "diagnostics",
        "discovery-update-info",
        "discovery",
        "docs-data-update",
        "docs-examples",
        "docs-known-limitations",
        "docs-supported-devices",
        "docs-supported-functions",
        "docs-troubleshooting",
        "docs-use-cases",
        "dynamic-devices",
        "entity-category",
        "entity-device-class",
        "entity-disabled-by-default",
        "entity-translations",
        "exception-translations",
        "icon-translations",
        "reconfiguration-flow",
        "repair-issues",
        "stale-devices",
    ),
    "platinum": (
        "async-dependency",
        "inject-websession",
        "strict-typing",
    ),
}
BRONZE_QUALITY_RULES = QUALITY_RULES_BY_TIER["bronze"]
QUALITY_RULE_STATUSES = {"done", "todo", "exempt"}
PLATFORM_PARALLEL_UPDATES = {
    "binary_sensor.py": 0,
    "button.py": 1,
    "number.py": 1,
    "select.py": 1,
    "sensor.py": 0,
    "switch.py": 1,
    "time.py": 1,
    "update.py": 1,
}
TYPED_CONFIG_ENTRY_FILES = (
    "__init__.py",
    "binary_sensor.py",
    "button.py",
    "coordinator.py",
    "device.py",
    "diagnostics.py",
    "sensor.py",
    "entity_base.py",
    "entry_reload.py",
    "number.py",
    "runtime.py",
    "select.py",
    "services.py",
    "snapshot_entities.py",
    "snapshot_repairs.py",
    "switch.py",
    "time.py",
    "update.py",
)
DEPRECATED_NODE20_WORKFLOW_ACTIONS = {
    "actions/checkout@v4": "actions/checkout@v6",
    "actions/setup-python@v5": "actions/setup-python@v6",
    "actions/upload-artifact@v4": "actions/upload-artifact@v7",
    "softprops/action-gh-release@v2": "softprops/action-gh-release@v3",
}
WORKFLOW_ACTION_SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
# A SHA pin carries its release in a trailing comment. The deprecation table
# is matched against that comment, so an absent or malformed one would let a
# deprecated action through unseen -- it is required, not decorative.
WORKFLOW_ACTION_VERSION_PATTERN = re.compile(r"^(?:v\d+(?:\.\d+)*|main|master)$")
WORKFLOW_ACTION_MAJOR_PATTERN = re.compile(r"^(v\d+)")
# Any spelling GitHub honours for a "uses" key: block style, a quoted key, extra
# space before the colon, or a flow mapping where uses is not the first entry.
WORKFLOW_UNPINNABLE_USES_PREFIXES = ("./", "../", ".\\", "docker://")
CONFIG_FLOW_RELOAD_METHOD_PATTERNS = {
    "async_schedule_reload": re.compile(r"\.async_schedule_reload\("),
    "async_reload": re.compile(r"\.async_reload\("),
    "async_update_reload_and_abort": re.compile(r"\basync_update_reload_and_abort\("),
}
DEPRECATED_HOMEASSISTANT_API_PATTERNS = {
    "RestoreStateData.last_states": re.compile(r"\.last_states\b"),
    "DeviceEntry.primary_config_entry": re.compile(r"\bprimary_config_entry\b"),
    "DeviceEntry.config_entries_subentries": re.compile(
        r"\bconfig_entries_subentries\b"
    ),
    "DeviceEntry.config_entries": re.compile(
        r"\b(?:device|device_entry)\.config_entries\b"
    ),
}

README_LEGAL_MARKERS = (
    "](docs/legal.md)",
    "unofficial community integration",
    "does not claim affiliation",
    "Ubiquiti Inc.",
    "does not include official Ubiquiti logos",
    "proprietary Ubiquiti source code",
)
LEGAL_DOC_MARKERS = (
    "unofficial community project",
    "no affiliation",
    "descriptive compatibility references",
    "official Ubiquiti logos",
    "proprietary Ubiquiti source code",
    "observed interoperability behavior only",
)
INSTALLATION_DOC_MARKERS = (
    "Marketplace",
    "HACS",
    "0.8.0",
    "/config/custom_components/unifi_drive/",
    "/config/custom_components/unifi_unas/",
)

MOJIBAKE_MARKERS = ("\u00c3", "\u00c2", "\u00e2\u20ac", "\ufffd")
TEXT_GLOBS = ("*.md", "*.json", "*.py", "*.yml", "*.yaml", "*.ini", "*.example", "*.txt")
IGNORED_DIRS = {
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".tmp-pip",
    ".tmp-venvs",
    ".venv",
    "__pycache__",
    "node_modules",
}


def load_json(path: Path) -> dict[str, Any]:
    """Load JSON file with UTF-8 and no BOM."""
    text = path.read_text(encoding="utf-8")
    if text.startswith("\ufeff"):
        fail(f"{path} has UTF-8 BOM; use UTF-8 without BOM")
    data = json.loads(text)
    if not isinstance(data, dict):
        fail(f"{path} must contain a JSON object")
    return data


def _hacs_homeassistant_minimum() -> str:
    """Return the Home Assistant minimum version advertised to HACS users."""
    hacs = load_json(HACS_PATH)
    minimum = hacs.get("homeassistant")
    if not isinstance(minimum, str) or not minimum.strip():
        fail("hacs.json must define a non-empty homeassistant minimum version")
    return minimum




def ensure_file(path: Path) -> None:
    """Ensure a file exists and is not empty."""
    if not path.exists():
        fail(f"Missing file: {path}")
    if path.stat().st_size == 0:
        fail(f"Empty file: {path}")
    ok(f"Found file: {path.name}")


def check_mojibake(path: Path) -> None:
    """Fail if BOM or likely mojibake markers are present."""
    content = path.read_text(encoding="utf-8")
    if content.startswith("\ufeff"):
        fail(f"{path} has UTF-8 BOM; use UTF-8 without BOM")
    for marker in MOJIBAKE_MARKERS:
        if marker in content:
            fail(f"Mojibake marker {marker!r} found in {path}")
    ok(f"No mojibake markers in {path.relative_to(ROOT)}")


def check_all_text_files_for_mojibake() -> None:
    """Fail if likely mojibake markers are present in repo text files."""
    checked = 0
    for pattern in TEXT_GLOBS:
        for path in ROOT.rglob(pattern):
            if any(part in IGNORED_DIRS or part.startswith(".venv") for part in path.parts):
                continue
            check_mojibake(path)
            checked += 1
    ok(f"Mojibake scan covered {checked} text files")


def _missing_text_markers(text: str, markers: tuple[str, ...]) -> list[str]:
    """Return required text markers that are missing, ignoring case and wraps."""
    normalized = " ".join(text.lower().split())
    return [
        marker
        for marker in markers
        if " ".join(marker.lower().split()) not in normalized
    ]


def check_legal_docs() -> None:
    """Validate legal/disclaimer text and asset-hygiene documentation."""
    image = "docs/images/drive-storage-card.png"
    assets = {path for path in _tracked_file_paths() if Path(path).suffix.lower() in {
        ".png", ".svg", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".avif", ".pdf",
    }}
    if assets != {image}:
        fail("Review changed asset inventory and document permissions in docs/legal.md")
    digest = hashlib.sha256((ROOT / image).read_bytes()).hexdigest()
    if digest != "0f3f73ed2b4e7c81c994cf296f63ab37c1aee6da2d9121fa0892b9f43f23ace6" or digest not in LEGAL_PATH.read_text(encoding="utf-8"):
        fail("Dashboard screenshot differs from reviewed provenance")
    component_license = INTEGRATION_DIR / "LICENSE"
    if not component_license.is_file() or component_license.read_bytes() != LICENSE_PATH.read_bytes():
        fail("The integration must include an unchanged copy of the root LICENSE")
    readme = README_PATH.read_text(encoding="utf-8")
    legal = LEGAL_PATH.read_text(encoding="utf-8")

    missing_readme = _missing_text_markers(readme, README_LEGAL_MARKERS)
    if missing_readme:
        fail(f"README.md missing legal/branding markers: {missing_readme}")

    missing_legal = _missing_text_markers(legal, LEGAL_DOC_MARKERS)
    if missing_legal:
        fail(f"docs/legal.md missing legal/asset markers: {missing_legal}")

    ok("Legal disclaimer and asset hygiene docs validated")


def check_user_docs() -> None:
    """Check user-facing destinations and both installation domains, not headings."""
    readme = README_PATH.read_text(encoding="utf-8")
    for target in ("PRIVACY.md", "docs/installation.md", "docs/troubleshooting.md"):
        if f"]({target})" not in readme:
            fail(f"README.md missing link to {target}")
        ensure_file(ROOT / target)

    installation = INSTALLATION_PATH.read_text(encoding="utf-8")
    missing = _missing_text_markers(
        installation, (*INSTALLATION_DOC_MARKERS, _hacs_homeassistant_minimum())
    )
    if missing:
        fail(f"Installation guide missing setup or upgrade information: {missing}")
    ok("User documentation and legacy upgrade path validated")


def _tracked_file_paths() -> list[str]:
    """Return tracked paths from git."""
    git_bin = shutil.which("git")
    if git_bin is None:
        fail("Could not find git executable")

    # Fixed git argv, not user-controlled.
    proc = subprocess.run(  # nosec B603
        [git_bin, "ls-files", "-z", "--cached"],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        print(proc.stdout)
        print(proc.stderr)
        fail("Could not list tracked files")
    return [path for path in proc.stdout.split("\0") if path]


def check_tracked_file_hygiene() -> None:
    """Fail on tracked secret material, generated artifacts or vendor assets."""
    failures = _tracked_file_hygiene_issues(ROOT, _tracked_file_paths())
    if failures:
        fail("tracked-file legal/secret scan failed:\n" + "\n".join(failures))
    ok("Tracked-file legal, asset and secret hygiene scan passed")


def check_manifest() -> None:
    """Validate HA manifest core fields."""
    manifest = load_json(MANIFEST_PATH)
    required_keys = {
        "domain",
        "name",
        "version",
        "config_flow",
        "documentation",
        "issue_tracker",
        "iot_class",
        "integration_type",
        "codeowners",
    }
    missing = sorted(required_keys - set(manifest))
    if missing:
        fail(f"manifest.json missing keys: {missing}")

    if manifest["domain"] != "unifi_unas":
        fail("manifest domain must be 'unifi_unas'")
    if manifest["config_flow"] is not True:
        fail("manifest config_flow must be true")
    if manifest["integration_type"] != "device":
        fail("manifest integration_type must be 'device'")
    if manifest.get("categories") != ["computers_network.nas_servers"]:
        fail("manifest categories must identify UNAS as computers_network.nas_servers")
    if not isinstance(manifest.get("requirements"), list):
        fail("manifest requirements must be a list")
    if not manifest.get("codeowners"):
        fail("manifest codeowners must not be empty")
    ok("manifest.json validated")


def check_entity_name_rule() -> None:
    """Fail if an entity explicitly opts out of Home Assistant entity names."""
    offenders = []
    for path in INTEGRATION_DIR.glob("*.py"):
        content = path.read_text(encoding="utf-8")
        if re.search(r"_attr_has_entity_name\s*=\s*False\b", content):
            try:
                offenders.append(path.relative_to(ROOT).as_posix())
            except ValueError:
                offenders.append(path.as_posix())
    if offenders:
        fail("Entities must not opt out of has_entity_name: " + ", ".join(offenders))
    ok("Entity has_entity_name rule validated")


def _manifest_version_tag(manifest: dict[str, Any]) -> str:
    """Return the release tag expected for the manifest version."""
    version = manifest.get("version")
    try:
        validate_version(version)
    except ValueError:
        fail("manifest.json version must be canonical X.Y.Z, X.Y.ZbN or X.Y.ZrcN")
    return f"v{version}"


def _has_changelog_release_entry(changelog: str, version_tag: str) -> bool:
    """Return whether the changelog has a release heading for a tag."""
    return (
        re.search(
            rf"^##\s+{re.escape(version_tag)}(?:\s|$)",
            changelog,
            re.MULTILINE,
        )
        is not None
    )


def check_hacs() -> None:
    """Validate HACS metadata."""
    hacs = load_json(HACS_PATH)
    manifest = load_json(MANIFEST_PATH)
    forbidden_keys = {"filename", "zip_release"}
    forbidden = sorted(forbidden_keys & set(hacs))
    if forbidden:
        fail(f"hacs.json must not define release artifact keys: {forbidden}")
    supported_keys = {
        "name",
        "content_in_root",
        "render_readme",
        "hide_default_branch",
        "country",
        "homeassistant",
        "hacs",
        "persistent_directory",
    }
    unsupported = sorted(set(hacs) - supported_keys)
    if unsupported:
        fail(f"hacs.json contains unsupported keys: {unsupported}")
    expected_name = manifest.get("name")
    if not isinstance(expected_name, str) or not expected_name.strip():
        fail("manifest.json name must be a non-empty string")
    if hacs.get("name") != expected_name:
        fail(f"hacs.json name must match manifest.json name {expected_name!r}")
    _hacs_homeassistant_minimum()
    if hacs.get("render_readme") is not True:
        fail("hacs.json must set render_readme true when info.md is absent")
    ok("hacs.json validated")


def check_release_metadata() -> None:
    """Validate release files are aligned with the manifest version."""
    manifest = load_json(MANIFEST_PATH)
    version_tag = _manifest_version_tag(manifest)
    changelog = CHANGELOG_PATH.read_text(encoding="utf-8")
    if not _has_changelog_release_entry(changelog, version_tag):
        fail(f"CHANGELOG.md must contain a release entry for {version_tag}")

    release_notes = RELEASE_NOTES_DIR / f"{version_tag}.md"
    if not release_notes.exists():
        fail(f"Missing release notes file: {release_notes.relative_to(ROOT)}")
    if release_notes.stat().st_size == 0:
        fail(f"Empty release notes file: {release_notes.relative_to(ROOT)}")
    ok(f"Release metadata validated for {version_tag}")


def check_translations() -> None:
    """Validate translation files are parseable JSON and structurally aligned."""
    if not TRANSLATION_DIR.exists():
        fail(f"Missing translations directory: {TRANSLATION_DIR}")

    strings = load_json(STRINGS_PATH)
    _check_config_step_data_descriptions(strings, STRINGS_PATH.name)
    source_keys = _flatten_keys(strings)
    for file in sorted(TRANSLATION_DIR.glob("*.json")):
        translation = load_json(file)
        _check_config_step_data_descriptions(translation, file.name)
        translation_keys = _flatten_keys(translation)
        if translation_keys != source_keys:
            missing = sorted(source_keys - translation_keys)
            extra = sorted(translation_keys - source_keys)
            fail(
                f"Translation keys mismatch in {file.name}; "
                f"missing={missing}, extra={extra}"
            )
        _check_entity_name_placeholders(strings, translation, file.name)
        ok(f"Translation JSON valid: {file.name}")


def _check_entity_name_placeholders(
    source: dict[str, Any], translation: dict[str, Any], label: str,
) -> None:
    """Keep dynamic names translatable without dropping identity placeholders."""
    formatter = Formatter()
    for platform, definitions in source.get("entity", {}).items():
        for key, definition in definitions.items():
            if "name" not in definition:
                continue
            original = definition["name"]
            translated = translation["entity"][platform][key]["name"]
            if not isinstance(original, str) or not isinstance(translated, str):
                fail(f"{label} entity.{platform}.{key}.name must be text")
            try:
                expected = {field for _, field, _, _ in formatter.parse(original) if field is not None}
                actual = {field for _, field, _, _ in formatter.parse(translated) if field is not None}
            except ValueError:
                fail(f"{label} entity.{platform}.{key}.name has invalid placeholders")
            if expected != actual:
                fail(f"{label} entity.{platform}.{key}.name placeholders differ")


def _check_config_step_data_descriptions(
    translation: dict[str, Any],
    label: str,
) -> None:
    """Require Home Assistant config-flow descriptions for every field."""
    config = translation.get("config", {})
    steps = config.get("step", {}) if isinstance(config, dict) else {}
    if not isinstance(steps, dict):
        fail(f"{label} config.step must be a JSON object")

    for step_id, step in steps.items():
        if not isinstance(step, dict):
            continue
        data = step.get("data", {})
        if not isinstance(data, dict) or not data:
            continue
        data_description = step.get("data_description", {})
        if not isinstance(data_description, dict):
            fail(f"{label} config.step.{step_id}.data_description must be an object")
        missing = sorted(set(data) - set(data_description))
        if missing:
            fail(
                f"{label} config.step.{step_id} missing data_description keys: "
                f"{missing}"
            )


def _flatten_keys(value: Any, prefix: str = "") -> set[str]:
    """Return all nested JSON key paths."""
    if not isinstance(value, dict):
        return {prefix} if prefix else set()

    keys: set[str] = set()
    for key, item in value.items():
        child = f"{prefix}.{key}" if prefix else str(key)
        if isinstance(item, dict):
            keys.update(_flatten_keys(item, child))
        else:
            keys.add(child)
    return keys


class _YamlLoader(yaml.BaseLoader):
    """Keep scalar text (including 'on') and reject ambiguous duplicate keys."""

    def construct_mapping(self, node, deep=False):
        result = super().construct_mapping(node, deep)
        if len(result) != len(node.value):
            fail("Duplicate YAML key")
        return result


def _yaml(path: Path) -> dict[str, Any]:
    loader = _YamlLoader(path.read_text(encoding="utf-8"))
    try:
        data = loader.get_single_data()
    except yaml.YAMLError:
        fail(f"Invalid YAML: {path.name}")
    finally:
        loader.dispose()
    if not isinstance(data, dict):
        fail(f"Expected YAML mapping: {path.name}")
    return data


def check_quality_scale() -> None:
    """Validate quality-scale rule tracking without overclaiming."""
    rules = _yaml(QUALITY_SCALE_PATH).get("rules")
    expected = set().union(*QUALITY_RULES_BY_TIER.values())
    if not isinstance(rules, dict) or set(rules) != expected:
        fail("quality_scale.yaml must track exactly the expected rules")
    for rule, value in rules.items():
        fields = value if isinstance(value, dict) else {"status": value}
        status = fields.get("status")
        if not isinstance(status, str) or status not in QUALITY_RULE_STATUSES:
            fail(f"Invalid quality status for {rule}")
        comment = fields.get("comment")
        if status != "done" and not (isinstance(comment, str) and comment.strip()):
            fail(f"Quality rule {rule} ({status}) requires an explanatory comment")
    ok("quality_scale.yaml quality status validated")


def check_coverage_gate() -> None:
    """Validate the aggregate coverage floor, independently of HA tier claims."""
    config = configparser.ConfigParser()
    config.read(COVERAGE_PATH, encoding="utf-8")
    if config.get("run", "source", fallback="") != "custom_components/unifi_unas":
        fail(".coveragerc must measure custom_components/unifi_unas")
    if config.getfloat("report", "fail_under", fallback=0) < 95:
        fail(".coveragerc must enforce at least 95% coverage")
    job = _job(VALIDATE_WORKFLOW_PATH, "repository_checks")
    _step(job, run="python -m coverage run -m pytest -q")
    _step(job, run="python -m coverage report")
    ok("Coverage gate validated")


def check_config_flow_reload_methods() -> None:
    """Avoid config-flow reload calls that conflict with update listeners."""
    config_flow_text = CONFIG_FLOW_PATH.read_text(encoding="utf-8")
    offenders = [
        method
        for method, pattern in CONFIG_FLOW_RELOAD_METHOD_PATTERNS.items()
        if pattern.search(config_flow_text)
    ]

    if offenders:
        fail(
            "config_flow.py must use async_update_and_abort without reload methods: "
            + ", ".join(offenders)
        )
    ok("Config-flow reload compatibility validated")


def check_homeassistant_deprecation_guards() -> None:
    """Reject Home Assistant APIs that are already deprecated for custom integrations."""
    offenders: list[str] = []
    for path in sorted(INTEGRATION_DIR.glob("*.py")):
        content = path.read_text(encoding="utf-8")
        for label, pattern in DEPRECATED_HOMEASSISTANT_API_PATTERNS.items():
            if pattern.search(content):
                offenders.append(f"{path.name}: {label}")

    if offenders:
        fail("Deprecated Home Assistant API usage found:\n" + "\n".join(offenders))
    ok("Home Assistant deprecation guard validated")


def _action_nodes(node):
    """Locate action references without matching comments or shell strings."""
    if isinstance(node, yaml.SequenceNode):
        for item in node.value:
            yield from _action_nodes(item)
    elif isinstance(node, yaml.MappingNode):
        for key, value in node.value:
            if key.value == "uses":
                yield value
            else:
                yield from _action_nodes(value)


def check_workflow_action_versions() -> None:
    """Keep GitHub Actions workflows off deprecated Node.js 20 actions."""
    offenders: list[str] = []
    unpinned: list[str] = []
    unlabelled: list[str] = []
    unreadable: list[str] = []
    # Every workflow, not just the two named ones: a pin rule that skips a
    # file added later would report success over an unchecked workflow.
    workflow_paths = sorted(
        path for path in WORKFLOWS_DIR.iterdir() if path.suffix in {".yml", ".yaml"}
    )
    for workflow_path in workflow_paths:
        where = workflow_path.relative_to(ROOT)
        source = workflow_path.read_text(encoding="utf-8")
        try:
            root = yaml.compose(source, Loader=yaml.BaseLoader)
        except yaml.YAMLError:
            fail(f"Invalid workflow YAML: {where}")
        for node in _action_nodes(root):
            if not isinstance(node, yaml.ScalarNode):
                unreadable.append(f"{where}: invalid action reference")
                continue
            if node.value.startswith(WORKFLOW_UNPINNABLE_USES_PREFIXES):
                continue
            action, _, ref = node.value.partition("@")
            if not WORKFLOW_ACTION_SHA_PATTERN.match(ref):
                unpinned.append(f"{where}: {action}@{ref} is not a commit SHA")
                continue
            suffix = source[node.end_mark.index:].partition("\n")[0].strip()
            version = suffix[1:].strip().split(" ")[0] if suffix.startswith("#") else None
            if version is None or not WORKFLOW_ACTION_VERSION_PATTERN.match(version):
                unlabelled.append(
                    f"{where}: {action}@{ref[:12]} needs a '# <version>' comment"
                )
                continue
            # The table lists whole major lines, so a pin labelled v4.1.7 has to
            # be matched on v4 as well or a deprecated release slips through.
            candidates = [f"{action}@{version}"]
            major = WORKFLOW_ACTION_MAJOR_PATTERN.match(version)
            if major is not None:
                candidates.append(f"{action}@{major.group(1)}")
            for candidate in candidates:
                replacement = DEPRECATED_NODE20_WORKFLOW_ACTIONS.get(candidate)
                if replacement is not None:
                    offenders.append(
                        f"{where}: replace {candidate} with {replacement}"
                    )
                    break

    if unreadable:
        fail(
            "GitHub Actions must be written as 'uses: <action>@<sha> # <version>':\n"
            + "\n".join(unreadable)
        )
    if unpinned:
        fail(
            "GitHub Actions must be pinned to a commit SHA:\n" + "\n".join(unpinned)
        )
    if unlabelled:
        fail(
            "Pinned GitHub Actions must name their release in a comment:\n"
            + "\n".join(unlabelled)
        )
    if offenders:
        fail(
            "Deprecated Node.js 20 GitHub Actions remain:\n"
            + "\n".join(offenders)
        )
    ok("GitHub Actions pins and Node.js runtime versions validated")


def _job(path: Path, name: str) -> dict[str, Any]:
    job = (_yaml(path).get("jobs") or {}).get(name)
    if not isinstance(job, dict) or "continue-on-error" in job:
        fail(f"Missing or optional job: {name}")
    return job


def _step(job, **fields):
    matches = [
        step for step in job.get("steps", [])
        if all(step.get(k) == v or (k == "uses" and step.get(k, "").startswith(v + "@"))
               for k, v in fields.items())
    ]
    if len(matches) != 1 or "continue-on-error" in matches[0] or ("if" in matches[0] and "if" not in fields):
        fail(f"Missing, optional or duplicate workflow step: {fields}")
    return matches[0]


def _require(mapping, **fields):
    if not mapping or any(mapping.get(k) != v for k, v in fields.items()):
        fail(f"Missing workflow settings: {fields}")


def _require_lines(text: str, *required: str) -> None:
    lines = {line.strip() for line in text.splitlines()}
    for value in required:
        if value not in lines:
            fail(f"Missing workflow command: {value}")


def _matrix(job):
    return job.get("strategy", {}).get("matrix", {}).get("include", [])


def check_workflow_python_versions() -> None:
    """Validate the interpreter selected for each CI job."""
    validate = _job(VALIDATE_WORKFLOW_PATH, "repository_checks")
    rows = _matrix(validate)
    if len(rows) != 2 or any(row.get("python") != "3.14" for row in rows):
        fail("Expected minimum and latest Python matrix legs")
    release = _job(RELEASE_WORKFLOW_PATH, "build_and_release")
    static = _job(VALIDATE_WORKFLOW_PATH, "static_checks")
    for job, version in ((validate, "${{ matrix.python }}"), (release, "3.14"), (static, "3.14")):
        setup = _step(job, uses="actions/setup-python")
        _require(setup.get("with"), **{"python-version": version, "check-latest": "true"})
    ok("Workflow Python compatibility versions validated")


def _privacy_step(job, command):
    step = _step(job, run=f"python scripts/{command}")
    _require(step.get("env"), UNIFI_UNAS_FORBIDDEN_MARKERS="${{ vars.UNIFI_UNAS_FORBIDDEN_MARKERS }}")
    return step


def check_validate_workflow_homeassistant_target() -> None:
    """Keep each HA target paired with its helper and verify installed provenance."""
    source = VALIDATE_WORKFLOW_PATH.read_text(encoding="utf-8")
    if "--no-deps" in source or 'Requirement(requirement).name == "homeassistant"' in source:
        fail("HA/helper dependencies must not be bypassed")
    job = _job(VALIDATE_WORKFLOW_PATH, "repository_checks")
    rows = _matrix(job)
    for target, helper in ((_hacs_homeassistant_minimum(), "0.13.336"), ("latest", "core")):
        if not any(r.get("homeassistant") == target and r.get("pytest_homeassistant") == helper for r in rows):
            fail(f"Missing HA/helper pair: {target}, {helper}")

    static = _job(VALIDATE_WORKFLOW_PATH, "static_checks")
    _require(job, needs="static_checks", **{"if": "${{ !cancelled() }}"})
    _step(job, run="exit 1", **{"if": "needs.static_checks.result != 'success'"})
    _require(_step(static, uses="actions/checkout").get("with"), **{"fetch-depth": "0"})
    _step(static, run="python -m pip install -r requirements/ci/requirements.txt")
    _privacy_step(static, "check_repo.py")
    for command in (
        "python scripts/check_git_privacy.py",
        "ruff check custom_components tests scripts",
        "bandit -q -r custom_components scripts",
        "python -m compileall -q custom_components/unifi_unas tests",
        "git diff-tree --root -m --check HEAD",
    ):
        _step(static, run=command)
    target_step = _step(job, id="ha_target", run='python scripts/resolve_ha_test_target.py "$HA_TARGET"')
    _require(target_step.get("env"), HA_TARGET="${{ matrix.homeassistant }}")
    install = _step(job, id="ha_install")
    verify = _step(job, id="ha_verify")
    for step, version, commit in (
        (install, "HA_VERSION", "HA_HELPER_COMMIT"),
        (verify, "EXPECTED_HOMEASSISTANT_VERSION", "EXPECTED_HELPER_COMMIT"),
    ):
        _require(step.get("env"), **{
            version: "${{ steps.ha_target.outputs.version }}",
            commit: "${{ steps.ha_target.outputs.helper_commit }}",
        })
    _require(verify.get("env"), EXPECTED_LEGACY_HELPER="${{ matrix.pytest_homeassistant }}")
    install = "\n".join(line for line in install["run"].splitlines() if not line.lstrip().startswith("#"))
    for value in (
        "-r requirements/ci/coverage.txt",
        "-r requirements/ci/typing.txt",
        "${HA_HELPER_COMMIT:-$HA_VERSION}/homeassistant/package_constraints.txt",
        "pytest-homeassistant @ git+https://github.com/home-assistant/core.git@${HA_HELPER_COMMIT}#subdirectory=packages/pytest-homeassistant",
        '"homeassistant==$HA_VERSION"',
        "pytest-homeassistant-custom-component==${{ matrix.pytest_homeassistant }}",
    ):
        if value not in install:
            fail(f"Missing HA installation requirement: {value}")
    _require_lines(install, "python -m pip check")
    _require_lines(
        verify["run"],
        'version = md.version("homeassistant")',
        "if version != expected:",
        'if helper.get("vcs_info", {}).get("commit_id") != commit:',
        'elif md.version("pytest-homeassistant-custom-component") != os.environ["EXPECTED_LEGACY_HELPER"]:',
    )
    ok("Validate workflow Home Assistant compatibility targets validated")


def check_release_workflow_privacy_gates() -> None:
    """Require privacy checks before release publication."""
    job = _job(RELEASE_WORKFLOW_PATH, "build_and_release")
    publish = _step(job, uses="softprops/action-gh-release")
    for command in (
        'audit_github_public_surfaces.py --repo "$GITHUB_REPOSITORY"',
        "check_release_zip.py dist/unifi_unas.zip",
    ):
        step = _privacy_step(job, command)
        if job["steps"].index(step) > job["steps"].index(publish):
            fail(f"Privacy check must precede publication: {command}")
    ok("Release workflow privacy/layout gates validated")


def check_release_validation_gate() -> None:
    """Keep publication dependent on full validation of the tagged commit."""
    if "workflow_call" not in (_yaml(VALIDATE_WORKFLOW_PATH).get("on") or {}):
        fail("Validation must support workflow_call")
    validation = _job(RELEASE_WORKFLOW_PATH, "validation")
    _require(validation, uses="./.github/workflows/validate.yml",
             **{"if": "startsWith(github.ref, 'refs/tags/v')"})
    job = _job(RELEASE_WORKFLOW_PATH, "build_and_release")
    _require(job, needs="validation")
    metadata = _step(job, id="release_metadata")
    _require(metadata.get("env"), RELEASE_TAG="${{ github.ref_name }}")
    _require_lines(
        metadata["run"],
        'if os.environ["RELEASE_TAG"] != expected:',
        "from scripts.release_version import is_prerelease, validate_version",
    )
    _require(
        _step(job, uses="softprops/action-gh-release").get("with"),
        prerelease="${{ steps.release_metadata.outputs.prerelease }}",
        make_latest="${{ steps.release_metadata.outputs.make_latest }}",
    )
    ok("Release workflow complete-validation and tag gates validated")


def _platform_parallel_updates(path: Path) -> int | None:
    """Return the platform PARALLEL_UPDATES value if it is declared."""
    match = re.search(
        r"^PARALLEL_UPDATES\s*=\s*(\d+)\s*$",
        path.read_text(encoding="utf-8"),
        re.MULTILINE,
    )
    return None if match is None else int(match.group(1))


def check_parallel_updates_rule() -> None:
    """Validate each platform declares a deliberate parallel update limit."""
    failures: list[str] = []
    for filename, expected in PLATFORM_PARALLEL_UPDATES.items():
        path = INTEGRATION_DIR / filename
        observed = _platform_parallel_updates(path)
        if observed is None:
            failures.append(f"{filename}: missing PARALLEL_UPDATES")
        elif observed != expected:
            failures.append(
                f"{filename}: expected PARALLEL_UPDATES = {expected}, got {observed}"
            )

    if failures:
        fail("parallel update declaration check failed:\n" + "\n".join(failures))
    ok("Platform PARALLEL_UPDATES declarations validated")


def _check_mypy_scope(path: Path) -> None:
    """Include new integration modules automatically."""
    parser = configparser.ConfigParser()
    parser.read(path, encoding="utf-8")
    if not parser.has_section("mypy"):
        fail("mypy.ini must contain a [mypy] section")
    if parser.get("mypy", "strict", fallback="").strip().lower() != "true":
        fail("mypy.ini must set strict = True")
    if parser.get("mypy", "python_version", fallback="").strip() != "3.14":
        fail("mypy.ini must set python_version = 3.14")
    if parser.get("mypy", "follow_imports", fallback="").strip() != "skip":
        fail("mypy.ini must set follow_imports = skip")

    if parser.get("mypy", "files", fallback="") != "custom_components/unifi_unas" or parser.has_option("mypy", "exclude"):
        fail("mypy.ini must cover the entire integration directory")


def check_strict_typing_foundation() -> None:
    """Validate the runtime-data typing baseline for Platinum readiness."""
    if not PY_TYPED_PATH.exists():
        fail("custom_components/unifi_unas/py.typed is required for PEP 561 typing")
    if not MYPY_PATH.exists():
        fail("mypy.ini is required for the tracked strict typing gate")

    runtime_content = (INTEGRATION_DIR / "runtime.py").read_text(encoding="utf-8")
    if "UnifiDriveConfigEntry" not in runtime_content:
        fail("runtime.py must define UnifiDriveConfigEntry")
    if "ConfigEntry[UnifiUnasCoordinator]" not in runtime_content:
        fail("UnifiDriveConfigEntry must bind ConfigEntry runtime_data to coordinator")

    offenders: list[str] = []
    for filename in TYPED_CONFIG_ENTRY_FILES:
        path = INTEGRATION_DIR / filename
        content = path.read_text(encoding="utf-8")
        if filename != "runtime.py" and "UnifiDriveConfigEntry" not in content:
            offenders.append(f"{filename}: missing UnifiDriveConfigEntry")
        if filename != "runtime.py" and re.search(
            r"from homeassistant\.config_entries import ConfigEntry\b",
            content,
        ):
            offenders.append(f"{filename}: imports raw ConfigEntry")

    if offenders:
        fail("typed ConfigEntry baseline failed:\n" + "\n".join(offenders))

    _check_mypy_scope(MYPY_PATH)
    workflow_text = VALIDATE_WORKFLOW_PATH.read_text(encoding="utf-8")
    if "mypy --config-file mypy.ini" not in workflow_text:
        fail("Validate workflow must run mypy --config-file mypy.ini")
    ok("Typed ConfigEntry runtime-data and mypy helper gate validated")


def check_exception_translations() -> None:
    """Validate that user-facing HA exceptions are raised with translation keys."""
    offenders: list[str] = []
    for path in sorted(INTEGRATION_DIR.glob("*.py")):
        for line_number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(),
            start=1,
        ):
            if re.search(r"raise\s+(?:HomeAssistantError|ServiceValidationError)\(", line):
                offenders.append(f"{path.name}:{line_number}: {line.strip()}")
    if offenders:
        fail(
            "User-facing HA exceptions must use translation helpers:\n"
            + "\n".join(offenders)
        )

    helper_content = (INTEGRATION_DIR / "exceptions.py").read_text(encoding="utf-8")
    for helper in ("unifi_unas_error(", "unifi_unas_validation_error("):
        if helper not in helper_content:
            fail(f"exceptions.py missing translatable exception helper {helper}")
    ok("Exception translation baseline validated")


def check_icon_translations() -> None:
    """Validate the Gold icon translation baseline."""
    icons = load_json(ICONS_PATH)
    entity_icons = icons.get("entity")
    if not isinstance(entity_icons, dict) or not entity_icons:
        fail("icons.json must define entity icon translations")

    entity_keys = _entity_translation_keys()
    for platform, platform_icons in entity_icons.items():
        if not isinstance(platform_icons, dict):
            fail(f"icons.json entity.{platform} must be an object")
        known_keys = entity_keys.get(str(platform), set())
        unknown = sorted(str(key) for key in platform_icons if str(key) not in known_keys)
        if unknown:
            fail(f"icons.json has unknown {platform} translation keys: {unknown}")

    for platform in entity_keys:
        platform_icons = entity_icons.get(platform)
        if not isinstance(platform_icons, dict):
            fail(f"icons.json missing entity.{platform}")

    offenders: list[str] = []
    for path in sorted(INTEGRATION_DIR.glob("*.py")):
        content = path.read_text(encoding="utf-8")
        for pattern in (r"\b_attr_icon\b", r"icon\s*=\s*['\"]mdi:"):
            if re.search(pattern, content):
                offenders.append(path.name)
                break
    if offenders:
        fail(
            "Entity icons must be supplied through icons.json, not Python state: "
            + ", ".join(offenders)
        )
    ok("Icon translation baseline validated")


def _entity_translation_keys() -> dict[str, set[str]]:
    """Return all entity translation keys declared in strings.json."""
    strings = load_json(STRINGS_PATH)
    entity = strings.get("entity")
    if not isinstance(entity, dict):
        fail("strings.json must define entity translations")
    result: dict[str, set[str]] = {}
    for platform, entries in entity.items():
        if isinstance(entries, dict):
            result[str(platform)] = {str(key) for key in entries}
    return result


def check_imported_ha_typing_gate() -> None:
    """Keep selected HA boundaries checked against real imported types."""
    path = ROOT / "mypy-ha.ini"
    ensure_file(path)
    parser = configparser.ConfigParser()
    parser.read(path, encoding="utf-8")
    required = {"strict": "true", "follow_imports": "silent",
                "disallow_any_unimported": "true", "disallow_any_expr": "true"}
    for key, expected in required.items():
        if parser.get("mypy", key, fallback="").strip().lower() != expected:
            fail(f"mypy-ha.ini must set {key} = {expected}")
    files = {item.strip() for item in parser.get("mypy", "files", fallback="").split(",")}
    required_files = {"scripts/typecheck_ha_contract.py"} | {
        f"custom_components/unifi_unas/{name}.py"
        for name in ("device", "runtime", "entity_base", "entry_reload",
                     "sensor_descriptions", "binary_sensor_descriptions")
    }
    if not required_files <= files:
        fail("Imported HA typing gate must include runtime, reload and entity metadata contracts")
    for name in files:
        ensure_file(ROOT / name)
    if "mypy --config-file mypy-ha.ini" not in VALIDATE_WORKFLOW_PATH.read_text(encoding="utf-8"):
        fail("Validate workflow must run the imported HA typing gate")
    ok("Imported HA boundary typing gate validated")


def main() -> None:
    """Run all checks."""
    ensure_file(README_PATH)
    ensure_file(CHANGELOG_PATH)
    ensure_file(LICENSE_PATH)
    ensure_file(LEGAL_PATH)
    ensure_file(MANIFEST_PATH)
    ensure_file(HACS_PATH)
    ensure_file(QUALITY_SCALE_PATH)
    ensure_file(ICONS_PATH)
    ensure_file(COVERAGE_PATH)
    ensure_file(MYPY_PATH)
    ensure_file(VALIDATE_WORKFLOW_PATH)
    ensure_file(RELEASE_WORKFLOW_PATH)
    ensure_file(RELEASE_ZIP_CHECK_PATH)
    ensure_file(GITHUB_SURFACE_AUDIT_PATH)
    ensure_file(CI_TOOL_REQUIREMENTS_PATH)
    ensure_file(CI_TOOL_REQUIREMENTS_PATH.with_name("typing.txt"))

    check_tracked_file_hygiene()
    check_all_text_files_for_mojibake()
    check_legal_docs()
    check_user_docs()
    check_manifest()
    check_entity_name_rule()
    check_hacs()
    check_release_metadata()
    check_translations()
    check_quality_scale()
    check_coverage_gate()
    check_config_flow_reload_methods()
    check_homeassistant_deprecation_guards()
    check_workflow_action_versions()
    check_workflow_python_versions()
    check_validate_workflow_homeassistant_target()
    check_release_workflow_privacy_gates()
    check_release_validation_gate()
    check_parallel_updates_rule()
    check_strict_typing_foundation()
    check_imported_ha_typing_gate()
    check_exception_translations()
    check_icon_translations()

    print("[OK] All checks passed")


if __name__ == "__main__":
    main()
