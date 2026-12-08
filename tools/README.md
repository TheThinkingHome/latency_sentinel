<!-- File: tools/README.md, Version: 0.0.5 (2026-12-08) -->
# Tools

Scripts for working on Latency Sentinel. None of them is part of the integration, and Home Assistant never runs them. Each one says how to run it at the top of the file.

| File | What it does |
|---|---|
| `setup_container.sh` | Builds the whole test environment in a fresh container: the three Home Assistant test harnesses, the linters and the gate. Run it from the repository's top folder. |
| `check_comments.py` | Lists any comment or docstring that tells the history of a line (a release, a date, a person) instead of naming the rule it follows. |
| `measure_cost.py` | Measures the once-a-second check's own cost on this machine, as Home Assistant runs it and as the test harness runs it. A real house's number comes from its diagnostics download. |
| `compare_code.py` | Proves that two copies of the code differ only in comments and docstrings, or with `--text`, only in their words. |
| `panel_checks/` | Runs the dashboard's own code in a simulated browser and checks what it draws. Its README lists each check and how to run them. |
