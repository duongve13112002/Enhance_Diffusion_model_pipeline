"use strict";
// Runs the page's own script over a small element double: what the restore control sends, when it
// is shown, and what the page says about the result or a refusal (decisions 1211 and 1212).
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.handlers = {};
    this.value = "";
    this.hidden = false;
    this.textContent = "";
    this.files = [];
  }
  append(...children) {
    this.children.push(...children);
  }
  replaceChildren(...children) {
    this.children = children;
    const first = children[0];
    if (this.tag === "select" && first) this.value = first.value || first.textContent;
  }
  addEventListener(name, handler) {
    this.handlers[name] = handler;
  }
}

function text(node) {
  return typeof node === "string" ? node : node.textContent + node.children.map(text).join("");
}

const PROFILE = {
  profile_id: "p", label: "p", flows: ["generation", "edit", "generate_edit"], ready: true,
  paid: null, max_reference_images: 0, reference_cloud_comparison: false, restore_choice_refused: false,
};

async function open(page, profile, refusal) {
  const byId = {keepUnchanged: new Element("select")};
  const sent = [];
  const context = vm.createContext({
    document: {
      createElement: (tag) => new Element(tag),
      createTextNode: (value) => String(value),
      getElementById: (id) => {
        byId[id] ??= new Element(["profile", "flow"].includes(id) ? "select" : "div");
        return byId[id];
      },
    },
    clearTimeout: () => {},
    setTimeout: () => 0,
    fetch: async (path, init) => {
      const reply = (ok, status, data) => ({ok, status, json: async () => data});
      if (path === "/api/profiles") {
        return reply(true, 200, {profiles: [profile], limits: {accepted_image_media_types: ["image/png"]}});
      }
      if (path === "/api/runs" && init.method === "POST") {
        sent.push(JSON.parse(init.body));
        return refusal ? reply(false, 422, {error: refusal}) : reply(true, 202, {run_id: "ui-1"});
      }
      if (path === "/api/runs") return reply(true, 200, {runs: []});
      return reply(true, 200, {run_id: "ui-1", state: "completed", stages: [], inputs: []});
    },
  });
  vm.runInContext(page.match(/<script[^>]*>([\s\S]+?)<\/script>/)[1], context);
  await new Promise(setImmediate);
  return {
    byId,
    sent,
    call: (source) => vm.runInContext(source, context),
    flow(name) {
      byId.flow.value = name;
      byId.flow.handlers.change();
    },
    async start(choice) {
      byId.keepUnchanged.value = choice;
      await byId.start.handlers.click();
      return sent[sent.length - 1];
    },
  };
}

async function test() {
  const page = fs.readFileSync(process.argv[2], "utf8");
  const ui = await open(page, PROFILE);

  // Shown on every form that starts an edit, and only there.
  for (const [flow, hidden] of [["generation", true], ["edit", false], ["generate_edit", false]]) {
    ui.flow(flow);
    assert.equal(ui.byId.restoreRow.hidden, hidden, flow);
  }

  // Three states: nothing chosen sends no key, so the profile decides.
  assert.ok(!("keep_unchanged" in (await ui.start(""))));
  assert.equal((await ui.start("on")).keep_unchanged, true);
  assert.equal((await ui.start("off")).keep_unchanged, false);
  ui.flow("generation");
  assert.ok(!("keep_unchanged" in (await ui.start("on"))));

  // The note beside the control names both effects.
  const row = page.match(/<div id="restoreRow"[\s\S]+?<\/div>/)[0];
  assert.match(row, /as much of the source picture as possible/);
  assert.match(row, /light, tone, weather\) may be lost/);
  assert.match(row, /returns the picture as the model painted it/);

  // The result line follows the service's own record.
  const say = (record) => ui.call("restoreText(" + JSON.stringify(record) + ")");
  const record = {requested: null, effective: true, restored_fraction: 0.4321, skip_reason: null};
  assert.equal(say(record), "on (the profile decided). 43.2 % of the picture was put back from the source.");
  assert.match(say({...record, requested: true}), /^on \(your choice\)/);
  const off = {...record, effective: false, restored_fraction: 0};
  assert.match(say({...off, requested: false, skip_reason: "requested_off"}), /^off \(your choice\)\./);
  assert.match(say({...off, skip_reason: "global_edit"}),
    /^off \(the profile decided: this counts as a whole-picture edit\)\./);
  assert.match(say({...off, skip_reason: "disabled"}), /^off \(the profile decided\)\./);
  assert.match(say({...record, skip_reason: "canvas_mismatch"}), /could not run \(canvas_mismatch\)/);
  // A composite is named, and the picture is called "as painted" only where the raw one was delivered.
  for (const requested of [null, true]) {
    const composited = say({...record, requested, restored_fraction: 0, skip_reason: "deterministic_composite"});
    assert.match(composited, /^done by the composite \((the profile decided|your choice)\)/);
    assert.doesNotMatch(composited, /as the model painted/);
  }
  assert.doesNotMatch(say(record), /as the model painted/);
  assert.match(say({...off, requested: false, skip_reason: "requested_off"}), /as the model painted it/);
  assert.equal(say(null), "not reported by the service for this stage");
  const stage = {kind: "edit", outcome: "passed", state: "completed", run_id: "ui-1-e", images: [],
    route: "correction", reason_codes: [], details: {keep_unchanged: record}};
  const block = (value) => text(ui.call("stageBlock({}, " + JSON.stringify(value) + ")"));
  assert.match(block(stage), /Keep unchanged parts: on \(the profile decided\)\. 43\.2 %/);
  assert.doesNotMatch(block({...stage, kind: "generation"}), /Keep unchanged parts/);
  assert.match(block({...stage, reason_codes: ["keep_unchanged_override_refused"]}), /does not let a request turn/);
  assert.match(block({...stage, reason_codes: ["keep_unchanged_off_refused_by_composite"]}),
    /keep_unchanged_off_refused_by_composite: this edit changes only a part/);
  assert.match(block({...stage, reason_codes: ["edit_round_keep_unchanged_off_refused"]}),
    /the one from before that repair/);
  assert.match(row, /refuses off for a local or masked edit/);

  // A refusal is shown with its reason, before and after the start.
  const refusing = await open(page, {...PROFILE, restore_choice_refused: true}, "keep_unchanged_override_refused");
  assert.equal(refusing.byId.restoreRefused.hidden, false);
  assert.equal(ui.byId.restoreRefused.hidden, true);
  refusing.flow("generate_edit");
  await refusing.start("off");
  assert.match(refusing.byId.startMsg.textContent, /^keep_unchanged_override_refused: this profile does not let/);
  const composite = await open(page, PROFILE, "keep_unchanged_off_refused_by_composite");
  composite.flow("generate_edit");
  await composite.start("off");
  assert.match(composite.byId.startMsg.textContent,
    /^keep_unchanged_off_refused_by_composite: .*"off" cannot be honoured\. Nothing was edited\./);
}

test().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
