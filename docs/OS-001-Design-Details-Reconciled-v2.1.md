# OS-001 — Design Details Reconciled v2.1 (Final R1 Specification)

> **Status:** Draft v2.1 complete — pending final R1 design verification  
> **Purpose:** Incorporates the v2 design review findings into a rigorous, normative specification. Resolves array-atomicity vs. type-change precedence, specifies the logical-profile revision and activation-generation storage model, aligns activation publication and crash-recovery invariants, canonicalizes the machine-level secret policy location, and standardizes the manifest source list and provenance canonicalization.  
> **Normative Role:** This document supersedes `OS-001-Design-Details-Reconciled.md` and `OS-001-Design-Details-Reconciled-v2.md` as the definitive reference for implementation stages R2–R6.

---

## 1. Identity Model & Revision Storage

### 1.1 Logical Profiles vs. Immutable Revisions
- **Logical Profile Identity (`metadata.id`):** A stable UUIDv4 (`^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`) established when a profile is first created. This ID remains stable across updates to the profile.
- **Content Integrity (`metadata.contentHash`):** Full 64-character lowercase hexadecimal SHA-256 digest.
  - **JCS Pre-image:** Calculated over the RFC 8785 (JSON Canonicalization Scheme) UTF-8 byte stream of the complete profile document after stripping `metadata.id` and `metadata.contentHash`.
  - Guarantees zero circular dependency between identity and content integrity.
- **Profile Semantic Version (`metadata.version`):** Standard SemVer (`MAJOR.MINOR.PATCH`) indicating intended profile compatibility. Version increments do not trigger automated activation.
- **Contract Schema Version (`schemaVersion`):** Constant string `"1.0.0"`.

### 1.2 Filesystem Layout
Profile definitions and activation instances are strictly decoupled:

```text
<profileStoreRoot>/
  profiles/
    <profileId>/
      revisions/
        <contentHash>/
          profile.json
  activations/
    <activationGeneration>/
      activation.manifest.json
      effective.config.json
      provenance.json
  active.pointer.json
  activation.lock
```

- Each profile revision is immutable and stored under its content hash.
- An **activation generation** captures an atomic, point-in-time composition of effective configuration derived from multiple input profile revisions.
- `active.pointer.json` references an active `activationGeneration` UUIDv4, not merely a profile ID.

---

## 2. Deterministic Tree Merge & Atomicity Semantics

### 2.1 Evaluation Order: Type-Policy First, Atomicity Second
Atomicity governs *how* a value is replaced (preventing partial merging, concatenation, or field leaking), but it does **not** authorize a type transition. Schema validity and type constraints always take precedence:

1. **Type-Change & Union Evaluation:**
   - If an existing node and an incoming node have differing JSON types (e.g. scalar vs. array, scalar vs. object, array vs. object), check whether the applicable domain schema explicitly permits that type union at that JSON Pointer.
   - If the type union is **not permitted**, resolution immediately **fails closed** with a `TypeChangeError`.
2. **Atomic Replacement (Permitted Types):**
   - If the type change is permitted (or types match):
     - If **either** operand is an array: the incoming array replaces the existing value in its entirety. Arrays are never implicitly concatenated.
     - If **either** operand is a typed secret reference (`$secretRef` object): the incoming secret reference replaces the existing value in its entirety. Secret references are leaf tokens and are never recursively merged.
3. **Recursive Object Merge:**
   - If **both** operands are plain JSON objects (excluding `$secretRef` objects and arrays), walk their child keys recursively.
4. **Scalar Replacement:**
   - Higher-precedence permitted scalar replaces the lower-precedence scalar.
5. **Null Semantics:**
   - `null` is a standard JSON value. It obeys domain-schema type constraints and does not represent an implicit tombstone or deletion.

