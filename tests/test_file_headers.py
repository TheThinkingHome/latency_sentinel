# Copyright (C) 2026 James Lander, The Thinking Home
# Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.
# Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)
#   Repository: https://github.com/TheThinkingHome/latency_sentinel
# File: tests/test_file_headers.py, Version: 0.0.0 (2026-11-30)

"""Each file carries its header and a stamp naming its own path, and
the manifest installs nothing (rules CODE-03, CODE-14)."""

from __future__ import annotations

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
STAMP = re.compile(r"File: (\S+), Version: (\d+\.\d+\.\d+) \((\d{4}-\d{2}-\d{2})\)")
HEADER_LINES = (
    "Copyright (C) 2026 James Lander, The Thinking Home",
    "Licensed under GPL-3.0-or-later. See the LICENSE file in this repository.",
    "Latency Sentinel - a Home Assistant custom integration from The Thinking Home (xeazy.com)",
    "Repository: https://github.com/TheThinkingHome/latency_sentinel",
)


def _headed_files() -> list[pathlib.Path]:
    found = [ROOT / "conftest.py", ROOT / "tools" / "setup_container.sh", ROOT / ".github" / "dependabot.yml"]
    for folder, pattern in (("custom_components", "*.py"), ("tests", "*.py"), ("tools", "*.py"),
                            (".github/workflows", "*.yml"), (".github/ISSUE_TEMPLATE", "*.yml")):
        found += sorted((ROOT / folder).rglob(pattern))
    return found


def test_each_file_carries_the_full_header():
    missing = []
    for path in _headed_files():
        top = path.read_text(encoding="utf-8").splitlines()[:8]
        for line in HEADER_LINES:
            if not any(line in row for row in top):
                missing.append(f"{path.relative_to(ROOT)}: {line[:40]}")
    assert not missing, missing


def test_each_stamp_names_its_own_file():
    wrong = []
    for path in _headed_files():
        match = STAMP.search("\n".join(path.read_text(encoding="utf-8").splitlines()[:8]))
        if match is None or match.group(1) != path.relative_to(ROOT).as_posix():
            wrong.append(path.relative_to(ROOT).as_posix())
    assert not wrong, wrong


def test_the_manifest_installs_nothing():
    manifest = json.loads((ROOT / "custom_components" / "latency_sentinel" / "manifest.json").read_text())
    assert manifest.get("requirements", []) == []
    assert manifest["single_config_entry"] is True
