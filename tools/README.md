<!-- File: tools/README.md, Version: 0.0.0 (2026-11-30) -->
# Tools

Scripts for working on Latency Sentinel. None of them is part of the integration, and Home Assistant never runs them. Each one says how to run it at the top of the file.

| File | What it does |
|---|---|
| `setup_container.sh` | Builds the whole test environment in a fresh container: the three Home Assistant test harnesses, the linters and the gate. Run it from the repository's top folder. |
| `check_comments.py` | Lists any comment or docstring that tells the history of a line (a release, a date, a person) instead of naming the rule it follows. |
| `compare_code.py` | Proves that two copies of the code differ only in comments and docstrings, or with `--text`, only in their words. |
