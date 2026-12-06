"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

class Element {
  constructor(tag) {
    this.tag = tag;
    this.children = [];
    this.value = "";
  }
  append(...children) {
    this.children.push(...children);
    if (this.tag === "select" && !this.value) this.value = children[0].textContent;
  }
  addEventListener() {}
}

async function test() {
  const page = fs.readFileSync(process.argv[2], "utf8");
  const script = page.match(/<script[^>]*>([\s\S]+?)<\/script>/)[1];
  const calls = [];
  const context = vm.createContext({
    document: {
      createElement: (tag) => new Element(tag),
      getElementById: () => new Element("div"),
    },
    fetch: async (path, init) => {
      if (path === "/api/profiles") return new Promise(() => {});
      calls.push([path, init.method]);
      return {
        ok: true,
        json: async () => ({
          label: {verdict: "fail", criteria: {T4: "pass", T5: "fail"}, note: "preserve old label"},
        }),
      };
    },
  });
  vm.runInContext(script, context);
  const form = vm.runInContext('labelForm("stage-1")', context);
  await new Promise(setImmediate);
  assert.deepEqual(calls, [["/api/labels/stage-1/case-1", "GET"]]);
  assert.deepEqual(form.children.filter((node) => node.tag === "select").map((node) => node.value),
    ["fail", "pass", "fail", "na"]);
  assert.equal(form.children.find((node) => node.tag === "input").value, "preserve old label");
}

test().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