### 2.2 Definitions & Node Predicates
```js
function isSecretRef(node) {
  return (
    node !== null &&
    typeof node === "object" &&
    !Array.isArray(node) &&
    Object.keys(node).length === 1 &&
    typeof node.$secretRef === "string"
  );
}

function isPlainObject(node) {
  return (
    node !== null &&
    typeof node === "object" &&
    !Array.isArray(node) &&
    !isSecretRef(node)
  );
}
```

### 2.3 Same-Scope Conflicts
- When multiple documents share the same scope (e.g. multiple project-scoped overlays):
  - Every candidate value provided at a given JSON Pointer within that scope must be evaluated.
  - If any two values at the same scope differ after RFC 8785 canonicalization, resolution **fails closed** with a `SameScopeConflictError`.
  - All candidates at that scope must match byte-for-byte; identical duplicates are deduplicated silently.

---

## 3. Provenance & Conflict Reporting

Failed resolutions and successful merges produce strictly separated structures:

### 3.1 Successful Resolution: Provenance Map (`provenance.json`)
Emitted alongside `effective.config.json` upon successful resolution:
```json
{
  "/network/timeout": {
    "winner": {
      "documentId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
      "scope": "project",
      "contentHash": "b5e6a1c9d4f5e2c453ea6b5f1d2c3e4056789abcdef0123456789abcdef0123"
    },
    "overrides": [
      {
        "documentId": "b1e2d3c4-5f6a-4b8c-9d0e-1f2a3b4c5d6e",
        "scope": "user",
        "contentHash": "a1b2c3d4..."
      },
      {
        "documentId": "a9b8c7d6-5e4f-4a2b-8c0d-9e8f7a6b5c4d",
        "scope": "default",
        "contentHash": "f9e8d7c6..."
      }
    ]
  }
}
```

### 3.2 Resolution Failure: Conflict Diagnostics
If a conflict, unauthorized type change, or same-scope collision occurs, no effective configuration or provenance map is written. The engine aborts with a structured diagnostic:
```json
{
  "status": "FAILED",
  "errorType": "SameScopeConflictError",
  "path": "/network/timeout",
  "scope": "project",
  "conflictingDocuments": [
    {
      "documentId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
      "contentHash": "b5e6a1c9..."
    },
    {
      "documentId": "f4e3d2c1-0a9b-4c8d-8e7f-6a5b4c3d2e1f",
      "contentHash": "e8d7c6b5..."
    }
  ],
  "message": "Conflicting values defined at same precedence scope without canonical equivalence."
}
```

---

## 4. Secret-Reference Resolution & Authorization Boundary

### 4.1 Resolution Hierarchy
1. **Environment Variables:** `OPENCODE_OS_SECRET_<NAME>` (e.g. `OPENCODE_OS_SECRET_OPENROUTER_API_KEY`). Whitespace-only or empty strings are treated as **absent**.
2. **Authorized Secret-Store Adapters:** Pluggable adapters (e.g. Windows Credential Manager, macOS Keychain) registered and authorized in machine-level configuration.
3. **Local Fallback File (`opencode-os.secrets.json`):**
   - **Status in R1–R4:** **Deferred and strictly disabled**.
   - **Future Activation Boundary:** Cannot be authorized by any user profile, project profile, or environment setting. Requires a machine-managed policy file.

### 4.2 Machine-Managed Policy Location
When local fallback or credential adapters require system-level authorization, policy evaluation reads exclusively from a privileged, machine-managed path:
- **Windows:** `%ProgramData%\opencode-os\policy\secret-policy.json` (ACL restricted to `SYSTEM` and `Administrators`; non-inheriting).
- **POSIX:** `/etc/opencode-os/policy/secret-policy.json` (Owner `root:root`, mode `0600` or `0644`).

**Failure Modes:** If the machine policy file is missing, unreadable, or malformed, the resolver defaults to fail-closed (`allowLocalSecretFallback = false`, no unauthorized adapters).

