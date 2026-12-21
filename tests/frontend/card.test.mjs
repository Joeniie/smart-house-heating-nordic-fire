// Node's built-in test runner; the card module only needs a few DOM globals.
import assert from "node:assert/strict";
import { test } from "node:test";

class FakeElement {
  attachShadow() { this.shadowRoot = { innerHTML: "", querySelector: () => null, querySelectorAll: () => [] }; return this.shadowRoot; }
  addEventListener() {}
  dispatchEvent() { return true; }
}
const registry = new Map();
globalThis.HTMLElement = FakeElement;
globalThis.customElements = { get: (name) => registry.get(name), define: (name, cls) => registry.set(name, cls) };
globalThis.window = globalThis;
globalThis.CustomEvent = class CustomEvent { constructor(type, init) { this.type = type; Object.assign(this, init); } };

const card = await import("../../custom_components/smart_house_heating_nordic_fire/frontend/smart-house-heating-card.js");
const TEXT = {
  recovery: "recovery", pelletWait: "wait", fallback: "fallback", pelletBlocked: "blocked {status}",
  guardCycle: "cycle", guardMargin: "margin", dwell: "dwell", controlled: "controlled", advice: "advice", paused: "paused",
};
const HOUR = 3600000;

function slots(now, strategies) {
  const start = Math.floor(now / HOUR) * HOUR;
  return strategies.map((strategy, index) => ({
    start: new Date(start + index * HOUR).toISOString(),
    end: new Date(start + (index + 1) * HOUR).toISOString(),
    strategy,
  }));
}

test("registers the card and its editor", () => {
  assert.ok(registry.get("smart-house-heating-card"));
  assert.ok(registry.get("smart-house-heating-card-editor"));
  assert.ok(window.customCards.some((item) => item.type === "smart-house-heating-card"));
});

test("escapes HTML", () => {
  assert.equal(card.escapeHTML(`<a href="x">'&'</a>`), "&lt;a href=&quot;x&quot;&gt;&#39;&amp;&#39;&lt;/a&gt;");
});

test("accepts a fresh contiguous plan and rejects stale or broken plans", () => {
  const now = Date.now();
  const attributes = { status: "ready", generated_at: new Date(now).toISOString(), max_data_age_minutes: 60, slots: slots(now, ["hp", "gas"]) };
  assert.equal(card.normalizePlan({ state: "2", attributes }, now).valid, true);
  assert.equal(card.normalizePlan({ state: "2", attributes: { ...attributes, generated_at: new Date(now - 2 * HOUR).toISOString() } }, now).reason, "stale_plan");
  const gap = slots(now, ["hp", "gas"]); gap[1] = slots(now + HOUR, ["x", "gas"])[1];
  assert.equal(card.normalizePlan({ state: "2", attributes: { ...attributes, slots: gap } }, now).reason, "invalid_slots");
  assert.equal(card.normalizePlan({ state: "unavailable", attributes }, now).reason, "missing_entity");
});

test("builds switch moments only at strategy changes", () => {
  const plan = slots(Date.now(), ["hp", "hp", "gas", "hybrid"]);
  const events = card.buildSwitches(plan);
  assert.deepEqual(events.map((event) => [event.from, event.to]), [["hp", "gas"], ["gas", "hybrid"]]);
});

test("control is only ready with an unexpired autonomous readiness report", () => {
  const now = Date.now();
  const control = { mode: "autonomous", autonomous_confirmed: true, readiness: { ready: true, issues: [], checked_at: new Date(now).toISOString(), expires_at: new Date(now + 60000).toISOString() } };
  assert.equal(card.controlReady({ control }, now), true);
  assert.equal(card.controlReady({ control: { ...control, mode: "advice" } }, now), false);
  assert.equal(card.controlReady({ control }, now + 120000), false);
});

