# OS-001 — Design Details Reconciled v2.2 (Final R1 Specification)

> **Status:** Draft v2.2 – pending final R1 design verification.
> **Purpose:** Incorporates the outstanding corrections identified in the v2.1 review. This document supersedes `OS-001-Design-Details-Reconciled-v2.1.md` for implementation guidance while preserving v2.1 as immutable review evidence.

---

## 1. Identity Model & Revision Storage (unchanged from v2.1)

### 1.1 Logical Profile vs. Immutable Revisions
- **Logical Profile ID (`metadata.id`):** Stable UUIDv4, never derived from content.
- **Content Hash (`metadata.contentHash`):** Full 64‑character hexadecimal SHA‑256 of the JCS‑canonical JSON *excluding* `metadata.id` and `metadata.contentHash`.
- **Profile Revision Layout:**
```
profiles/<profileId>/revisions/<contentHash>/profile.json
```
- **Activation Generation (`activationGeneration`):** UUIDv4 identifying an atomic activation snapshot (see § 5).

---

## 2. Deterministic Tree Merge & **Symmetric Atomic Replacement**

### 2.1 Evaluation Order (type‑policy first)
1. **Schema‑driven type‑change validation** – if the domain schema does not permit the new type, the merge fails **closed** with `TypeChangeError`.
2. **Atomicity check** – after the type‑change is allowed, **any** operand that is an **array** **or** a **typed secret reference** (`{"$secretRef":"NAME"}`) is treated as an **atomic leaf**. The higher‑precedence operand replaces the lower‑precedence operand **in its entirety**.
3. **Recursive object merge** – only when **both** operands are plain JSON objects (arrays & secret‑ref objects are excluded) does the engine merge child keys recursively.

### 2.2 Symmetric Predicate Helpers
```js
function isSecretRef(node) {
  return (
    node && typeof node === "object" &&
    !Array.isArray(node) &&
    Object.keys(node).length === 1 &&
    typeof node.$secretRef === "string"
  );
}

function isPlainObject(node) {
  return (
    node && typeof node === "object" &&
    !Array.isArray(node) &&
    !isSecretRef(node)
  );
}
```
Both *existing* and *incoming* values are passed through these predicates; if **either** side satisfies `Array.isArray()` **or** `isSecretRef()`, the merge performs an **atomic replacement** of the lower‑precedence value.

### 2.3 Same‑Scope Conflict Rule (unchanged)
If two documents share the same `metadata.scope` and provide differing canonical values for the same JSON Pointer, resolution aborts with `SameScopeConflictError`.

---

## 3. Provenance & Conflict Reporting (unchanged)
- Successful merges emit `provenance.json` (see v2.1).
- Failures emit a structured diagnostic (see v2.1).

---

## 4. Secret‑Reference Resolution & **Authorization Boundary** (unchanged)
- Resolution order: **environment → authorized adapter → (future) local fallback (disabled in R4)**.
- Machine‑managed policy file location is defined in § 5.2.

---

## 5. Activation, Crash‑Consistency, **CAS Recovery**, and **Previous Generation**

### 5.1 Manifest Extension
```json
{
  "activationGeneration": "e3f2d1c0-9b8a-4c6d-9e4f-3a2b1c0d9e8f",
  "previousActivationGeneration": "d2c1b0a9-8f7e-6d5c-4b3a-2918f7e6d5c4", // null for first activation
  "activeProfileId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
  "activeProfileRevision": "b5e6a1c9d4f5e2c453ea6b5f1d2c3e4056789abcdef0123456789abcdef0123",
  "effectiveConfigHash": "d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8",
  "provenanceHash": "f1e2d3c4b5a6978877665544332211ffeeddbbccaa99887766554433221100",
  "schemaVersion": "1.0.0",
  "precedenceRegistryVersion": "1.0.0",
  "mergeEngineVersion": "0.1.0",
  "sourceDocuments": [
    {"documentId":"a9b8c7d6-5e4f-4a2b-8c0d-9e8f7a6b5c4d","scope":"default","contentHash":"f9e8d7c6b5a4..."},
    {"documentId":"b1e2d3c4-5f6a-4b8c-9d0e-1f2a3b4c5d6e","scope":"user","contentHash":"a1b2c3d4e5f6..."},
    {"documentId":"c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789","scope":"project","contentHash":"b5e6a1c9d4f5..."}
  ],
  "createdAt": "2026-11-03T16:00:00Z"
}
```
- `previousActivationGeneration` is **null** for the very first activation; otherwise it points to the UUID of the immediate predecessor.

### 5.2 Activation Protocol with CAS Rollback
```mermaid
sequenceDiagram
    participant Engine
    participant Lock as activation.lock
    participant Staging
    participant Store as Immutable Store
    participant Pointer as active.pointer.json
    participant Manifest
    participant Reader

    Engine->>Lock: Create lock (host, pid, ts) atomically (O_EXCL)
    Engine->>Staging: Write candidate revision & manifest (fsync)
    Engine->>Store: Publish revision (atomic rename) and verify
    Engine->>Manifest: Write activation.manifest.json (fsync)
    Engine->>Pointer: CAS replace active.pointer.json (oldGen → newGen)
    Engine->>Lock: Delete lock
    Note over Engine,Reader: Readers load generation from pointer without locking
    Reader->>Pointer: Read generation UUID
    Reader->>Manifest: Load immutable activation snapshot
```
**CAS Rollback** (triggered on failure after step 9):
1. Acquire the same `activation.lock` (ensuring exclusive access).
2. Read the current `active.pointer.json`. If its generation **equals** the *failed* generation, replace it with `previousActivationGeneration`; otherwise abort rollback (the pointer has already advanced).
3. Delete any partially‑published candidate revision if it is no longer referenced.
4. Release the lock.

