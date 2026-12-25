# Latency Sentinel Rulebook: Releases (REL)

*Version: rulebook, 25 December 2026, on Latency Sentinel 0.1.1. Index and how the IDs work: [Main__Rulebook.md](Main__Rulebook.md).*

This section covers how a release is proven and shipped: the Home Assistant releases the suite runs on, the gate, and how files reach the repository.

### REL-01 Three Harnesses

**The suite runs on three Home Assistant releases, each in its own environment, so a test proves the whole range a user can install on.**
- **The floor:** the minimum `hacs.json` declares, pinned in `requirements_test_floor.txt`. Today 2026.10.0, which covers each tester's house.
- **The current:** the release most testers run, pinned in `requirements_test.txt`. Today 2026.11.3.
- **The next:** the newest Home Assistant there is, a beta before it ships, pinned in `requirements_test_next.txt`. Today 2026.12.0, the release James runs; no 2027.1 beta exists yet.
- **From 2026.11** Home Assistant ships its own harness in its source, installed from the release tag until it is on PyPI. The root `conftest.py` lets the tests import it under the older harness's name.
- **When a beta appears,** it becomes the next, and the release before it becomes the current. The floor moves only when `hacs.json` does.
- **A library the harness needs but Home Assistant does not pin** is pinned in all three files when a new release of it breaks the suite. Today `habluetooth` is held at 9.0.0, as Device Sentinel holds it: Home Assistant's Bluetooth package asks only for 4.0 or newer, and 10.0 removed the function the harness patches, so every test errored at setup on a fresh install (21 December 2026).

*Proof:* [`test_setup.py`](../tests/test_setup.py) and the whole suite, run on each harness by the gate and by `test.yml`.

### REL-02 The Gate

**A release is proven by the gate: the whole suite on each harness, then the linters, one line per run in a summary file.**
- **A standard gate** runs the suite once on each harness. **A double gate** runs it twice on each, for a Latest and the most complicated pre-releases. James decides at the start of each build which one it gets.
- **The gate refuses to start beside a running suite,** since a second run loads the processor and timing tests then fail on the load (rule [CODE-06](Rulebook__11_CODE_Code_and_Tests.md#code-06-the-suite-runs-serially)).
- **The gate is written by `tools/setup_container.sh`,** so it always matches the environment it runs in.
- **Home Assistant's manifest check, hassfest, runs on GitHub after each upload,** where it cannot be run beforehand. The suite carries its check that every integration the code imports is named in the manifest's `dependencies` or `after_dependencies`, so that fault is found before delivery. Latency Sentinel names the recorder in `after_dependencies`: it clears a retired sensor's statistics when the recorder is there (rule [CFG-06](Rulebook__08_CFG_Settings.md#cfg-06-a-retired-sensor-is-cleared-away)), and starts after it.

*Proof:* procedure, not code; the manifest check, [`test_repository.py`](../tests/test_repository.py).

### REL-03 Deprecations Fail the Test

**A test during which Home Assistant reports that Latency Sentinel used something deprecated fails, by name.** A deprecation nobody sees reaches users first.
- **Known and scheduled deprecations** are listed in `tests/conftest.py`, each matched by every fragment it lists, and removed in the release that fixes them.

*Proof:* the autouse fixture in [`tests/conftest.py`](../tests/conftest.py), on every test.

### REL-04 Reproduce, Then Fix, Then Prove

**Every fault is reproduced on the released code before it is fixed, and each fix gets tests that name its rule and fail on the code before it.** A claim about Home Assistant's internals, an integration's behaviour or a library's API is checked against the source, not trusted from memory.

*Proof:* procedure, not code.

### REL-05 Its Own Cost, Measured and Published

**Latency Sentinel's own processor time, per minute and per hour, is published in the README and refreshed with each release, measured on James's house when it can be.** A number that has not been measured is not reported.
- **Where it comes from:** the "Own processor time per hour" sensor on James's house after a night (rule [CFG-04](Rulebook__08_CFG_Settings.md#cfg-04-the-own-processor-time-sensor)). Until a release has run there, the README gives the build machine's figure from `tools/measure_cost.py` and says that is where it came from.
- **Before each Latest,** the slowest tester's house that agrees is measured too.

*Proof:* procedure, not code.

### REL-06 Delivery

**A release is delivered as one zip of the changed and added files at their repository paths, built on `main`, with a list of files to delete.** James uploads it through GitHub's web page, which never removes a file, and the branch is compared byte for byte with the tested build afterwards. Nothing is committed or pushed by Claude.

*Proof:* procedure, not code.

### REL-07 Tagged Is Not Yet Stable

**A release is stable only after it has run through a night and the next morning on James's house.** Tags are immutable, roll forward and match the manifest. Testers update only after that.
- **Each release has its own number** (James, 25 December 2026). A release taken down within minutes of going up, for a fault found at once, may go up again under the same number. One that has stayed up for a while keeps its number, and what is fixed after it is the next release. A number used twice leaves whoever installed the first with no update offered: a tester sent a file from the second build of 0.1.0 when the third was up. 0.1.0 was the last number used that way.
- **Until the first working prototype,** each build is 0.0.1: its release and tag are deleted and made again for the next build. 0.0.0 stays as it was published. Release immutability and the tag ruleset are switched back on with the prototype.

*Proof:* procedure, not code.

### REL-08 Ready for the Marketplace

**The repository carries what the Marketplace checks before it will list an integration, and tests check what lives in the repository.** From Home Assistant 2026.11 the Marketplace, built into Home Assistant, replaces HACS. It reads the same `hacs.json`, and HACS's own check in `validate.yml` still applies.
- **In the repository:** `hacs.json` with the name, the minimum Home Assistant and a hidden default branch; the brand icons in `custom_components/latency_sentinel/brand/` (`icon.png` 256 px and `icon@2x.png` 512 px); the README, which states the same minimum; the licence; a manifest that Hassfest accepts.
- **On GitHub, set by James:** the description, the topics, issues switched on, private vulnerability reporting switched on, and a full GitHub release, not only a tag, made after the workflows pass.
- **The Marketplace catalog** takes Latency Sentinel only once it measures something. Until then it is added by its link.

*Proof:* [`test_repository.py`](../tests/test_repository.py); `validate.yml` runs Hassfest and HACS's own check.
