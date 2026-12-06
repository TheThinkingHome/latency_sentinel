# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_repository.py, Version: 0.0.3 (2026-12-06)

"""The repository carries what HACS checks for, and its stated minimum
Home Assistant is the one the suite proves, and its manifest names every
integration it imports (rules REL-01, REL-02, REL-08)."""

from __future__ import annotations

import ast
import json
import pathlib
import struct

from awesomeversion import AwesomeVersion
from homeassistant.const import Platform
from homeassistant.const import __version__ as HOME_ASSISTANT_VERSION

ROOT = pathlib.Path(__file__).resolve().parents[1]
INTEGRATION = ROOT / "custom_components" / "latency_sentinel"


def _png_size(path: pathlib.Path) -> tuple[int, int]:
    """Read a PNG's width and height from its header chunk."""
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    return struct.unpack(">II", data[16:24])


def _hacs() -> dict:
    return json.loads((ROOT / "hacs.json").read_text(encoding="utf-8"))


def test_the_brand_icons_are_there_at_their_sizes():
    assert _png_size(INTEGRATION / "brand" / "icon.png") == (256, 256)
    assert _png_size(INTEGRATION / "brand" / "icon@2x.png") == (512, 512)


def test_hacs_json_names_the_integration_and_hides_the_branch():
    hacs = _hacs()
    assert hacs["name"] == "Latency Sentinel"
    assert hacs["hide_default_branch"] is True


def test_this_harness_is_at_or_above_the_declared_minimum():
    assert AwesomeVersion(HOME_ASSISTANT_VERSION) >= AwesomeVersion(_hacs()["homeassistant"])


def test_the_readme_states_the_declared_minimum():
    minimum = AwesomeVersion(_hacs()["homeassistant"])
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert f"Requires Home Assistant {minimum.major}.{minimum.minor} or newer" in readme


def test_the_repository_documents_are_there():
    for name in ("README.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md",
                 "CODE_OF_CONDUCT.md", "AI_DISCLOSURE.md"):
        assert (ROOT / name).is_file(), name


def test_the_manifest_points_at_this_repository():
    manifest = json.loads((INTEGRATION / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "latency_sentinel"
    assert manifest["documentation"] == "https://github.com/TheThinkingHome/latency_sentinel"
    assert manifest["issue_tracker"] == "https://github.com/TheThinkingHome/latency_sentinel/issues"


# The integrations hassfest lets any integration import without naming
# them in its manifest: Home Assistant's own, its platforms, and its
# internal ones (script/hassfest/dependencies.py, ALLOWED_USED_COMPONENTS).
_ALWAYS_ALLOWED = {
    "homeassistant", "persistent_notification", "alert", "automation", "conversation", "default_config",
    "device_automation", "frontend", "group", "input_boolean", "input_button", "input_datetime",
    "input_number", "input_select", "input_text", "labs", "media_source", "onboarding", "panel_custom",
    "person", "script", "shopping_list", "sun", "system_health", "system_log", "timer", "webhook",
    "websocket_api", "zone", "mjpeg", "stream",
}


def _integrations_imported() -> dict[str, str]:
    """Each integration the code imports, with a file that imports it,
    read as hassfest reads it: imports under `TYPE_CHECKING` left out."""
    found: dict[str, str] = {}

    def visit(nodes, where: str) -> None:
        for node in nodes:
            if isinstance(node, ast.If) and isinstance(node.test, ast.Name) and node.test.id == "TYPE_CHECKING":
                continue
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith("homeassistant.components."):
                    found.setdefault(node.module.split(".")[2], where)
                elif node.module == "homeassistant.components":
                    for name in node.names:
                        found.setdefault(name.name, where)
            elif isinstance(node, ast.Import):
                for name in node.names:
                    if name.name.startswith("homeassistant.components."):
                        found.setdefault(name.name.split(".")[2], where)
            for field in ("body", "orelse", "finalbody", "handlers"):
                visit(getattr(node, field, ()), where)

    for path in sorted(INTEGRATION.glob("**/*.py")):
        visit(ast.parse(path.read_text()).body, path.name)
    return found


def test_every_integration_it_imports_is_in_its_manifest():
    """hassfest, run on GitHub after each upload, refuses an integration
    that imports another it does not name in `dependencies` or
    `after_dependencies`; this finds it before delivery (rule REL-02)."""
    manifest = json.loads((INTEGRATION / "manifest.json").read_text())
    allowed = (
        _ALWAYS_ALLOWED
        | {platform.value for platform in Platform}
        | set(manifest.get("dependencies", []))
        | set(manifest.get("after_dependencies", []))
    )
    missing = {domain: where for domain, where in _integrations_imported().items() if domain not in allowed}
    assert missing == {}
    assert "recorder" in _integrations_imported()
