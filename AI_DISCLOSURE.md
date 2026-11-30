# AI Disclosure

Latency Sentinel is built with AI assistance. Because 'built with AI
assistance' can mean anything from basic text autocomplete to complete
vibe code that no human has ever reviewed, you deserve to know where
this project stands.

## How Is Latency Sentinel Created?

The idea, the requirements and the limits are mine. I decided what it
must measure, that it must add no noticeable load to Home Assistant,
how it saves its data, and where its job ends and Device Sentinel's
begins.

Within those limits, I let the AI propose and decide more of the design
than I did for Device Sentinel. Each decision is written down with its
reason, and each one comes to me. I can overrule any of them, and I do.
Each design choice that holds is written down as a rule in the
[rulebook](developer/Main__Rulebook.md), and the rules name the tests
that prove them.

I did not physically type this code. I direct what it should do, and I
review what comes back.

## What The AI Does

It writes the Python, the tests, and the inline comments. It runs the
test suite, the linter, the type checker and the security scanner on
each build. It researches Home Assistant's own code before a claim
about it is relied on. It drafts the documentation and release notes,
which I check and edit.

## Verification Gate

Nothing here is autonomous. No agent commits to this repository, opens
an issue, or publishes a release. Every upload is mine. Each release
goes through the same gate: the test suite run on the oldest Home
Assistant Latency Sentinel supports, the newest release, and the newest
beta; a lint check; a type check; a security scan; and a byte
comparison of the upload against the test build.

A tool that reports when Home Assistant is slow must never be the cause
of it. Its own cost will be measured on real houses before each Latest
release, and the number published.

## You Decide

Read the source. Most comments name the rule they follow, and the
rulebook explains why each rule exists. Read the release notes. Decide
for yourself.

## Home Assistant

This project follows the
[Open Home Foundation AI Policy](https://developers.home-assistant.io/blog/2026/07/20/ai-policy/).
AI tools are welcome as an aid, the contributor remains responsible for
everything submitted, autonomous agents may not contribute, and every
change must be one the contributor understands and can explain. All
four rules hold here.
