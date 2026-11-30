# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_repository.py, Version: 0.0.0 (2026-11-30)

"""The repository carries what HACS checks for, and its stated minimum
Home Assistant is the one the suite proves (rules REL-01, REL-08)."""

from __future__ import annotations

import json
import pathlib
import struct

from awesomeversion import AwesomeVersion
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