### 5.3 Crash‑Recovery Guarantees
| Crash point | System state after restart | Recovery action |
|-------------|---------------------------|-----------------|
| **Before Step 9** (pointer not swapped) | Active pointer still references previous generation. Staging area may contain orphaned files. | No rollback needed; optional garbage collection of stale staging dirs. |
| **During Step 9** (CAS replace) | Pointer may be corrupted or point to a generation whose immutable snapshot is missing. | Acquire lock, verify integrity of the generation referenced. If invalid, restore `previousActivationGeneration` via CAS (if still matches). |
| **After Step 9** (pointer swapped) | Pointer references a **fully published** immutable activation (guaranteed by steps 5‑8). | Normal operation; optional post‑activation verification already performed. |

### 5.4 Platform‑Specific Durability Details
- **POSIX (Linux/macOS):**
  - `fsync(fd)` on each file *and* on the containing directory before any rename.
  - `rename(old, new)` is atomic when source and target reside on the same filesystem.
  - Power‑loss after `fsync` guarantees that the file’s data and metadata are on stable storage; a subsequent crash before `rename` leaves the old name intact.
- **Windows:**
  - Use `FlushFileBuffers(handle)` for each file and then `FlushFileBuffers` on the directory handle via `CreateFile` with `FILE_FLAG_BACKUP_SEMANTICS`.
  - Perform `MoveFileEx(src, dst, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)`; this combines an atomic rename with a write‑through flush.
  - If the underlying volume does not support atomic rename (e.g., cross‑volume moves), the activation process aborts with a clear error and no pointer swap occurs.
- **Limitations:** Atomic rename guarantees **visibility** but does **not** protect against hardware‑level write‑caching without battery‑backed write cache. Users on such hardware should mount the volume with `sync` or use hardware that guarantees write‑through.

---

## 6. Lock Identity & Stale‑Lock Verification

### 6.1 Lock File Schema
```json
{
  "host": "DESKTOP-0AM7VDP",      // fully qualified hostname
  "pid": 12345,                    // OS process identifier
  "createdAt": "2026-11-03T15:58:12Z",
  "generation": "e3f2d1c0-9b8a-4c6d-9e4f-3a2b1c0d9e8f"
}
```
- The lock file is created **exclusively** (`O_EXCL`/`CREATE_NEW`). If the file already exists, the requesting process reads it to decide whether it can wait or attempt reclamation.

### 6.2 Stale‑Lock Reclamation Procedure
1. Parse the lock file; obtain `host`, `pid`, and `createdAt`.
2. **Verify host reachability** – if `host` differs from the local hostname, consider the lock *unverifiable* and **do not** auto‑reclaim.
3. On the same host, **check PID liveness** via OS‑specific system calls (e.g., `Get-Process -Id <pid>` on Windows, `kill -0 <pid>` on POSIX). If the process is alive, abort reclamation.
4. If the process is not alive **and** the lock age exceeds a configurable safety window (default 5 minutes), the reclaiming process may **safely delete** the lock and retry acquisition.
5. Any reclamation must be logged; the new process must then write a fresh lock file with its own identity.

Failure to verify ownership (unknown host, PID reuse without liveness confirmation, or lock age < safety window) results in **no automatic reclamation** – the caller must wait or abort.

---

## 7. Profile Provenance vs. Selected Profile
- **Selected Logical Profile (`metadata.id`)** identifies the *intent* of the user/operator (e.g., “project‑specific overlay”).
- **Source Document Set** – the activation manifest’s ordered `sourceDocuments` array records **every** profile revision participating in the merge, regardless of scope. This distinction allows the engine to recompute the effective configuration if any source document changes, even when the selected logical profile stays the same.

---

## 8. Authority & Document Hierarchy
| Artifact | Role |
|----------|------|
| `OS-001-Design-Details-Reconciled-v2.2.md` | **Normative design specification** – final R1 reference for merge, identity, activation, and lock semantics. |
| `configuration.schema.json` | Machine‑readable envelope – must be updated in R2 to reflect UUIDv4, `contentHash`, and any new required fields. |
| `OS-001-Config-Contract.md` | High‑level contract – retains broader OS‑001 boundaries (independence of core OpenCode, protected‑setting rules, adapter isolation, etc.). |

---

## 9. Updated R1 Acceptance Checklist (for reviewer)
| # | Requirement | Demonstrated in v2.2 |
|---|-------------|-----------------------|
| 1 | Symmetric atomicity | Section 2 (both operands checked). |
| 2 | Previous generation | Manifest field `previousActivationGeneration`. |
| 3 | CAS recovery | § 5.2 (lock‑serialized compare‑and‑swap). |
| 4 | Lock identity | § 6 (host, PID, timestamp, verification steps). |
| 5 | Durability | § 5.4 (POSIX & Windows flush/rename details). |
| 6 | Profile provenance | § 7 (distinguishes selected profile from source documents). |

---

*The document now provides concrete, platform‑specific guarantees and a complete recovery protocol that satisfies the outstanding R1 concerns. Once approved, we can proceed to R2 schema reconciliation.*
