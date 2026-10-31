export type ProviderCapability =
  | "bootstrap"
  | "doctor"
  | "repair"
  | "start"
  | "colab"
  | "kaggle"
  | "compute"
  | "chat"
  | "completion"
  | "embedding";

export type QuotaValue = number | "unknown";

export interface ComputeQuota {
  providerId: string;
  gpuHoursRemaining: QuotaValue;
  tpuHoursRemaining: QuotaValue;
  activeJobs: QuotaValue;
  quotaResetDate?: string | "unknown";
  tier: string;
}

export interface ComputeJobRequest {
  jobId: string;
  providerId: "kaggle" | "colab" | string;
  code: string;
  accelerator?: "gpu" | "tpu" | "cpu";
  timeoutSeconds?: number;
  requireOperationalApproval?: boolean;
  isApproved?: boolean;
  dryRun?: boolean;
}

export interface ComputeJobResult {
  jobId: string;
  status: "queued" | "running" | "completed" | "failed" | "rejected" | "simulated";
  exitCode?: number;
  output?: string;
  error?: string;
  executionTimeMs?: number;
  simulated: boolean;
}

export interface ProviderConfig {
  providerId: string;
  name: string;
  capabilities: ProviderCapability[];
  healthEndpoint?: string;
  timeoutMs?: number;
  enabled?: boolean;
  priority?: number;
}

export type ProviderStatus =
  | "configured"
  | "authenticated"
  | "reachable"
  | "operational"
  | "failed";

export interface ProviderHealthResult {
  providerId: string;
  status: ProviderStatus;
  checkedAt: string;
  latencyMs?: number;
  error?: string;
  details?: Record<string, unknown>;
}

export interface ProviderRegistryEntry extends ProviderConfig {
  registeredAt: string;
  updatedAt: string;
}