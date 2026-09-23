import { defineConfig, devices } from "@playwright/test";
import { realpathSync, statSync } from "node:fs";
import { isAbsolute, relative, resolve, sep } from "node:path";

function isContained(root: string, candidate: string): boolean {
  const suffix = relative(root, candidate);
  return suffix !== ".." && !suffix.startsWith(`..${sep}`) && !isAbsolute(suffix);
}

export function projectLocalBrowserExecutable(
  configured: string | undefined = process.env.PLAYWRIGHT_EXECUTABLE_PATH,
): string | undefined {
  if (configured === undefined) return undefined;

  try {
    const projectRoot = realpathSync(import.meta.dirname);
    const cacheRoot = realpathSync(resolve(projectRoot, ".cache", "playwright-browsers"));
    const executable = realpathSync(configured);
    if (
      !isContained(projectRoot, cacheRoot) ||
      !isContained(cacheRoot, executable) ||
      !statSync(executable).isFile()
    ) {
      throw new Error("outside project-local browser cache");
    }
    return executable;
  } catch {
    throw new Error(
      "PLAYWRIGHT_EXECUTABLE_PATH must be a regular file under the project-local browser cache",
    );
  }
}

const executablePath = projectLocalBrowserExecutable();

export default defineConfig({
  testDir: "./e2e",
  outputDir: ".tmp/playwright/results",
  fullyParallel: true,
  forbidOnly: true,
  retries: 0,
  reporter: [["html", { outputFolder: ".tmp/playwright/report", open: "never" }], ["list"]],
  use: {
    baseURL: "http://127.0.0.1:4173",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "off",
    ...(executablePath ? { launchOptions: { executablePath } } : {}),
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
  ],
  webServer: {
    command: "node scripts/local-tool.mjs vite preview --host 127.0.0.1 --port 4173",
    url: "http://127.0.0.1:4173",
    reuseExistingServer: false,
    timeout: 30_000,
  },
});
