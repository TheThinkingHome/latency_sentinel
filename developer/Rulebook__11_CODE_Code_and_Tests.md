# Latency Sentinel Rulebook: Code and Tests (CODE)

*Version: rulebook, 17 December 2026, on Latency Sentinel 0.0.8. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how Latency Sentinel's code is written and checked: comments and the rule IDs they cite, the header on each file, the linters, the workflows, and how tests are written and timed. How a release is proven and shipped is under [REL](Rulebook__10_REL_Releases.md).

### CODE-01 Docstrings and Comments

**Each module and each function that is not trivial opens with a docstring in plain English that gives the decision and the reason for it.**
- **Inline comments** say why, never narrate what the line does. **Names** are written out in full.
- **What is cited:** comments and docstrings cite rule IDs and nothing else: no decision number, review, release, person or date. The project documents hold those.
- **The code's own text,** its log lines, strings and names, carries no decision number either.
- **The tools:** `tools/check_comments.py` lists any line that breaks this. `tools/compare_code.py` proves a change to comments alone changes no code.

*Proof:* [`test_rule_citations.py`](../tests/test_rule_citations.py).

### CODE-02 Citations Are Checked

**Each rule ID cited in the code or the tests must exist in this rulebook, and a test checks it.** The check proves that a cited rule exists, not that it is the right one.

*Proof:* [`test_rule_citations.py`](../tests/test_rule_citations.py).

### CODE-03 The Header on Each File

**Every Python, shell and YAML file, the issue templates included, opens with the copyright header, the licence line, the integration line, the repository line and a stamp line: `File: <path>, Version: <x.y.z> (<yyyy-mm-dd>)`.** JSON cannot carry a comment and has none; Markdown files under `tools/` carry the stamp in an HTML comment.
- **The stamp moves only when the file is edited,** so headers show what is stable and what is changing.

*Proof:* [`test_file_headers.py`](../tests/test_file_headers.py).

### CODE-04 Linters at Pins

**ruff, bandit and mypy run at pinned versions, and a release is judged by whether it adds findings, not by a clean bill.** Pins: ruff 0.15.22, bandit 1.9.4, mypy 2.3.1.
- **GitHub runs ruff.** bandit and mypy run in the gate.
- **mypy** runs beside the current harness, so it checks against the Home Assistant the testers run.

*Proof:* the gate's summary file; `lint.yml`.

### CODE-05 Workflows Are Read Only and Pinned

**Each GitHub workflow holds its token to read only, pins each action to a commit, and cancels the runs of the commit before it.** A web upload is one commit per batch of files, and only the last commit holds the whole set. Dependabot raises a weekly pull request for the actions, with the CodeQL steps grouped into one, since a pull request that bumps one CodeQL step alone fails.

*Proof:* procedure, not code.

### CODE-06 The Suite Runs Serially

**The suite runs in one process, never with `-n`, and never beside another run.** Latency Sentinel's tests time real stalls on the event loop; a second worker loads the processor and a timing test then fails on the load, not on its merits.

*Proof:* `pytest.ini`; the gate refuses to start beside a running suite.

### CODE-07 Timing Tests Use Real Clocks

**A test that measures time uses the event loop's own clock or a real monotonic clock, never a frozen test clock.** A frozen clock also freezes `time.perf_counter` and `time.monotonic`, so a stall measured under one reads as no stall at all.

*Proof:* [`test_harness_timing.py`](../tests/test_harness_timing.py) shows the loop clock runs in real time under the harness, and that a frozen clock hides a stall.

### CODE-08 A Stall in a Test Is Real

**A test about a stall blocks the event loop for a known time by doing work, and checks what was measured within a stated tolerance.** The work is a busy loop, not a sleep: Home Assistant stops a sleep on the loop as a blocking call, and a real stall is work.
- **The tolerance comes from measured runs,** on the build container and on GitHub's runner, never a guess. Today: a planted stall is measured from 0 to 50 ms over its true length, and never under.

