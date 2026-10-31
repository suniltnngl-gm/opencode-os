import * as fs from "node:fs";
import * as path from "node:path";
import {
  ProviderConfig,
  ProviderRegistryEntry,
  ProviderCapability,
} from "./types";

const PROVIDER_SCHEMA = {
  type: "object",
  required: ["providerId", "name", "capabilities"],
  properties: {
    providerId: { type: "string", minLength: 1, pattern: "^[a-z0-9-]+$" },
    name: { type: "string", minLength: 1 },
    capabilities: {
      type: "array",
      items: { type: "string" },
      minItems: 1,
      uniqueItems: true,
    },
    healthEndpoint: { type: "string", format: "uri" },
    timeoutMs: { type: "integer", minimum: 1000, maximum: 300000 },
    enabled: { type: "boolean" },
    priority: { type: "integer", minimum: 0 },
  },
  additionalProperties: false,
} as const;

const VALID_CAPABILITIES: ProviderCapability[] = [
  "bootstrap",
  "doctor",
  "repair",
  "start",
  "colab",
  "kaggle",
  "compute",
  "chat",
  "completion",
  "embedding",
];

export class ProviderRegistry {
  private providersDir: string;
  private entries: Map<string, ProviderRegistryEntry> = new Map();

  constructor(workingDir: string) {
    this.providersDir = path.join(workingDir, ".ai", "providers");
  }

  async initialize(): Promise<void> {
    if (!fs.existsSync(this.providersDir)) {
      fs.mkdirSync(this.providersDir, { recursive: true });
    }
    await this.loadAll();
  }

  private async loadAll(): Promise<void> {
    this.entries.clear();
    if (!fs.existsSync(this.providersDir)) return;

    const files = fs.readdirSync(this.providersDir).filter((f) => f.endsWith(".json"));
    for (const file of files) {
      try {
        const content = fs.readFileSync(path.join(this.providersDir, file), "utf8");
        const config = JSON.parse(content) as ProviderConfig;
        const validated = this.validate(config);
        const entry: ProviderRegistryEntry = {
          ...validated,
          registeredAt: validated.registeredAt ?? new Date().toISOString(),
          updatedAt: new Date().toISOString(),
        };
        this.entries.set(validated.providerId, entry);
      } catch (e) {
        console.warn(`Failed to load provider config ${file}: ${e}`);
      }
    }
  }

  private validate(config: ProviderConfig): ProviderConfig {
    // Required fields
    if (!config.providerId || typeof config.providerId !== "string") {
      throw new Error("providerId is required and must be a string");
    }
    if (!config.providerId.match(/^[a-z0-9-]+$/)) {
      throw new Error("providerId must contain only lowercase letters, numbers, and hyphens");
    }
    if (!config.name || typeof config.name !== "string") {
      throw new Error("name is required and must be a string");
    }
    if (!Array.isArray(config.capabilities) || config.capabilities.length === 0) {
      throw new Error("capabilities must be a non-empty array");
    }
    for (const cap of config.capabilities) {
      if (!VALID_CAPABILITIES.includes(cap as ProviderCapability)) {
        throw new Error(`Invalid capability: ${cap}. Valid: ${VALID_CAPABILITIES.join(", ")}`);
      }
    }

    // Optional fields with defaults
    const validated: ProviderConfig = {
      providerId: config.providerId,
      name: config.name,
      capabilities: config.capabilities,
      healthEndpoint: config.healthEndpoint,
      timeoutMs: config.timeoutMs ?? 30000,
      enabled: config.enabled ?? true,
      priority: config.priority ?? 0,
    };

    if (validated.healthEndpoint && !this.isValidUrl(validated.healthEndpoint)) {
      throw new Error("healthEndpoint must be a valid URI");
    }
    if (validated.timeoutMs !== undefined && (validated.timeoutMs < 1000 || validated.timeoutMs > 300000)) {
      throw new Error("timeoutMs must be between 1000 and 300000");
    }

    return validated;
  }

  private isValidUrl(url: string): boolean {
    try {
      new URL(url);
      return true;
    } catch {
      return false;
    }
  }

  register(config: ProviderConfig): ProviderRegistryEntry {
    const validated = this.validate(config);
    const now = new Date().toISOString();
    const existing = this.entries.get(validated.providerId);

    const entry: ProviderRegistryEntry = {
      ...validated,
      registeredAt: existing?.registeredAt ?? now,
      updatedAt: now,
    };

    this.entries.set(validated.providerId, entry);
    this.persist(entry);
    return entry;
  }

  unregister(providerId: string): boolean {
    const filePath = path.join(this.providersDir, `${providerId}.json`);
    if (fs.existsSync(filePath)) {
      fs.unlinkSync(filePath);
    }
    return this.entries.delete(providerId);
  }

  get(providerId: string): ProviderRegistryEntry | undefined {
    return this.entries.get(providerId);
  }

  list(): ProviderRegistryEntry[] {
    return Array.from(this.entries.values())
      .filter((e) => e.enabled !== false)
      .sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0));
  }

  listAll(): ProviderRegistryEntry[] {
    return Array.from(this.entries.values())
      .sort((a, b) => (b.priority ?? 0) - (a.priority ?? 0));
  }

  has(providerId: string): boolean {
    return this.entries.has(providerId);
  }

  private persist(entry: ProviderRegistryEntry): void {
    const filePath = path.join(this.providersDir, `${entry.providerId}.json`);
    const { registeredAt, updatedAt, ...config } = entry;
    fs.writeFileSync(filePath, JSON.stringify(config, null, 2));
  }

  async reload(): Promise<void> {
    await this.loadAll();
  }
}

export function createProviderRegistry(workingDir: string): ProviderRegistry {
  return new ProviderRegistry(workingDir);
}