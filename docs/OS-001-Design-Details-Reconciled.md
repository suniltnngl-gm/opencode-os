# OS-001 — Reconciled Design Details (Refinements)

> **Purpose**: Consolidates feedback from the design review and resolves identified inconsistencies. This document supersedes the previous `OS-001-Design-Details.md` as the **normative design specification** for the OS‑001 configuration contract.

---

## 1. Canonical Schema & Identity

- **Schema file**: `config/schemas/configuration.schema.json`
- **Schema version (`schemaVersion`)**: fixed string `"1.0.0"` (envelope contract version).
- **Profile identifier (`metadata.id`)**: a **stable UUIDv4** generated at profile creation, never derived from document content.
- **Content hash (`metadata.contentHash`)**: **SHA‑256** (hex, full 64 characters) of the **canonical JCS JSON** of the *profile document **excluding** the `metadata.id` and `metadata.contentHash` fields**. This separates identity from integrity and avoids circularity.
- **Profile version (`metadata.version`)**: SemVer `MAJOR.MINOR.PATCH` indicating intended compatibility; **does not** drive activation.

### Example Metadata Block
```json
"metadata": {
  "id": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
  "contentHash": "b5e6a1c9d4f5e2c453ea6b5f1d2c3e4056789abcdef0123456789abcdef0123",
  "name": "User profile – work laptop",
  "version": "1.2.0",
  "owner": "user",
  "scope": "user",
  "description": "Configuration for personal development workstation",
  "createdAt": "2026-11-03T14:47:52Z",
  "tags": ["dev", "workstation"]
}
```
*`contentHash`* is **read‑only** after creation; any edit requires a new profile (new `id`).

## 2. Merge Engine – Provenance Model

The merge resolver maintains an internal **provenance map** for every resolved setting:
```json
{
  "value": <resolved JSON value>,
  "source": {
    "documentId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
    "scope": "user",
    "contentHash": "b5e6...0123"
  }
}
```
The map is **not** part of the emitted configuration; it is used for conflict detection and audit logs.

### Revised Pseudocode (JavaScript‑style)
```js
function mergeProfiles(sortedDocs) {
  const result = {};
  const provenance = {};

  for (const doc of sortedDocs) { // ascending precedence
    const flat = flatten(doc.settings);
    for (const [ptr, val] of Object.entries(flat)) {
      const existing = result[ptr];
      if (!existing) {
        // first definition
        result[ptr] = {value: val, source: docMeta(doc)};
        provenance[ptr] = [{winner: docMeta(doc)}];
        continue;
      }

      // same‑scope conflict detection
      if (existing.source.scope === doc.metadata.scope) {
        if (!deepEqual(canonical(existing.value), canonical(val))) {
          throw new ConflictError(ptr, existing.source, docMeta(doc));
        }
        // identical after canonicalization – no change
        continue;
      }

      // type‑mismatch handling
      if (typeof existing.value !== typeof val && !isSecretRef(val) && !isSecretRef(existing.value)) {
        // only allowed if domain schema permits union – otherwise reject
        if (!domainAllowsUnion(ptr)) {
          throw new TypeChangeError(ptr, existing.source, docMeta(doc));
        }
      }

      // atomic replacement for arrays and secret‑reference objects
      if (Array.isArray(val) || isSecretRef(val)) {
        result[ptr] = {value: val, source: docMeta(doc)};
        provenance[ptr].push({winner: docMeta(doc)});
        continue;
      }

      // recursive object merge (both are objects)
      if (isObject(val) && isObject(existing.value)) {
        // merge deeper – call recursively or flatten deeper keys
        // for simplicity we replace at this pointer after deeper merge
        // actual implementation keeps a nested map.
        result[ptr] = {value: mergeObjects(existing.value, val, existing.source, docMeta(doc)), source: docMeta(doc)};
        provenance[ptr].push({winner: docMeta(doc)});
        continue;
      }

      // scalar higher‑precedence replacement
      result[ptr] = {value: val, source: docMeta(doc)};
      provenance[ptr].push({winner: docMeta(doc)});
    }
  }
  return {merged: stripProvenance(result), provenance};
}

function docMeta(doc) {
  return {documentId: doc.metadata.id, scope: doc.metadata.scope, contentHash: doc.metadata.contentHash};
}

function isSecretRef(v) {
  return v && typeof v === 'object' && Object.keys(v).length===1 && v.$secretRef !== undefined;
}
```
Key adjustments:
- **Source tracking** is injected via `docMeta`.
- **Same‑scope conflicts** now correctly compare `existing.source.scope`.
- **Atomic handling** of arrays and `$secretRef` objects (treated as leaf values).
- **Type‑change guard** with optional domain‑schema union allowance.

## 3. Secret‑Reference Resolution

### 3.1 Representation (unchanged)
```json
"myApiKey": { "$secretRef": "OPENROUTER_API_KEY" }
```
### 3.2 Resolution Order & Policy
1. **Environment variable** – `OPENCODE_OS_SECRET_<NAME>` (e.g. `OPENCODE_OS_SECRET_OPENROUTER_API_KEY`).
2. **Authorized secret‑store adapter** – Windows Credential Manager, macOS Keychain, or any registered credential‑store plugin. The adapter must be **explicitly enabled** in a *trusted* system configuration (e.g., `metadata.owner = "system"`).
3. **Optional local fallback file** – `opencode-os.secrets.json` **must be opt‑in via a top‑level Boolean setting** `allowLocalSecretFallback` in a **system‑scoped** profile (cannot be set by a project‑scoped document). Until such a setting is present, the fallback is **inactive**.

