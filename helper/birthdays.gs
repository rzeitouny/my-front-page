// Runs once a day in the owner's Google account. Sends only the names and dates of birthdays to the private page.
const PAGE = "https://my-front-page.rabih-home.workers.dev/api/birthdays";

function update() {
  const props = PropertiesService.getScriptProperties();
  let key = props.getProperty("key");
  if (!key) props.setProperty("key", key = (Utilities.getUuid() + Utilities.getUuid()).replace(/-/g, ""));
  const start = new Date(Date.now() - 864e5), end = new Date(start.getTime() + 366 * 864e5), list = [];
  let page;
  do {
    const r = Calendar.Events.list("primary", { eventTypes: ["birthday"], singleEvents: true, maxResults: 250, timeMin: start.toISOString(), timeMax: end.toISOString(), pageToken: page });
    for (const e of r.items || []) {
      const name = /^(.+?)['\u2019]s birthday$/i.exec(e.summary || "");
      if (name && e.start.date) list.push([e.start.date.slice(5), name[1].trim().slice(0, 80)]);
    }
    page = r.nextPageToken;
  } while (page);
  if (!list.length) throw new Error("Google returned no birthdays, so nothing was sent.");
  const r = UrlFetchApp.fetch(PAGE, { method: "post", contentType: "application/json", headers: { "x-key": key }, payload: JSON.stringify({ list }), muteHttpExceptions: true });
  if (r.getResponseCode() !== 200) throw new Error("The page answered " + r.getResponseCode() + ".");
  console.log("Sent " + list.length + " birthdays.");
}

// Press Run on this one once. It sends the list now and then every morning.
function setUp() {
  ScriptApp.getProjectTriggers().forEach((t) => ScriptApp.deleteTrigger(t));
  update();
  ScriptApp.newTrigger("update").timeBased().everyDays(1).atHour(5).create();
}