### 4.3 Secret Source Failure Matrix
| Source Condition | Resolver Behavior |
|---|---|
| Secret found, non-empty | Use secret value; terminate search. |
| Secret absent or empty string | Advance to next authorized source. |
| Adapter unavailable / service error | **Fail closed**; log redacted diagnostic; do not fall back. |
| Adapter access denied | **Fail closed**; log redacted diagnostic. |
| All authorized sources exhausted | **Fail closed**; abort operation. |

Secrets are resolved **in-memory only** at adapter consumption time and are never written to disk, manifests, caches, or logs.

---

## 5. Atomic Activation, Durability & Reader Consistency

### 5.1 Staged Publication & Activation Sequence
Activation moves forward through strictly sequenced, durable transitions:

```mermaid
sequenceDiagram
    participant Engine
    participant Staging as Staging Area
    participant Store as Immutable Store
    participant Pointer as active.pointer.json
    participant Reader

    Engine->>Engine: 1. Acquire activation.lock (atomic create)
    Engine->>Staging: 2. Write candidate profiles & manifest
    Engine->>Engine: 3. Validate schemas & content hashes
    Engine->>Engine: 4. Compute effective config & provenance
    Engine->>Staging: 5. Flush staging files (fsync)
    Engine->>Store: 6. Publish candidate revision to immutable store (atomic rename)
    Engine->>Store: 7. Verify published immutable revision
    Engine->>Store: 8. Publish activation snapshot (generation)
    Engine->>Pointer: 9. Atomically swap active.pointer.json
    Engine->>Pointer: 10. Re-read pointer & verify consistency
    Engine->>Engine: 11. Release activation.lock
    Reader->>Pointer: Read snapshot of generation
    Reader->>Store: Load immutable effective configuration
```

#### Detailed Protocol Steps:
1. **Acquire Activation Lock:** Atomically create `activation.lock` (using OS `O_EXCL` / `CREATE_NEW`). File records `{ pid, hostname, createdAt, generation }`.
2. **Snapshot Current Active Pointer:** Capture `active.pointer.json` generation and state.
3. **Stage Candidate:** Write profile candidate into staging directory on the **same filesystem**.
4. **Validate & Compute:**
   - Validate profile envelope and domain schemas.
   - Verify `profileContentHash`.
   - Execute deterministic merge across all ordered input profiles.
   - Compute `effectiveConfigHash` and `provenanceHash`.
5. **Flush Staging Area:** Call `fsync` on candidate files and directory metadata.
6. **Publish Immutable Profile Revision:** Rename staging revision into `profiles/<profileId>/revisions/<contentHash>/profile.json`.
7. **Verify Immutable Storage:** Ensure published profile is intact and readable.
8. **Publish Activation Snapshot:** Write `activation.manifest.json`, `effective.config.json`, and `provenance.json` into immutable generation path:
   `activations/<activationGeneration>/` and flush.
9. **Atomic Pointer Replacement:** Atomically replace `active.pointer.json` on the same filesystem (e.g. `MoveFileEx` with `MOVEFILE_REPLACE_EXISTING` on Windows or POSIX `rename`).
10. **Post-Activation Verification:** Re-read `active.pointer.json`; confirm generation matches and referenced snapshot is complete.
11. **Release Lock:** Delete `activation.lock`.

### 5.2 Crash Recovery Invariants
Because the candidate is fully published into immutable storage and flushed before the active pointer is swapped:
- **Crash before Step 9 (pointer swap):** The active pointer continues pointing to the prior, intact activation generation. Staged files or unreferenced immutable revisions may remain on disk as unreferenced garbage (safe to clean up by periodic garbage collection). No rollback needed.
- **Crash during/after Step 9 (pointer swap):**
  - Next start reads `active.pointer.json`.
  - If the active generation directory is intact and hashes verify, startup completes normally.
  - If `active.pointer.json` is corrupted or points to an invalid/incomplete snapshot, the recovery subsystem triggers a **Compare-And-Swap (CAS) Rollback**: restores the previous pointer **only if** the pointer has not been replaced by a newer activation generation.
