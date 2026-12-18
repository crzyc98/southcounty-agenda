import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const script = readFileSync(new URL("../templates/council/expiry.js", import.meta.url), "utf8");
const start = Date.parse("2026-12-14T12:00:00Z");

function load(...deadlines) {
  const items = deadlines.map(expires => ({ dataset: { expires }, hidden: true }));
  const events = {};
  const page = { now: start, events, items };
  const addEventListener = (key, fn) => { events[key] = fn; };
  runInNewContext(script, {
    document: {
      addEventListener,
      querySelectorAll(selector) {
        assert.equal(selector, "[data-expires]");
        return items;
      },
    },
    window: { addEventListener },
    Date: { now: () => page.now, parse: Date.parse },
    clearTimeout: () => { delete page.timer; },
    setTimeout: (fn, delay) => { page.timer = { fn, delay }; },
  });
  return page;
}

test("each item expires at its own deadline on an open page", () => {
  const page = load("2026-12-14T07:01:00-05:00", "2026-12-14T07:02:00-05:00");
  assert.deepEqual(page.items.map(item => item.hidden), [false, false]);
  assert.equal(page.timer.delay, 60000);
  page.now += page.timer.delay;
  page.timer.fn();
  assert.deepEqual(page.items.map(item => item.hidden), [true, false]);
  assert.equal(page.timer.delay, 60000);
  page.now += page.timer.delay;
  page.timer.fn();
  assert.ok(page.items.every(item => item.hidden));
  assert.equal(page.timer, undefined);
});

test("cached pages keep expired and invalid instructions hidden", () => {
  const page = load("2026-12-13T19:00:00-05:00", "2026-12-14T07:00:00-05:00", "unknown");
  assert.ok(page.items.every(item => item.hidden));
  assert.equal(page.timer, undefined);
});

test("restoring a suspended page rechecks deadlines even if its timer never fired", () => {
  for (const event of ["pageshow", "visibilitychange"]) {
    const page = load("2027-04-01T08:00:00-04:00");
    assert.equal(page.items[0].hidden, false);
    assert.ok(page.timer.delay > 0 && page.timer.delay <= 2147483647);
    page.now = Date.parse("2027-04-01T12:00:00Z");
    page.events[event]();
    assert.equal(page.items[0].hidden, true);
    assert.equal(page.timer, undefined);
  }
});

test("a cached town page skips an expired notice and expires the others together", () => {
  const page = load("2026-12-13T12:00:00-05:00", "2026-12-18T15:00:00-05:00", "2026-12-18T15:00:00-05:00");
  assert.deepEqual(page.items.map(item => item.hidden), [true, false, false]);
  page.now = Date.parse("2026-12-18T20:00:00Z");
  page.timer.fn();
  assert.ok(page.items.every(item => item.hidden));
  assert.equal(page.timer, undefined);
});

test("seasonal beach pass status updates as cards retire on timer or tab resume", () => {
  const items = [
    { dataset: { expires: "2026-12-14T07:01:00-05:00" }, hidden: true },
    { dataset: { expires: "2026-12-14T07:02:00-05:00" }, hidden: true },
  ];
  const status = {
    dataset: {
      singular: "active seasonal listing.",
      plural: "active seasonal listings.",
      empty: "No active seasonal beach passes right now.",
    },
    textContent: "",
  };
  const events = {};
  const page = { now: start, events, items, status };
  const addEventListener = (key, fn) => { events[key] = fn; };
  runInNewContext(script, {
    document: {
      addEventListener,
      querySelectorAll(selector) {
        assert.equal(selector, "[data-expires]");
        return items;
      },
      querySelector(selector) {
        assert.equal(selector, "[data-expiry-status]");
        return status;
      },
    },
    window: { addEventListener },
    Date: { now: () => page.now, parse: Date.parse },
    clearTimeout: () => { delete page.timer; },
    setTimeout: (fn, delay) => { page.timer = { fn, delay }; },
  });
  assert.equal(status.textContent, "2 active seasonal listings.");
  page.now += 60000;
  page.timer.fn();
  assert.equal(status.textContent, "1 active seasonal listing.");
  assert.deepEqual(items.map(i => i.hidden), [true, false]);
  page.now += 60000;
  page.events.visibilitychange();
  assert.equal(status.textContent, "No active seasonal beach passes right now.");
  assert.ok(items.every(i => i.hidden));
  assert.equal(page.timer, undefined);
});
