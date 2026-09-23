import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { spawnSync } from "node:child_process";

const root = resolve(import.meta.dirname, "..");
for (const directory of [".cache", ".tmp", ".npm-cache", ".pnpm-cache", ".pnpm-store", ".pnpm-state"]) {
  mkdirSync(resolve(root, directory), { recursive: true });
}
const environment = {
  ...process.env,
  TEMP: resolve(root, ".tmp"),
  TMP: resolve(root, ".tmp"),
  XDG_CACHE_HOME: resolve(root, ".cache"),
  npm_config_cache: resolve(root, ".npm-cache"),
  pnpm_config_store_dir: resolve(root, ".pnpm-store"),
  pnpm_config_virtual_store_dir: resolve(root, "node_modules", ".pnpm"),
  PLAYWRIGHT_BROWSERS_PATH: resolve(root, ".cache", "playwright-browsers"),
};
const version = spawnSync("pnpm", ["--version"], { cwd: root, encoding: "utf8", env: environment, shell: process.platform === "win32" });
if (version.status !== 0 || version.stdout.trim() !== "11.19.0") {
  console.error("pnpm 11.19.0 is required.");
  process.exit(1);
}
const [command, ...commandArguments] = process.argv.slice(2);
if (!command) {
  console.error("A pnpm command is required.");
  process.exit(1);
}
const result = spawnSync(
  "pnpm",
  [command, ...commandArguments],
  { cwd: root, env: environment, stdio: "inherit", shell: process.platform === "win32" },
);
process.exit(result.status ?? 1);
