# OS-001 — Design Details for Canonical Schema, Ownership, Versioning, Merge Rules, Secret References, and Atomic Activation

> **Purpose**: Provide a concise, implementation‑ready specification of the key contract elements introduced in the OS‑001 design proposal. This document builds on the existing `OS-001-Config-Contract.md` and serves as a single source of truth for developers implementing the configuration engine.

---

## 1. Canonical Schema Format

- **File**: `config/schemas/configuration.schema.json`
- **Format**: JSON Schema Draft 2020‑12 (canonical JSON, UTF‑8).
- **Root Schema**: `OpenCode OS Configuration Envelope`.
- **Key Sections**:
  - `$schema` – fixed URI pointing to this schema.
  - `schemaVersion` – constant `"1.0.0"` (envelope contract version).
  - `metadata` – object containing identity, ownership, and scope.
  - `settings` – free‑form object where each property conforms to `$defs/settingValue`.
- **Canonical JSON Rules**: All documents must be serialized using the JCS (RFC 8785) canonicalization before hashing, merging, or caching.

## 2. Ownership Metadata

```json
"metadata": {
  "id": "profile‑<sha256‑short>",
  "name": "Human readable profile name",
  "version": "1.2.3",
  "owner": "system|user|project",
  "scope": "default|user|environment|opencode‑os|project|invocation",
  "description": "Optional free‑form description",
  "createdAt": "2026-11-03T14:47:52Z",
  "tags": ["example", "beta"]
}
```
- **`owner`** is an **accountability** label only; it does **not** grant permission to modify protected settings.
- **`scope`** determines precedence order (see Section 3). Unknown scopes are rejected.
- **`id`** is a stable identifier derived from a SHA‑256 of the canonical document (first 12 hex digits recommended for readability).

## 3. Versioning & Identity

| Concept | Field | Format | Meaning |
|---|---|---|---|
| **Envelope contract** | `schemaVersion` | fixed string `"1.0.0"` | Version of the envelope itself. |
| **Profile version** | `metadata.version` | SemVer `MAJOR.MINOR.PATCH` | Intended compatibility; **does not** drive activation. |
| **Content identity** | SHA‑256 of JCS‑canonical JSON | 64‑hex string | Guarantees exact content equivalence; used for cache keys and activation safety. |

**Activation Rule**: A profile is activated only after an explicit request; a higher SemVer alone does **not** trigger activation.

## 4. Deterministic Merge & Conflict Rules

1. **Load Order** – Documents are processed in ascending precedence (`default` → `invocation`).
2. **Validation** – Each document is validated against the envelope schema **and** any domain‑specific schema referenced by adapters.
3. **Recursive Object Merge** – For each key:
   - **Scalar** (`string`, `number`, `boolean`, `null`): higher‑precedence value replaces lower‑precedence value.
   - **Array**: higher‑precedence array **replaces** the whole lower‑precedence array (no concatenation).
   - **Object**: merge recursively.
4. **Same‑Scope Conflict**: If two documents share the same `metadata.scope` and define a differing value for the same path, the merge **fails closed** unless the values are byte‑equivalent after canonicalization.
5. **Type Change**: Changing the JSON type of a setting at the same scope is rejected unless the domain schema explicitly permits a union type.
6. **Protected Settings** – Settings listed in an implementation‑provided *protected list* cannot be overridden by precedence alone; they require an external authorization step.
7. **Conflict Reporting** – The resolver emits a provenance record for every overridden key, including source document IDs, scopes, and the winning source.
8. **No `--force` Bypass** – The algorithm never silently discards conflicts; the `--force` flag from the earlier review has been removed.

> **Pseudo‑code Sketch** (JavaScript‑like)
```js
function mergeProfiles(docs) {
  const result = {};
  const provenance = {};
  for (const doc of docs) { // docs already sorted by precedence
    for (const [path, value] of Object.entries(flatten(doc.settings))) {
      const existing = getAtPath(result, path);
      if (existing === undefined) {
        setAtPath(result, path, value);
        provenance[path] = {winner: doc.metadata.id, scope: doc.metadata.scope};
      } else if (sameScope(existing.source, doc.metadata.scope)) {
        if (deepEqual(canonical(existing.value), canonical(value))) {
          // identical after canonicalization – accept silently
        } else {
          throw new ConflictError(path, existing.source, doc.metadata.id);
        }
      } else {
        // higher precedence replaces lower
        setAtPath(result, path, value);
        provenance[path] = {winner: doc.metadata.id, scope: doc.metadata.scope};
      }
    }
  }
  return {merged: result, provenance};
}
```

## 5. Secret References

### 5.1 JSON Representation
```json
"myApiKey": { "$secretRef": "OPENROUTER_API_KEY" }
```
- The object **must contain only** the `$secretRef` property; any other properties cause validation failure.
- The secret name follows the pattern `^[A-Z][A-Z0-9_]{0,127}$`.

### 5.2 Resolution Order
1. **Environment variable** – `OPENCODE_OS_SECRET_<NAME>` (e.g., `OPENCODE_OS_SECRET_OPENROUTER_API_KEY`).
2. **OS‑managed secret store adapters** – optional pluggable adapters (e.g., Windows Credential Manager, macOS Keychain, secret‑manager services).
3. **Local fallback file** – a VCS‑ignored `opencode‑os.secrets.json` is **not** consulted by default. If a project explicitly opts‑in, the file must be declared in `metadata.description` and protected by an additional schema.

### 5.3 Security Guarantees
- Resolved secrets are never written to disk, logs, or caches.
- Merged configuration objects replace secret references with **redacted placeholders** (`"<secret>"`) when serializing for diagnostics.
- Missing secret → **fail closed** with a redacted error message; no automatic credential fallback.

## 6. Atomic Activation Contract

### 6.1 Staging Workflow
1. **Read Current State** – Capture the active profile pointer (`activeProfile`) and the hash of the presently effective configuration.
2. **Write Candidate** – Place the new profile JSON into a temporary staging directory on the **same filesystem** as the profile store.
3. **Validate** – Run full envelope and domain schema validation; compute content hash; generate a manifest containing:
   - `profileId`, `contentHash`, `schemaVersion`, `mergeEngineVersion`, `timestamp`.
4. **Atomic Switch** – Rename the staging directory to the immutable versioned profile directory and **atomically** update the pointer file (e.g., using `MoveFileEx` with `MOVEFILE_REPLACE_EXISTING` on Windows).
5. **Post‑Switch Verification** – Re‑read the pointer, recompute the effective configuration, compare to the manifest hash.
6. **Commit / Rollback** – On success, record a success audit entry; on any failure, restore the previous pointer and emit a recovery audit entry.

### 6.2 Failure Modes & Guarantees
- **Cross‑volume** activation is **unsupported**; the implementation must detect cross‑filesystem moves and abort.
- If the atomic rename is not guaranteed by the OS, the engine must fallback to a two‑phase commit using a lock file and verify integrity before exposing the new profile.
- All activation steps are **idempotent** – repeated attempts with the same candidate must leave the system in a consistent state.

---

## 7. Next Actions
- Implement the **merge engine** based on the pseudo‑code above (language‑agnostic spec).
- Develop a **test harness** covering the scenarios listed in section 13 of the contract (valid/invalid documents, same‑scope conflicts, secret handling, atomic activation).
- Draft the **CLI sub‑command** (`opencode‑os config activate <profile-id>`) that orchestrates the staging workflow.
- Evaluate OS‑specific secret‑store adapters and document the optional fallback file format.

*All design decisions are deliberately scoped to the OS‑001 contract and do not affect the core OpenCode runtime.*
