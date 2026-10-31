import { describe, it, expect, beforeEach, afterEach } from "vitest";
import * as fs from "node:fs";
import * as path from "node:path";
import * as os from "node:os";
import { ProviderRegistry, createProviderRegistry } from "../providers/registry";
import { ProviderConfig, ProviderCapability } from "../providers/types";

function createTempDir(): string {
  return fs.mkdtempSync(path.join(os.tmpdir(), "opencode-provider-test-"));
}

function cleanupTempDir(dir: string): void {
  fs.rmSync(dir, { recursive: true, force: true });
}

function validConfig(overrides: Partial<ProviderConfig> = {}): ProviderConfig {
  return {
    providerId: "test-provider",
    name: "Test Provider",
    capabilities: ["chat", "completion"],
    healthEndpoint: "https://api.test.com/health",
    timeoutMs: 30000,
    enabled: true,
    priority: 10,
    ...overrides,
  };
}

describe("providers/registry", () => {
  let tempDir: string;
  let registry: ProviderRegistry;

  beforeEach(async () => {
    tempDir = createTempDir();
    registry = createProviderRegistry(tempDir);
    await registry.initialize();
  });

  afterEach(() => {
    cleanupTempDir(tempDir);
  });

  it("initializes without error", async () => {
    await expect(registry.initialize()).resolves.not.toThrow();
  });

  it("registers a valid provider", () => {
    const config = validConfig();
    const entry = registry.register(config);

    expect(entry.providerId).toBe("test-provider");
    expect(entry.name).toBe("Test Provider");
    expect(entry.capabilities).toEqual(["chat", "completion"]);
    expect(entry.timeoutMs).toBe(30000);
    expect(entry.enabled).toBe(true);
    expect(entry.priority).toBe(10);
    expect(entry.registeredAt).toBeDefined();
    expect(entry.updatedAt).toBeDefined();
  });

  it("persists provider to .ai/providers/", () => {
    const config = validConfig({ providerId: "persist-test" });
    registry.register(config);

    const filePath = path.join(tempDir, ".ai", "providers", "persist-test.json");
    expect(fs.existsSync(filePath)).toBe(true);

    const content = JSON.parse(fs.readFileSync(filePath, "utf8"));
    expect(content.providerId).toBe("persist-test");
    expect(content.name).toBe("Test Provider");
  });

  it("rejects invalid providerId (uppercase)", () => {
    expect(() => registry.register(validConfig({ providerId: "TestProvider" }))).toThrow(
      /providerId must contain only lowercase/
    );
  });

  it("rejects invalid providerId (special chars)", () => {
    expect(() => registry.register(validConfig({ providerId: "test_provider" }))).toThrow(
      /providerId must contain only lowercase/
    );
  });

  it("rejects missing name", () => {
    expect(() => registry.register(validConfig({ name: "" }))).toThrow(/name is required/);
  });

  it("rejects empty capabilities", () => {
    expect(() => registry.register(validConfig({ capabilities: [] }))).toThrow(
      /capabilities must be a non-empty array/
    );
  });

  it("rejects invalid capability", () => {
    expect(() => registry.register(validConfig({ capabilities: ["invalid-cap"] }))).toThrow(
      /Invalid capability: invalid-cap/
    );
  });

  it("rejects invalid healthEndpoint", () => {
    expect(() => registry.register(validConfig({ healthEndpoint: "not-a-url" }))).toThrow(
      /healthEndpoint must be a valid URI/
    );
  });

  it("rejects timeoutMs out of range", () => {
    expect(() => registry.register(validConfig({ timeoutMs: 500 }))).toThrow(
      /timeoutMs must be between 1000 and 300000/
    );
    expect(() => registry.register(validConfig({ timeoutMs: 500000 }))).toThrow(
      /timeoutMs must be between 1000 and 300000/
    );
  });

  it("applies defaults for optional fields", () => {
    const config = { providerId: "defaults", name: "Defaults", capabilities: ["chat"] };
    const entry = registry.register(config);

    expect(entry.timeoutMs).toBe(30000);
    expect(entry.enabled).toBe(true);
    expect(entry.priority).toBe(0);
    expect(entry.healthEndpoint).toBeUndefined();
  });

  it("retrieves registered provider", () => {
    registry.register(validConfig({ providerId: "get-test" }));
    const entry = registry.get("get-test");

    expect(entry).toBeDefined();
    expect(entry?.providerId).toBe("get-test");
  });

  it("returns undefined for missing provider", () => {
    expect(registry.get("missing")).toBeUndefined();
  });

  it("lists enabled providers sorted by priority", () => {
    registry.register(validConfig({ providerId: "low", priority: 1 }));
    registry.register(validConfig({ providerId: "high", priority: 100 }));
    registry.register(validConfig({ providerId: "medium", priority: 50, enabled: true }));

    const list = registry.list();
    expect(list.map((e) => e.providerId)).toEqual(["high", "medium", "low"]);
  });

  it("excludes disabled providers from list()", () => {
    registry.register(validConfig({ providerId: "enabled", enabled: true }));
    registry.register(validConfig({ providerId: "disabled", enabled: false }));

    const list = registry.list();
    expect(list.map((e) => e.providerId)).toEqual(["enabled"]);
  });

  it("includes disabled providers in listAll()", () => {
    registry.register(validConfig({ providerId: "enabled", enabled: true }));
    registry.register(validConfig({ providerId: "disabled", enabled: false }));

    const all = registry.listAll();
    expect(all.map((e) => e.providerId).sort()).toEqual(["disabled", "enabled"]);
  });

  it("unregisters provider and removes file", () => {
    registry.register(validConfig({ providerId: "to-delete" }));
    expect(registry.has("to-delete")).toBe(true);

    const filePath = path.join(tempDir, ".ai", "providers", "to-delete.json");
    expect(fs.existsSync(filePath)).toBe(true);

    const result = registry.unregister("to-delete");
    expect(result).toBe(true);
    expect(registry.has("to-delete")).toBe(false);
    expect(fs.existsSync(filePath)).toBe(false);
  });

  it("returns false when unregistering missing provider", () => {
    expect(registry.unregister("missing")).toBe(false);
  });

  it("is idempotent - register same provider twice updates entry", async () => {
    registry.register(validConfig({ providerId: "update", name: "Original" }));
    const first = registry.get("update");
    expect(first?.name).toBe("Original");

    // Small delay to ensure different timestamp
    await new Promise((r) => setTimeout(r, 10));
    registry.register(validConfig({ providerId: "update", name: "Updated" }));
    const second = registry.get("update");
    expect(second?.name).toBe("Updated");
    expect(second?.updatedAt).not.toBe(first?.updatedAt);
  });

  it("reloads from disk", async () => {
    registry.register(validConfig({ providerId: "reload-test", name: "Original" }));

    const newRegistry = createProviderRegistry(tempDir);
    await newRegistry.initialize();

    const entry = newRegistry.get("reload-test");
    expect(entry).toBeDefined();
    expect(entry?.name).toBe("Original");
  });

  it("ignores corrupted JSON files on load", async () => {
    const providersDir = path.join(tempDir, ".ai", "providers");
    fs.writeFileSync(path.join(providersDir, "corrupt.json"), "{ invalid json }");

    const newRegistry = createProviderRegistry(tempDir);
    await expect(newRegistry.initialize()).resolves.not.toThrow();
  });
});