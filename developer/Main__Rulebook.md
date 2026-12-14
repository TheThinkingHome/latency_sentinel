# Latency Sentinel Rulebook

*Version: rulebook, 14 December 2026, on Latency Sentinel 0.0.7.*

**What this is.** Each rule Latency Sentinel follows, in plain words, grouped by subject, one file per section. A rule says what holds today. Under it, a Proof line names the tests that check it. The rulebook is the contract the code is written to: code comments and docstrings give the reason in plain words, then cite the rule by its ID, written "(rule [CODE-07](Rulebook__11_CODE_Code_and_Tests.md#code-07-timing-tests-use-real-clocks))".

**Status.** Proposed. The rules that set up the build and test environment are written and checked. The sections about what Latency Sentinel measures are written as each is decided, ahead of the code that follows them.

## How the IDs Work

- **A rule ID names a subject and never changes.** A change rewrites the rule's text, and the ID stays.
- **A number is given once.** It is never reused or renumbered. A new rule takes the next free number in its section.
- **A retired rule keeps its ID,** marked "Retired." with a pointer to what replaced it, so an old citation never leads nowhere.
- **One home for each rule.** A rule lives where a reader would look for it first.
- **The pattern** is two to five capitals, a hyphen and two digits, so a section holds at most 99 numbers, retired ones included.

## Sections

116 rules in all.

| # | Code | Section | Rules | File |
|---|---|---|---|---|
| 01 | GEN | General | not yet written | |
| 02 | LOOP | Main Loop | 19 | [Rulebook__02_LOOP_Main_Loop.md](Rulebook__02_LOOP_Main_Loop.md) |
| 03 | AUTO | Automations and Scripts | 11 | [Rulebook__03_AUTO_Automations_and_Scripts.md](Rulebook__03_AUTO_Automations_and_Scripts.md) |
| 04 | CMD | Commands | not yet written | |
| 05 | CAUSE | Causes | 10 | [Rulebook__05_CAUSE_Causes.md](Rulebook__05_CAUSE_Causes.md) |
| 06 | NOTE | Notifications | none by design: Latency Sentinel sends no notifications (James, 4 December 2026) | |
| 07 | REP | Repairs | not yet written | |
| 08 | CFG | Settings | 6 | [Rulebook__08_CFG_Settings.md](Rulebook__08_CFG_Settings.md) |
| 09 | STOR | Storage | 12 | [Rulebook__09_STOR_Storage.md](Rulebook__09_STOR_Storage.md) |
| 10 | REL | Releases | 8 | [Rulebook__10_REL_Releases.md](Rulebook__10_REL_Releases.md) |
| 11 | CODE | Code and Tests | 15 | [Rulebook__11_CODE_Code_and_Tests.md](Rulebook__11_CODE_Code_and_Tests.md) |
| 12 | BUD | Budget | 9 | [Rulebook__12_BUD_Budget.md](Rulebook__12_BUD_Budget.md) |
| 13 | DASH | Dashboard | 20 | [Rulebook__13_DASH_Dashboard.md](Rulebook__13_DASH_Dashboard.md) |
| 14 | EVT | Events | 6 | [Rulebook__14_EVT_Events.md](Rulebook__14_EVT_Events.md) |
