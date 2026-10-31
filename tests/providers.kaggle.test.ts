import { describe, it, expect, beforeEach, afterEach } from "vitest";
import * as fs from "node:fs";
import * as path from "node:path";
import * as os from "node:os";
import { KaggleAdapter, ProviderRegistry } from "../providers";

describe("Kaggle Compute Adapter & Federation Governance", () => {
  let adapter: KaggleAdapter;
  let tempDir: string;

  beforeEach(() => {
    tempDir = fs.mkdtempSync(path.join(os.tmpdir(), "opencode-kaggle-test-"));
    adapter = new KaggleAdapter(); // No credentials by default
  });

  afterEach(() => {
    fs.rmSync(tempDir, { recursive: true, force: true });
  });

  it("exposes valid provider configuration with compute and kaggle capabilities", () => {
    const config = adapter.getConfig();
    expect(config.providerId).toBe("kaggle");
    expect(config.capabilities).toContain("kaggle");
    expect(config.capabilities).toContain("compute");
    expect(config.enabled).toBe(true);
  });

  it("treats unknown quotas as 'unknown' when provider access is unverified", async () => {
    const unauthenticatedAdapter = new KaggleAdapter({});
    expect(unauthenticatedAdapter.hasVerifiedAccess()).toBe(false);

    const quota = await unauthenticatedAdapter.checkQuota();
    expect(quota.providerId).toBe("kaggle");
    expect(quota.gpuHoursRemaining).toBe("unknown");
    expect(quota.tpuHoursRemaining).toBe("unknown");
    expect(quota.activeJobs).toBe("unknown");
    expect(quota.quotaResetDate).toBe("unknown");
    expect(quota.tier).toBe("unknown");
  });

  it("strictly excludes Colab Free tier from the federation worker pool", () => {
    const policyResultColabFree = adapter.validatePolicy({
      jobId: "job-101",
      providerId: "colab-free",
      code: "print('test')",
    });
    expect(policyResultColabFree.allowed).toBe(false);
    expect(policyResultColabFree.reason).toContain("Colab Free tier is strictly excluded");

    const policyResultColab = adapter.validatePolicy({
      jobId: "job-102",
      providerId: "colab",
      code: "print('test')",
    });
    expect(policyResultColab.allowed).toBe(false);
    expect(policyResultColab.reason).toContain("Colab Free tier is strictly excluded");
  });

  it("blocks real compute job execution without operational approval", () => {
    const unapprovedJob = {
      jobId: "job-real-001",
      providerId: "kaggle",
      code: "import torch; print(torch.cuda.is_available())",
      accelerator: "gpu" as const,
      isApproved: false,
      dryRun: false,
    };

    const policyResult = adapter.validatePolicy(unapprovedJob);
    expect(policyResult.allowed).toBe(false);
    expect(policyResult.reason).toContain("Operational approval required");
  });

  it("allows simulated and dry-run jobs safely without provisioning real compute", async () => {
    const dryRunJob = {
      jobId: "job-dry-001",
      providerId: "kaggle",
      code: "print('dry run simulation')",
      dryRun: true,
    };

    const result = await adapter.submitJob(dryRunJob);
    expect(result.status).toBe("simulated");
    expect(result.simulated).toBe(true);
    expect(result.output).toContain("[SIMULATED]");

    const storedStatus = adapter.getJobStatus("job-dry-001");
    expect(storedStatus).toBeDefined();
    expect(storedStatus?.simulated).toBe(true);
  });

  it("registers cleanly in ProviderRegistry with compute capabilities", async () => {
    const registry = new ProviderRegistry(tempDir);
    await registry.initialize();

    const config = adapter.getConfig();
    await registry.register(config);

    const retrieved = registry.get("kaggle");
    expect(retrieved).toBeDefined();
    expect(retrieved?.providerId).toBe("kaggle");
    expect(retrieved?.capabilities).toContain("compute");
    expect(retrieved?.capabilities).toContain("kaggle");
  });
});
