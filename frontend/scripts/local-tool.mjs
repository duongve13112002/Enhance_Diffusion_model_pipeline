import { existsSync, mkdirSync } from "node:fs";
import { spawnSync } from "node:child_process";
import { resolve } from "node:path";

const [tool, ...args] = process.argv.slice(2);
if (!tool || !/^[a-z0-9-]+$/u.test(tool)) {
  process.stderr.write("A local package binary name is required.\n");
  process.exit(2);
}

const root = resolve(import.meta.dirname, "..");
const localDirectories = [
  ".cache",
  ".cache/playwright-browsers",
  ".npm-cache",
  ".pnpm-cache",
  ".pnpm-state",
  ".pnpm-store",
  ".tmp",
];
for (const directory of localDirectories) {
  mkdirSync(resolve(root, directory), { recursive: true });
}

const executable = resolve(root, "node_modules", ".bin", `${tool}${process.platform === "win32" ? ".cmd" : ""}`);
if (!existsSync(executable)) {
  process.stderr.write(`Missing project-local dependency binary: ${tool}. Run the documented project-local install first.\n`);
  process.exit(3);
}

const temporaryDirectory = resolve(root, ".tmp");
const result = spawnSync(executable, args, {
  cwd: root,
  env: {
    ...process.env,
    PLAYWRIGHT_BROWSERS_PATH: resolve(root, ".cache", "playwright-browsers"),
    TEMP: temporaryDirectory,
    TMP: temporaryDirectory,
    TMPDIR: temporaryDirectory,
    XDG_CACHE_HOME: resolve(root, ".cache", "xdg"),
    npm_config_cache: resolve(root, ".npm-cache"),
  },
  stdio: "inherit",
  shell: process.platform === "win32",
});

if (result.error) {
  process.stderr.write("The project-local tool could not be started.\n");
  process.exit(4);
}
process.exit(result.status ?? 1);
