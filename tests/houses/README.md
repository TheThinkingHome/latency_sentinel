# Houses

Real houses' Latency Sentinel recordings, anonymized, so the suite runs
on data no constructed house has the shape of: thousands of automation
runs, stalls with real stacks, commands and their answers.
`tools/anonymise_houses.py` builds this folder from the private
archive's real files and an alias key the owner keeps; neither is ever
committed (rule [CODE-16](../../developer/Rulebook__11_CODE_Code_and_Tests.md#code-16-real-houses-anonymized)).

| Folder | House | From |
|---|---|---|
| `reference/` | the owner's own system: Zigbee2MQTT, ZHA, Matter, scripts and automations in bulk, nightly restarts | its database, the last two days |
| `second/` | a contributor's house in Home Assistant Container on aarch64, cloud integrations in bulk | its diagnostics download |
| `third/` | a contributor's house on x86-64 with Frigate and several cloud feeds, on its first night | its diagnostics download |

Each holds `latency_sentinel.db` in the current layout. A house that
sent only its diagnostics download has its stalls, its events and its
daily totals rebuilt from it; its other tables are empty.

Entity ids, automation and script names, registry and config entry ids,
code locations outside published code, the events and MQTT topics runs
were triggered by, template text and addresses are stand-ins. Integration
names, code locations in published code, timestamps and every measured
number are as the house recorded them.

`tests/test_houses.py` sets each house up at the moment its recording
ends, in its own time zone, and reads it through the dashboard and the
diagnostics download.

Last refreshed 17 December 2026: `reference/` from the owner's database
of that morning on 0.0.7, `second/` from a contributor's download of 17
December on 0.0.7, `third/` from a contributor's download of 7 December
on 0.0.3.
