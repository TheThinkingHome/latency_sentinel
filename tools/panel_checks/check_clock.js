// File: tools/panel_checks/check_clock.js, Version: 0.0.5 (2026-12-08)
// Panel checks: times follow the viewer's Home Assistant profile as Home
// Assistant stores it, never the browser (rule DASH-08). 12 or 24 hours
// as chosen, or as the profile's language has it; nothing saved follows
// Home Assistant's own language; always Home Assistant's own time zone;
// a 24-hour time keeps its leading zero.
// Run with: LC_ALL=en_US.UTF-8 node check_clock.js [path/to/panel.js]
const { check, open, finish } = require("./panel_harness");

// 22:34:07 UTC is 17:34:07 in Guayaquil; 10:05 UTC is 05:05.
const EVENING = "2026-11-23T22:34:07Z";
const MORNING = "2026-11-23T10:05:00Z";

async function time(moment, options) {
  const { window, asked } = await open("full", options);
  return { shown: window.eval(`fmtTime(new Date("${moment}"))`), asked };
}

(async () => {
  console.log("As the profile chose");
  let result = await time(EVENING, { stored: { language: "en", time_format: "24" } });
  check("24 hours: 17:34:07", result.shown === "17:34:07", result.shown);
  check("The profile is asked for", result.asked.includes("frontend/get_user_data"), result.asked);
  result = await time(MORNING, { stored: { language: "en", time_format: "24" } });
  check("24 hours keeps its leading zero: 05:05:00", result.shown === "05:05:00", result.shown);
  result = await time(EVENING, { stored: { language: "en", time_format: "12" } });
  check("12 hours: 5:34:07 PM", result.shown === "5:34:07 PM", result.shown);

  console.log("As the language has it");
  result = await time(EVENING, { stored: { language: "de", time_format: "language" } });
  check("German: 17:34:07", result.shown === "17:34:07", result.shown);
  result = await time(EVENING, { stored: { language: "en", time_format: "language" } });
  check("English: 5:34:07 PM", result.shown === "5:34:07 PM", result.shown);
  result = await time(EVENING, { stored: { language: "de", time_format: "system" } });
  check("The system's choice follows the profile's language, not the browser", result.shown === "17:34:07", result.shown);

  console.log("Never the browser");
  result = await time(EVENING, { stored: { language: "en", time_format: "24" }, locale: { language: "en", time_format: "12" } });
  check("The browser says 12, the profile 24: 24", result.shown === "17:34:07", result.shown);
  result = await time(EVENING, { stored: { language: "en", time_format: "12" }, locale: { language: "de", time_format: "24" } });
  check("The browser says 24, the profile 12: 12", result.shown === "5:34:07 PM", result.shown);

  console.log("Nothing saved");
  result = await time(EVENING, { language: "de" });
  check("Home Assistant's own language, German: 17:34:07", result.shown === "17:34:07", result.shown);
  result = await time(EVENING, { language: "en" });
  check("Home Assistant's own language, English: 5:34:07 PM", result.shown === "5:34:07 PM", result.shown);
  result = await time(EVENING, { stored: "refuse", language: "de" });
  check("The profile unreadable: Home Assistant's own", result.shown === "17:34:07", result.shown);

  console.log("Home Assistant's own time zone");
  result = await time(EVENING, { stored: { language: "en", time_format: "24" } });
  check("Guayaquil, whatever the machine running the check", result.shown.startsWith("17:"), result.shown);

  finish();
})();