- **Lock Recovery:** A lock older than a timeout is **not** automatically stale. Lock recovery must verify whether the recorded process ID is still alive on the specified hostname before clearing the lock file.

### 5.3 Reader Consistency Model
- Readers read `active.pointer.json` **without locking**.
- The reader captures the `activationGeneration` UUIDv4.
- All configuration data (`effective.config.json`, etc.) is loaded strictly from that immutable generation snapshot `activations/<activationGeneration>/`.
- Even if an activation replaces `active.pointer.json` concurrently, existing readers continue reading their snapshot safely without tearing or inconsistent state.

---

## 6. Activation Manifest Specification

```json
{
  "activationGeneration": "e3f2d1c0-9b8a-4c6d-9e4f-3a2b1c0d9e8f",
  "activeProfileId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
  "activeProfileRevision": "b5e6a1c9d4f5e2c453ea6b5f1d2c3e4056789abcdef0123456789abcdef0123",
  "effectiveConfigHash": "d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8",
  "provenanceHash": "f1e2d3c4b5a6978877665544332211ffeeddbbccaa99887766554433221100",
  "schemaVersion": "1.0.0",
  "precedenceRegistryVersion": "1.0.0",
  "mergeEngineVersion": "0.1.0",
  "sourceDocuments": [
    {
      "documentId": "a9b8c7d6-5e4f-4a2b-8c0d-9e8f7a6b5c4d",
      "scope": "default",
      "contentHash": "f9e8d7c6b5a4..."
    },
    {
      "documentId": "b1e2d3c4-5f6a-4b8c-9d0e-1f2a3b4c5d6e",
      "scope": "user",
      "contentHash": "a1b2c3d4e5f6..."
    },
    {
      "documentId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
      "scope": "project",
      "contentHash": "b5e6a1c9d4f5..."
    }
  ],
  "createdAt": "2026-11-03T15:50:00Z"
}
```

- **`sourceDocuments`:** Ordered array representing the exact deterministic sequence of input documents participating in the merge. Supports multiple documents at the same scope.
- **`provenanceHash`:** SHA-256 over the RFC 8785 (JCS) canonicalized bytes of `provenance.json`.
- **`activationGeneration`:** A valid UUIDv4 uniquely identifying this activation transaction.

---

## 7. Authority & Document Hierarchy

| Artifact | Role & Authority |
|---|---|
| `OS-001-Design-Details-Reconciled-v2.1.md` | **Authoritative Normative Design Specification** for merge mechanics, identity, revision storage, secrets policy, provenance, and atomic activation. |
| `config/schemas/configuration.schema.json` | **Derived Machine-Readable Contract** (updated in R2). Must conform strictly to this specification without declaring independent architectural policies. |
| `docs/OS-001-Config-Contract.md` | **Parent Architecture Contract**. Governs core system boundaries: independence of standard OpenCode, adapter isolation, project mobility, non-tombstone semantics, and operator approval gates. Superseded by v2.1 only where exact merge, storage, or activation details are explicitly redefined. |

---

## 8. Staged Implementation Plan (R1–R6)

```text
[R1: Final Design Verification]  <-- Current Stage (v2.1 complete, review pending)
             │
[R2: Schema Reconciliation]      (UUIDv4, contentHash, test vectors)
             │
[R3: Tree-Based Merge Engine]    (deterministic precedence, atomicity, provenance)
             │
[R4: Secret Resolver]            (environment variables, adapter SPI, strict fail-closed)
             │
[R5: Activation & Durability]    (revisions, generations, atomic pointer, CAS rollback)
             │
[R6: CLI & Integration]          (thin CLI wrapper over verified engine)
```

- **R1 Exit Condition:** Review and formal acceptance of `OS-001-Design-Details-Reconciled-v2.1.md`.
- **Current Operational Boundary:** No schema edits, runtime code, configuration changes, commits, or pushes are executed during R1. All existing design artifacts and review evidence are preserved intact.
