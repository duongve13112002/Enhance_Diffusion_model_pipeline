export const RUNTIME_CONFIG_SCHEMA = "curator-runtime-v1";

export interface CuratorFeatures {
  assetRegions: boolean;
  conflicts: boolean;
  index: boolean;
  retrieval: boolean;
  bundles: boolean;
  auditHistory: boolean;
}

export interface RuntimeConfig {
  schemaVersion: typeof RUNTIME_CONFIG_SCHEMA;
  apiBasePath: string;
  gatewayRequired: boolean;
  maxPayloadBytes: number;
  requestTimeoutMs: number;
  pageSize: number;
  retrievalDefaultLimit: number;
  retrievalMaxLimit: number;
  features: CuratorFeatures;
}

export class RuntimeConfigError extends Error {
  constructor(message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = "RuntimeConfigError";
  }
}

const CONFIG_KEYS = new Set([
  "schemaVersion",
  "apiBasePath",
  "gatewayRequired",
  "maxPayloadBytes",
  "requestTimeoutMs",
  "pageSize",
  "retrievalDefaultLimit",
  "retrievalMaxLimit",
  "features",
]);
const FEATURE_KEYS = new Set([
  "assetRegions",
  "conflicts",
  "index",
  "retrieval",
  "bundles",
  "auditHistory",
]);
const FORBIDDEN_KEY = /(secret|token|password|credential|api[_-]?key)/iu;
const MIN_PAYLOAD_BYTES = 1_024;
const MAX_PAYLOAD_BYTES = 16 * 1_024 * 1_024;
const MIN_TIMEOUT_MS = 100;
const MAX_TIMEOUT_MS = 120_000;
const MAX_PAGE_SIZE = 100;

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function rejectForbiddenKeys(value: unknown): void {
  if (Array.isArray(value)) {
    value.forEach(rejectForbiddenKeys);
    return;
  }
  if (!isObject(value)) return;
  for (const [key, nested] of Object.entries(value)) {
    if (FORBIDDEN_KEY.test(key)) {
      throw new RuntimeConfigError("Runtime configuration contains a forbidden secret field.");
    }
    rejectForbiddenKeys(nested);
  }
}

function requireExactKeys(value: Record<string, unknown>, expected: Set<string>, label: string): void {
  const keys = Object.keys(value);
  if (keys.length !== expected.size || keys.some((key) => !expected.has(key))) {
    throw new RuntimeConfigError(`${label} contains missing or unknown fields.`);
  }
}

export function validateSameOriginPath(value: unknown, label: string): string {
  if (typeof value !== "string" || value.length < 2 || value.length > 200) {
    throw new RuntimeConfigError(`${label} must be a bounded same-origin path.`);
  }
  let decoded: string;
  try {
    decoded = decodeURIComponent(value);
  } catch {
    throw new RuntimeConfigError(`${label} contains invalid path encoding.`);
  }
  if (!value.startsWith("/") || value.startsWith("//") || value.includes("\\") || decoded.startsWith("//") || /[\\?#]/u.test(decoded)) {
    throw new RuntimeConfigError(`${label} must be a same-origin absolute path.`);
  }
  if (decoded.split("/").some((segment) => segment === "." || segment === "..")) {
    throw new RuntimeConfigError(`${label} contains a forbidden path segment.`);
  }
  const parsed = new URL(value, "https://curator.invalid");
  if (
    parsed.origin !== "https://curator.invalid" ||
    parsed.username ||
    parsed.password ||
    parsed.search ||
    parsed.hash ||
    parsed.pathname.split("/").includes("..")
  ) {
    throw new RuntimeConfigError(`${label} contains a forbidden locator component.`);
  }
  return parsed.pathname.replace(/\/$/u, "");
}

function requireInteger(value: unknown, minimum: number, maximum: number, label: string): number {
  if (!Number.isInteger(value) || typeof value !== "number" || value < minimum || value > maximum) {
    throw new RuntimeConfigError(`${label} is outside its allowed range.`);
  }
  return value;
}

export function parseRuntimeConfig(value: unknown): RuntimeConfig {
  rejectForbiddenKeys(value);
  if (!isObject(value)) throw new RuntimeConfigError("Runtime configuration must be an object.");
  requireExactKeys(value, CONFIG_KEYS, "Runtime configuration");
  if (value.schemaVersion !== RUNTIME_CONFIG_SCHEMA) {
    throw new RuntimeConfigError("Runtime configuration schema is unsupported.");
  }
  if (typeof value.gatewayRequired !== "boolean") {
    throw new RuntimeConfigError("gatewayRequired must be boolean.");
  }
  if (!isObject(value.features)) {
    throw new RuntimeConfigError("features must be an object.");
  }
  requireExactKeys(value.features, FEATURE_KEYS, "Feature configuration");
  for (const [name, enabled] of Object.entries(value.features)) {
    if (typeof enabled !== "boolean") {
      throw new RuntimeConfigError(`Feature flag ${name} must be boolean.`);
    }
  }
  const retrievalMaxLimit = requireInteger(value.retrievalMaxLimit, 1, MAX_PAGE_SIZE, "retrievalMaxLimit");
  const retrievalDefaultLimit = requireInteger(value.retrievalDefaultLimit, 1, retrievalMaxLimit, "retrievalDefaultLimit");
  return {
    schemaVersion: RUNTIME_CONFIG_SCHEMA,
    apiBasePath: validateSameOriginPath(value.apiBasePath, "apiBasePath"),
    gatewayRequired: value.gatewayRequired,
    maxPayloadBytes: requireInteger(
      value.maxPayloadBytes,
      MIN_PAYLOAD_BYTES,
      MAX_PAYLOAD_BYTES,
      "maxPayloadBytes",
    ),
    requestTimeoutMs: requireInteger(
      value.requestTimeoutMs,
      MIN_TIMEOUT_MS,
      MAX_TIMEOUT_MS,
      "requestTimeoutMs",
    ),
    pageSize: requireInteger(value.pageSize, 1, MAX_PAGE_SIZE, "pageSize"),
    retrievalDefaultLimit,
    retrievalMaxLimit,
    features: {
      assetRegions: value.features.assetRegions as boolean,
      conflicts: value.features.conflicts as boolean,
      index: value.features.index as boolean,
      retrieval: value.features.retrieval as boolean,
      bundles: value.features.bundles as boolean,
      auditHistory: value.features.auditHistory as boolean,
    },
  };
}

function runtimeConfigPath(documentRef: Document): string {
  const configured = documentRef
    .querySelector<HTMLMetaElement>('meta[name="runtime-config-path"]')
    ?.content.trim();
  return validateSameOriginPath(configured || "/runtime-config.json", "runtime config path");
}

export async function loadRuntimeConfig(
  fetchImpl: typeof fetch = fetch,
  documentRef: Document = document,
): Promise<RuntimeConfig> {
  const response = await fetchImpl(runtimeConfigPath(documentRef), {
    credentials: "same-origin",
    headers: { Accept: "application/json" },
    method: "GET",
    redirect: "error",
  });
  if (!response.ok) {
    throw new RuntimeConfigError("Public runtime configuration is unavailable.");
  }
  let payload: unknown;
  try {
    payload = await response.json();
  } catch (error) {
    throw new RuntimeConfigError("Public runtime configuration is not valid JSON.", {
      cause: error,
    });
  }
  return parseRuntimeConfig(payload);
}
