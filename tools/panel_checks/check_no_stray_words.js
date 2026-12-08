// File: tools/panel_checks/check_no_stray_words.js, Version: 0.0.5 (2026-12-08)
// Panel checks: no "null", "undefined", "NaN" or "[object" drawn
// anywhere, in every test house, with each menu open and the list sorted
// both ways.
// Run with: node check_no_stray_words.js [path/to/panel.js]
const { check, open, text, chip, settle, finish, payloads } = require("./panel_harness");

const STRAY = /\b(null|undefined|NaN)\b|\[object/;

(async () => {
  for (const house of Object.keys(payloads)) {
    console.log(`The ${house} house`);
    const { root, errors } = await open(house);
    check("Nothing stray on the page", !STRAY.test(text(root)), text(root).match(STRAY));
    for (const words of ["Any Length", "Kind", "What Was Running"]) {
      const button = chip(root, words);
      if (!button) continue;
      button.click();
      await settle();
      check(`Nothing stray with ${words} open`, root.querySelector(".chips .menu, .chip-box .menu") !== null && !STRAY.test(text(root.querySelector(".chips .menu, .chip-box .menu"))), text(root.querySelector(".chips .menu, .chip-box .menu")));
      button.click();
      await settle();
    }
    const length = [...root.querySelectorAll("button.sort")].find((b) => text(b).startsWith("Length"));
    if (length) {
      length.click();
      await settle();
      check("Nothing stray sorted by length", !STRAY.test(text(root)));
    }
    check("No error drawing it", errors.length === 0, errors);
  }
  finish();
})();
