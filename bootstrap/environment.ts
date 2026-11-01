import * as fs from "node:fs";
import * as path from "node:path";
import { config as dotenvConfig } from "dotenv";

export interface OpencodeOSConfig {
  /** Root directory for the workspace */
  workspaceRoot: string;
  /** Kaggle credentials (optional, for provider) */
  kaggleUsername?: string;
  kaggleKey?: string;
  /** Custom data directory (optional) */
  dataDir?: string;
  /** Log level (optional) */
  logLevel?: "debug" | "info" | "warn" | "error";
}

export interface EnvLoadResult {
  config: OpencodeOSConfig;
  missingKeys: string[];
  loadedFrom: string;
}

/**
 * Loads and validates environment configuration for opencode-os.
 * Reads .env file from the working directory, validates required keys,
 * and returns a typed configuration object.
 *
 * @param workingDir - Directory to search for .env file (default: cwd)
 * @param requiredKeys - Additional keys that must be present (default: ["workspaceRoot"])
 * @returns Validated configuration object
 * @throws If required keys are missing or .env file cannot be read
 */
export function loadEnvironment(
  workingDir: string = process.cwd(),
  requiredKeys: string[] = ["workspaceRoot"]
): EnvLoadResult {
  // Try to find .env file
  const envPath = path.join(workingDir, ".env");
  const envExamplePath = path.join(workingDir, ".env.example");

  let loadedFrom = "";
  let parsed: Record<string, string> = {};

  if (fs.existsSync(envPath)) {
    loadedFrom = envPath;
    const result = dotenvConfig({ path: envPath });
    if (result.error) {
      throw new Error(`Failed to parse .env file at ${envPath}: ${result.error.message}`);
    }
    parsed = result.parsed ?? {};
  } else if (fs.existsSync(envExamplePath)) {
    // .env.example exists but .env doesn't - this is a configuration error
    throw new Error(
      `.env file not found at ${workingDir}. Copy .env.example to .env and fill in the values.`
    );
  } else {
    // No .env or .env.example - check if required keys are in process.env
    const missingInProcess = requiredKeys.filter(
      (k) => !process.env[k] || process.env[k]?.trim() === ""
    );
    if (missingInProcess.length > 0) {
      throw new Error(
        `No .env file found and required environment variables are missing: ${missingInProcess.join(
          ", "
        )}. Create .env from .env.example or set variables directly.`
      );
    }
    parsed = { ...process.env };
  }

  // Build config from parsed env + process.env (process.env takes precedence)
  const getEnv = (key: string): string | undefined =>
    process.env[key]?.trim() ?? parsed[key]?.trim();

  // Validate required keys
  const missing = requiredKeys.filter((k) => !getEnv(k) || getEnv(k)!.trim() === "");
  if (missing.length > 0) {
    throw new Error(
      `Required environment variable(s) missing or empty: ${missing.join(
        ", "
      )}. Define them in .env at ${workingDir} or as environment variables.`
    );
  }

  const config: OpencodeOSConfig = {
    workspaceRoot: getEnv("workspaceRoot")!,
    kaggleUsername: getEnv("KAGGLE_USERNAME"),
    kaggleKey: getEnv("KAGGLE_KEY"),
    dataDir: getEnv("OPENCODE_OS_DATA_DIR"),
    logLevel: (getEnv("OPENCODE_OS_LOG_LEVEL") as OpencodeOSConfig["logLevel"]) ?? "info",
  };

  return { config, missingKeys: missing, loadedFrom: loadedFrom || "process.env" };
}

/**
 * Validates an .env file without modifying the environment.
 * Useful for pre-flight checks.
 */
export function validateEnvFile(
  envPath: string,
  requiredKeys: string[] = ["workspaceRoot"]
): boolean {
  try {
    if (!fs.existsSync(envPath)) return false;
    const result = dotenvConfig({ path: envPath });
    if (result.error) return false;
    const parsed = result.parsed ?? {};
    for (const key of requiredKeys) {
      const val = parsed[key] ?? process.env[key];
      if (!val || val.trim() === "") return false;
    }
    return true;
  } catch {
    return false;
  }
}

/**
 * Gets the path to the .env.example file if it exists.
 */
export function getEnvExamplePath(workingDir: string = process.cwd()): string | null {
  const examplePath = path.join(workingDir, ".env.example");
  return fs.existsSync(examplePath) ? examplePath : null;
}