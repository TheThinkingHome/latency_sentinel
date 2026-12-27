<!-- File: tools/panel_checks/README.md, Version: 0.0.7 (2026-12-14) -->
# Panel Checks

The dashboard is JavaScript, which pytest cannot run. These checks load
`custom_components/latency_sentinel/frontend/panel.js` into a simulated
browser (jsdom), answer its WebSocket calls with replies captured from
the integration, draw the page, and check what it draws (rule
[CODE-15](../../developer/Rulebook__11_CODE_Code_and_Tests.md#code-15-the-dashboard-is-checked-in-a-browser)).
Each file holds the checks for one subject, named for it.

| File | Checks | What it proves |
|---|---|---|
| `check_frame.js` | 64 | the frame Device Sentinel's users know: print and the ⋮ menu, its Settings opening the integration's page and the menu closing on Escape or a press elsewhere; the Monitoring and Automation timing tiles; "As of" with the date in words; the release at the foot, linked only to its own notes; Refresh lit as "Refresh: new data" when the server has kept something the page has not read, the list unchanged until it is pressed; Monitoring turned on at once and off only after a question, through its switch, a refusal said, and no button without a switch; each view at its own address, an unknown one opening Stalls; events lined up under What Was Running; a printout of the view alone, titled with it; and the page kept, unsubscribed and heard again when it is left and opened again, and read again when the time choices change; a double press of Refresh keeping the page live, read again by itself at most every 5 seconds, one press turning it off, a past day never live |
| `check_views.js` | 82 | When: a column for each hour of one day and every stall in an hour, the busiest hour, a row for each day over a span with an hour to a square, a day opening alone, and a day with none; Automations: read each time it opens, its counts and the held-up ones first, traces, names and runs with no trace kept as plain words, a script another run called on its own line with who called it, a trigger to start known only as "at most", thousandths as "under 0.01 s", a run opening to its stages and slowest steps and closing, timing off and an unreadable reply said; Details: the longest stall by default, its length coloured, cause, library, memory cleared, how it was seen and where Home Assistant was held, the budget's steps in words, over at the last step, a restart back to full detail with its cost left blank, and how the recorder and the workers were watched at each step; what a stall was working on, an entity by its name with its ID when pointed at, a service call by its domain and service, on the list and on Details, and an older reply drawn without it; why a stall happened, beside it and on Details, and a pile-up's reason not said twice; a stall naming the first three runs it fell in and counting the rest; the "Felt by Someone" figure, and none said; a held run someone waited on tagged as felt, opening to what set it off and what held it, on what, why and at which step; a stall's time on Stalls opening it, work piling up opening to how much was waiting and whose, most first, in ordinary type, with Python's own event loop and a library named, and no place claimed where Home Assistant was held; one no longer kept said; events left out while a chip is set; lines coloured by group with a key above the list naming only the groups shown, history falling behind in words as a Database line, updates failing and working again as Updates lines, a command Home Assistant held as a Commands line, each group's own fixed colour, none from the theme and no two alike, what an integration was doing in a stall, and one group listed alone |
| `check_devices.js` | 51 | Devices: read when it opens and not on another view, read again each time it opens, each integration's commands and Home Assistant's part with Device Sentinel's answers most commands first with holds by length coloured, an integration Device Sentinel does not time said as Not timed, every device that got a command slowest first and those not timed last, by the name Home Assistant shows with its integration and its page, sorted by any column without reading again, a device opening to its commands newest first, who sent each, an automation by its name opening its traces, the action asked for, a command Device Sentinel did not time said, a bar in Home Assistant's part, a stall's hold named and the device's time with its usual time marked and read aloud as its words, an answer over 5 s marked as perhaps a press on the switch, no answer and failed in words, an answer kept before with its hold told in words, closing again, the period chip reading again and the whole days of the last 24 hours said, Device Sentinel missing or too old said and linked, an unreadable reply said, and its printout |
| `check_lines.js` | 31 | coloured lines with a length: each line that took time shows it and opens by its time, a moment does neither, none coloured as a stall; a start in full, every integration slow to set up with a bar; each other kind in full; the stalls inside one, each opening; a line no longer kept said (rule DASH-28) |
| `check_links.js` | 18 | names that open pages: an integration set up on the house opens its own page and an automation its traces, an automation with no trace kept its name with the reason when pointed at, anything else plain words, and an older reply with no links drawing names without error; the line saying how many stalls are listed, how many while Home Assistant started, and in what order, through each sort; and the bar's note, cleared after 30 seconds |
| `check_causes.js` | 21 | Causes: a row for each cause in the server's order, largest share first, its stalls, those while starting, time held up, share, longest coloured as in Stalls and typical, the shares adding up to the whole, a cause seen only while starting said once in place of zeros, the period chip changing it, a cause's name opening Stalls on that cause, a day with none, and its printout |
| `check_periods.js` | 45 | the period row at the top of every view, in the same place on each: "‹ Back", the day, "Forward ›", "Today", the period chip with One day, Last 24 hours, Last 7 days and Last 14 days, and what the period covers; Back and Forward stepping a day at a time through the 14 days kept, greyed on the oldest day and on today, Forward greyed over a span and Back from it opening yesterday; a day named by its weekday and date with only its own stalls; Today going straight back; a day no longer kept said; a choice changing the figures, the title, the list and the chips' counts; each row's day as the profile orders day and month over several days and the time alone on one day; the span remembered and a stepped day not
| `check_paging.js` | 19 | the list shown so many at a time: 200 at first, "Show 200 more", "Show all", "Show the last 517", 100, 200, 500, 1,000 or all at once and remembered, the chips' counts true to every stall in the period, a chip or a sort starting again from the first page, the longest found among every stall, and events only among the stalls shown |
| `check_today.js` | 39 | the four figures; the own cost green, yellow and red at 69.9, 70, 100 and 100.1 percent of the budget, and its bar stopping at full; each stall's length plain, yellow from 0.5 s and red from 1 s, judged as shown; the list newest first, with stalls while starting, during an automation and work piling up marked; a wait for the busy workers as a purple line in words, not a stall; the title when more stalls happened than are listed; an empty day, Monitoring off, Latency Sentinel not running, and figures that cannot be read |
| `check_chips.js` | 41 | "Longer than", "Kind" (nine kinds, work piling up and workers busy among them) and "What was running": each choice's count with the other chips applied, a choice with none greyed, the count line and Clear, causes largest first, a chosen cause kept in its menu when another chip leaves it none, a menu closing on Escape, a press elsewhere or its own chip, the note when automation timing was paused, a remembered cause that today has none of, and a "Lines:" choice for each group of lines present, in the key's order |
| `check_sort.js` | 15 | "Ended" and "Length" in both orders, marked for a screen reader; what happened in Home Assistant between the stalls by time, left out by length; sorting with a chip set |
| `check_remembered.js` | 13 | the chips and the sort kept in the browser and restored, Clear remembered, a stored choice that no longer exists or cannot be read let go, and a browser that refuses storage changing nothing else |
| `check_stale_tab.js` | 23 | a tab left open across an update: the banner at the top of the page when the server names another file, in a status reply or sent to a tab that subscribes as Home Assistant comes back after a restart, none when it names this one or none; its words, its Reload button, its glow three times and stillness for a viewer who asked for less motion; the subscription ended with the page and made again when it opens; and a newer copy loaded into the same tab raising no error and telling the running page |
| `check_clock.js` | 13 | times as the viewer's profile stores them, never the browser: 12 or 24 hours as chosen, as the profile's language has it, Home Assistant's own language with nothing saved or the profile unreadable, the leading zero on a 24-hour time, and Home Assistant's own time zone whatever the machine's |
| `check_no_stray_words.js` | 22 | no "null", "undefined", "NaN" or "[object" drawn, and no error, in each test house, with each menu open and sorted by length |

Shared by every check: `panel_harness.js` loads the page and answers
its calls. The page is a module and jsdom runs classic scripts, so the
harness gives `import.meta.url` as the address Home Assistant would
serve the file from, with the file's own hash in it.

## The Replies

`payloads.json` holds the replies of five made-up houses: **full**
(stalls of every kind and length, two while starting, a run two stalls
fell in, a line of every kind that has a length, stalls on earlier days, and
Device Sentinel's answers for two devices, for every period), **empty**
(nothing yet, the own cost still measuring, Device Sentinel not installed),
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

What a simulated browser cannot see is checked in a real browser:
`check_words_whole.py` opens every view at 360 and 390 pixels
in Chrome, with a run and a device opened, and checks that every word of every table fits its column,
that the open tab sits inside the tab row's view, and that the page
itself never scrolls sideways (rule DASH-12). It needs Playwright and
Chrome: `python3 check_words_whole.py [path/to/panel.js]`. The gate
runs it where Chrome is installed.