test("explains why automatic control holds or waits", () => {
  assert.equal(card.controlStatusLabel(TEXT, { status: "controlled", switch_guard: "switch_margin" }, true), "margin");
  assert.equal(card.controlStatusLabel(TEXT, { status: "controlled", switch_guard: "pellet_min_cycle" }, true), "cycle");
  assert.equal(card.controlStatusLabel(TEXT, { status: "pellet_shutdown_requested_wait_for_sensor_off" }, false), "wait");
  assert.equal(card.controlStatusLabel(TEXT, { status: "controlled", pellet_interlock: "waiting_for_pellet_off_shutting_down" }, true), "wait");
  assert.equal(card.controlStatusLabel(TEXT, { status: "controlled", pellet_interlock: "pellet_status_standby" }, true), "blocked STANDBY");
  assert.equal(card.controlStatusLabel(TEXT, { status: "controlled", pellet_interlock: "pellet_status_off" }, true), "controlled");
  assert.equal(card.controlStatusLabel(TEXT, { status: "advisory" }, false), "advice");
  assert.equal(card.controlStatusLabel(TEXT, { status: "unsafe_entity" }, false), "paused");
});

test("validates card configuration", () => {
  assert.deepEqual(card.validateCardConfig({ type: "x", entity: "sensor.plan", extra: 1 }), { show_control: false, type: "x", entity: "sensor.plan" });
  assert.throws(() => card.validateCardConfig({ entity: "light.x" }));
  assert.throws(() => card.validateCardConfig({ entity: "sensor.plan", control_entity: "light.x" }));
});

test("cost bars are stacked per source in their own colours", () => {
  const segments = card.costSegments({ total_eur: 0.36, sources: { hp: 0.27, gas: 0.09 } }, 0.36);
  assert.deepEqual(segments.map((part) => part.kind), ["hp", "gas"]);
  assert.ok(Math.abs(segments[0].pct - 75) < 1e-9);
  assert.ok(Math.abs(segments[1].pct - 25) < 1e-9);
  const half = card.costSegments({ total_eur: 0.18, sources: { hp: 0, gas: 0.18 } }, 0.36);
  assert.deepEqual(half.map((part) => [part.kind, part.pct]), [["gas", 50]]);
  assert.deepEqual(card.costSegments({ total_eur: 0, sources: { hp: 0, gas: 0 } }, 0.36), []);
  assert.deepEqual(card.costSegments(undefined, 0.36), []);
  // Older records without a split still show their total.
  assert.deepEqual(card.costSegments({ total_eur: 0.36 }, 0.36), [{ kind: "hp", pct: 100 }]);
});

test("learning summary explains the factor and whether it is reliable", () => {
  const early = card.learningSummary({ factor: 0.56, enabled: true, learned_hours: 6, hours_needed: 24 }, true);
  assert.equal(early.value, 56);
  assert.match(early.meaning, /44% minder stroom/);
  assert.match(early.status, /Nog aan het leren \(6 van 24 uur\)/);
  assert.equal(early.learning, true);
  const done = card.learningSummary({ factor: 1.2, enabled: true, learned_hours: 30 }, false);
  assert.match(done.meaning, /20% more/);
  assert.match(done.status, /Reliable/);
  assert.match(card.learningSummary({ factor: 1.02, enabled: false, learned_hours: 3 }, true).status, /Leren staat uit/);
  assert.match(card.learningSummary({ factor: 1, enabled: true, learned_hours: 0 }, true).meaning, /Nog geen uren/);
  assert.equal(card.learningSummary(null, true), null);
});

test("day bags fall back to pellet cost divided by the bag price", () => {
  assert.equal(card.dayBags({ pellet_bags: 0.5, sources: { gas: 9 } }, 6), 0.5);
  assert.equal(card.dayBags({ sources: { gas: 1.3 } }, 6.5), 0.2);
  assert.equal(card.dayBags({ sources: { gas: 1.3 } }, null), 0);
  assert.equal(card.dayBags(undefined, 6.5), 0);
});