### 3.3 Failure Semantics
| Condition | Behaviour |
|-----------|-----------|
| Env var present & non‑empty | Use it.
| Env var missing | Continue to next source.
| Adapter unavailable or returns error | Continue to next source (if allowed by policy). If the adapter is the only authorized source, treat as *unresolved* and fail closed.
| Fallback file disabled/not present | Skip.
| No source yields a value | **Fail closed** – operation aborts with a redacted error; no credential fallback.
| Secret resolved but later consumed by a protected adapter without required authorization | Reject at adapter‑level, not at resolver.

### 3.4 Security Guarantees
- Resolved values are **never written** to any file, cache, or log.
- When a merged configuration is serialized for diagnostics, secret references are replaced with the placeholder string `"<secret>"`.
- The fallback file, when enabled, must be listed in `.gitignore` and have **0600** permissions on POSIX or **restricted ACL** on Windows.

## 4. Atomic Activation – Dual‑Hash Manifest

### 4.1 Manifest Structure (`activation.manifest.json`)
```json
{
  "profileId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
  "profileContentHash": "b5e6a1c9d4f5e2c453ea6b5f1d2c3e4056789abcdef0123456789abcdef0123",
  "effectiveConfigHash": "d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8",
  "schemaVersion": "1.0.0",
  "mergeEngineVersion": "0.1.0",
  "precedenceRegistryVersion": "1.0.0",
  "sourceDocumentHashes": {
    "default": "a1b2c3...",
    "user": "b2c3d4...",
    "project": "c3d4e5..."
  },
  "timestamp": "2026-11-03T15:00:00Z"
}
```
- `profileContentHash` identifies the **raw profile**.
- `effectiveConfigHash` identifies the **final merged configuration**.
- Both hashes are **independent**; the activation pointer only changes when the *effective* configuration hash changes.

### 4.2 Activation Steps (refined)
1. **Read current active‑profile pointer** and its `effectiveConfigHash`.
2. **Write candidate profile** to a *staging* directory on the **same filesystem** as the immutable profile store.
3. **Validate** the candidate (schema + contentHash verification).
4. **Compute merged configuration** and its hash.
5. **Write manifest** with both hashes.
6. **Atomic pointer update** – replace the pointer file (`active.profile.json`) using an OS‑provided atomic rename (Windows `MoveFileEx` with `MOVEFILE_REPLACE_EXISTING`).
7. **Post‑activation verification** – read the pointer, re‑merge, compare `effectiveConfigHash` to the manifest entry.
8. **Commit or rollback** – on any mismatch or failure, restore the previous pointer and emit a recovery audit record.

### 4.3 Durability & Crash Guarantees
- All writes (profile, manifest, pointer) are **fsync‑ed** before the next step.
- If a crash occurs **before** the atomic rename, the system continues to use the previous active profile.
- If a crash occurs **after** the rename but **before** verification, the pointer points to a candidate that may be incomplete; the verification step on next start will detect hash mismatch and trigger rollback.
- A **lock‑file** (`activation.lock`) is used only to **prevent concurrent activations**; it is **not** a substitute for the atomic rename.

## 5. Single Source of Truth (Authority)

| Artifact | Authority |
|----------|-----------|
| `OS-001-Design-Details-Reconciled.md` | **Normative design specification** – definitive description of merge rules, ownership, secrets, activation, and provenance.
| `config/schemas/configuration.schema.json` | Machine‑readable contract – must be *derived* from the normative design (no independent decisions).
| `OS-001-Config-Contract.md` | Informational overview – points readers to the normative design document.

All future architectural decisions must update the **design‑details** document first; the schema is then regenerated (or manually edited) to stay in sync.

---

## 6. Implementation Roadmap (Refined)
1. **R1 – Design Reconciliation** (this document) – complete.
2. **R2 – Schema Verification** – incorporate `metadata.contentHash` field; update tooling to compute it automatically.
3. **R3 – Merge Engine** – implement the provenance‑aware algorithm; add unit‑tests for same‑scope conflicts, type‑change handling, array replacement, and secret‑reference atomicity.
4. **R4 – Secret Resolver** – code env‑var lookup, adapter interface, and gated fallback flag; add integration tests for failure modes.
5. **R5 – Activation & Recovery** – implement staging workflow, dual‑hash manifest, atomic rename, fsync, and lock‑file protocol; test crash‑recovery scenarios.
6. **R6 – CLI Wrapper & Integration** – expose a thin CLI (`opencode‑os config activate <profile-id>`) that delegates to the engine; keep CLI separate from core library.

Each stage shall have an **independent test harness** (see section 13 of the original contract) and **continuous‑integration** validation.

---

*The design now resolves the circular identity issue, corrects the merge‑engine pseudocode, clarifies secret‑resolution policy, and strengthens atomic activation guarantees, while establishing a clear single source of truth.*
