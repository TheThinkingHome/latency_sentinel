<!-- File: tools/panel_checks/README.md, Version: 0.0.5 (2026-12-08) -->
# Panel Checks

The dashboard is JavaScript, which pytest cannot run. These checks load
`custom_components/latency_sentinel/frontend/panel.js` into a simulated
browser (jsdom), answer its WebSocket calls with replies captured from
the integration, draw the page, and check what it draws (rule
[CODE-15](../../developer/Rulebook__11_CODE_Code_and_Tests.md#code-15-the-dashboard-is-checked-in-a-browser)).
Each file holds the checks for one subject, named for it.

| File | Checks | What it proves |
|---|---|---|
| `check_periods.js` | 22 | the period chip beside Refresh, there on a day with nothing to list: five periods in order, a choice asking the server for it and changing the figures, the title, the list and the chips' counts, each row's day as the profile orders day and month over more than today and the time alone today, Yesterday's own words, and the period remembered or a stored one that no longer exists let go |
| `check_paging.js` | 19 | the list shown so many at a time: 200 at first, "Show 200 more", "Show all", "Show the last 517", 100, 200, 500, 1,000 or all at once and remembered, the chips' counts true to every stall in the period, a chip or a sort starting again from the first page, the longest found among every stall, and events only among the stalls shown |
| `check_today.js` | 36 | the four figures; the own cost green, yellow and red at 69.9, 70, 100 and 100.1 percent of the budget, and its bar stopping at full; each stall's length plain, yellow from 0.5 s and red from 1 s, judged as shown; the list newest first, with stalls while starting and during an automation marked; the title when more stalls happened than are listed; an empty day, Monitoring off, Latency Sentinel not running, and figures that cannot be read |
| `check_chips.js` | 37 | "Longer than", "Kind" and "What was running": each choice's count with the other chips applied, a choice with none greyed, the count line and Clear, causes largest first, a chosen cause kept in its menu when another chip leaves it none, a menu closing on Escape, a press elsewhere or its own chip, the note when automation timing was paused, and a remembered cause that today has none of |
| `check_sort.js` | 15 | "Ended" and "Length" in both orders, marked for a screen reader; what happened in Home Assistant between the stalls by time, left out by length; sorting with a chip set |
| `check_remembered.js` | 13 | the chips and the sort kept in the browser and restored, Clear remembered, a stored choice that no longer exists or cannot be read let go, and a browser that refuses storage changing nothing else |
| `check_stale_tab.js` | 23 | a tab left open across an update: the banner at the top of the page when the server names another file, in a status reply or pushed to a tab that subscribes as Home Assistant comes back after a restart, none when it names this one or none; its words, its Reload button, its glow three times and stillness for a viewer who asked for less motion; the subscription ended with the page and made again when it opens; and a newer copy loaded into the same tab raising no error and telling the running page |
| `check_clock.js` | 13 | times as the viewer's profile stores them, never the browser: 12 or 24 hours as chosen, as the profile's language has it, Home Assistant's own language with nothing saved or the profile unreadable, the leading zero on a 24-hour time, and Home Assistant's own time zone whatever the machine's |
| `check_no_stray_words.js` | 22 | no "null", "undefined", "NaN" or "[object" drawn, and no error, in each test house, with each menu open and sorted by length |

Shared by every check: `panel_harness.js` loads the page and answers
its calls. The page is a module and jsdom runs classic scripts, so the
harness gives `import.meta.url` as the address Home Assistant would
serve the file from, with the file's own hash in it.

## The Replies

`payloads.json` holds the replies of five made-up houses: **full**
(stalls of every kind and length, two while starting, a run two stalls
fell in, three things that happened, and stalls on earlier days, for
every period), **empty** (nothing yet, the own cost still measuring),
**paused** (automation timing paused), **off** (Monitoring off) and
**busy** (1,500 stalls over three days, for the last 7 days). Every name in it is an integration's own or
made up, so it carries nothing from a real house (rule
[CODE-13](../../developer/Rulebook__11_CODE_Code_and_Tests.md#code-13-private-details-stay-out)).

Capture them again whenever a reply changes:

```
cp tools/panel_checks/capture_test_house.py tests/
python -m pytest tests/capture_test_house.py -q
rm tests/capture_test_house.py
```

## Running Them

Once, beside the checks: `npm ci`. Then, from this folder:

```
for check in check_*.js; do LC_ALL=en_US.UTF-8 node "$check" || echo "FAILED: $check"; done
```

Each prints one line per check and ends with its count; it exits with
1 if any failed. To check another copy of the page, give its path:
`node check_today.js path/to/panel.js`. The gate runs them all
(`tools/setup_container.sh` writes it).

What a simulated browser cannot see, the page laid out on a narrow
screen or a menu running off it, is checked in a real browser before
each build.
