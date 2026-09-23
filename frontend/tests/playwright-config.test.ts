import { mkdirSync, mkdtempSync, realpathSync, rmdirSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { afterEach, expect, test } from "vitest";

import { projectLocalBrowserExecutable } from "../playwright.config";

const browserCache = resolve(import.meta.dirname, "..", ".cache", "playwright-browsers");
const temporaryDirectories: string[] = [];

afterEach(() => {
  for (const directory of temporaryDirectories.splice(0)) {
    rmSync(join(directory, "browser.exe"), { force: true });
    rmdirSync(directory);
  }
});

test("accepts only a real project-local browser-cache file", () => {
  mkdirSync(browserCache, { recursive: true });
  const directory = mkdtempSync(join(browserCache, "test-browser-"));
  temporaryDirectories.push(directory);
  const browser = join(directory, "browser.exe");
  writeFileSync(browser, "test-owned browser path fixture");

  expect(projectLocalBrowserExecutable(browser)).toBe(realpathSync(browser));
});

test("rejects an empty, missing or external browser override", () => {
  expect(() => projectLocalBrowserExecutable("")).toThrow(/project-local browser cache/u);
  expect(() => projectLocalBrowserExecutable(join(browserCache, "missing.exe"))).toThrow(
    /project-local browser cache/u,
  );
  expect(() => projectLocalBrowserExecutable(process.execPath)).toThrow(
    /project-local browser cache/u,
  );
  expect(() => projectLocalBrowserExecutable(resolve(import.meta.dirname, "..", "package.json"))).toThrow(
    /project-local browser cache/u,
  );
});