*Proof:* [`test_harness_timing.py`](../tests/test_harness_timing.py).

### CODE-09 One Test File per Subject

**Tests are grouped by what they test, one file per subject, `tests/test_<subject>.py`, never by release, round or campaign.** No scratch test file is left in `tests/` when the gate runs.

*Proof:* procedure, not code.

### CODE-10 The Environment Is One Script

**`tools/setup_container.sh` rebuilds the whole test environment in a fresh container from the pin files in the tree, and is safe to run again.** uv is pinned and checked against its published SHA-256 before it is unpacked; Python is pinned; each harness is its own environment.

*Proof:* procedure, not code.

### CODE-11 The Log

**Home Assistant's log is for errors and debugging.** A routine count or summary goes at debug level at most. A change Latency Sentinel makes to its own storage is logged once at info. The logger is the integration's own, `custom_components.latency_sentinel`.

*Proof:* none yet.

### CODE-12 Nothing Blocking on the Event Loop

**Nothing Latency Sentinel runs on the event loop blocks it.** File and database work, and building the diagnostics, run off the loop. For a tool that reports stalls, causing one is the worst kind of fault.

*Proof:* none yet.

### CODE-13 Private Details Stay Out

**No real house name, person's name, area, device or network name goes into the repository.** Test recordings are committed only anonymized; the real files travel in a private archive.

*Proof:* procedure, not code; for the real houses, rule [CODE-16](#code-16-real-houses-anonymized).

### CODE-14 No Requirements

**Latency Sentinel installs nothing.** Its manifest lists no requirements; what it needs is in Python and Home Assistant. An integration that is absent costs nothing.

*Proof:* [`test_file_headers.py`](../tests/test_file_headers.py) reads the manifest.

### CODE-15 The Dashboard Is Checked in a Browser

**The dashboard's own code is checked by running it.** The Python suite cannot run JavaScript, so `tools/panel_checks/` loads the page into a simulated browser, answers its calls with replies captured from a made-up test house, and checks what it draws, one file per subject. The gate runs every check and counts a check that stops early as a failure. The replies are captured again whenever a reply changes, and carry no real name (rule [CODE-13](#code-13-private-details-stay-out)).
- **What a simulated browser cannot see,** a page's layout on a narrow screen, is checked in a real browser before each build.

*Proof:* [`tools/panel_checks/README.md`](../tools/panel_checks/README.md).

### CODE-16 Real Houses, Anonymized

**The suite reads real houses' recordings, anonymized, from `tests/houses/`: one database in the current layout per house.** A house that sent its database keeps its last two days whole; a house that sent only its diagnostics download has its stalls, events and daily totals rebuilt from the download. `tools/anonymise_houses.py` builds the folder from the private archive's real files and an alias key the owner keeps; neither is committed.
- **Replaced:** entity ids (except an action's name, such as `light.turn_on`), automation and script names, registry and config entry ids, code locations outside published code, the name of an event or MQTT topic a run was triggered by, template text, and network and hardware addresses. Each stand-in is the same everywhere in a house and from one refresh to the next.
- **Kept:** integration names, code locations in published code, timestamps and every measured number.
- **Proven:** every text value written is checked against each real value replaced, and for addresses; a house with any left is not written. A word the tool never knew as a name it cannot find, so the tool lists any capitalised words left, and the owner reads the diff of each refresh before it goes in, as a commit of its own with no product code.
- **What the suite checks on each house:** it sets up on the recording at the moment the recording ends, lists each stall under a named cause, says garbage collection once, never names Latency Sentinel as a cause, answers the dashboard's period and automations calls, and gives the diagnostics download.

*Proof:* [`test_houses.py`](../tests/test_houses.py); [`test_anonymise_houses.py`](../tests/test_anonymise_houses.py) gives the tool a house with each kind of private value.
