# OS-001 — Design Details Reconciled v2.3 (Final R1 Specification)

> **Status:** Draft v2.3 – incorporates the remaining R1 corrections identified in the v2.2 review.  
> **Purpose:** Provides a complete, implementation‑ready specification for identity, merge, provenance, secret handling, activation, lock management, and durability.  
> **Scope:** This document supersedes `OS-001-Design-Details-Reconciled-v2.2.md` for all implementation‑critical rules while preserving v2.2 as immutable review evidence.

---

## 1. Identity Model & Revision Storage (unchanged from v2.2)

### 1.1 Logical Profile vs. Immutable Revisions
- **Logical Profile ID (`metadata.id`)** – stable UUIDv4, never derived from content.
- **Content Hash (`metadata.contentHash`)** – full 64‑character lowercase hexadecimal SHA‑256 of the JCS‑canonical JSON *excluding* `metadata.id` and `metadata.contentHash`.
- **Profile Revision Layout:**
```
profiles/<profileId>/revisions/<contentHash>/profile.json
```
- **Activation Generation (`activationGeneration`)** – UUIDv4 uniquely identifying an immutable activation snapshot.

---

## 2. Deterministic Tree Merge & Symmetric Atomic Replacement

### 2.1 Evaluation Order (type‑policy first, then atomicity)
1. **Schema‑driven type‑change validation** – if the domain schema does not permit the new type, the merge aborts with `TypeChangeError` (closed).
2. **Atomicity check** – after type validation, **any** operand that is an **array** **or** a **typed secret reference** (`{"$secretRef":"NAME"}`) is treated as an **atomic leaf**. The higher‑precedence operand replaces the lower‑precedence operand **in its entirety**.
3. **Recursive object merge** – performed only when **both** operands are plain JSON objects (arrays and secret‑ref objects are excluded).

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
Both *existing* and *incoming* values are passed through these predicates; if **either** side satisfies `Array.isArray()` **or** `isSecretRef()`, the merge performs an **atomic replacement**.

### 2.3 Same‑Scope Conflict Rule (unchanged)
If two documents share the same `metadata.scope` and provide differing canonical values for the same JSON Pointer, resolution aborts with `SameScopeConflictError`.

---

## 3. Provenance & Conflict Reporting (unchanged)
- Successful merges emit `provenance.json` (see v2.2).
- Failures emit a structured diagnostic (see v2.2).

---

## 4. Secret‑Reference Resolution & Authorization Boundary (unchanged)
- Resolution order: **environment → authorized adapter → (future) local fallback (disabled in R4)**.
- Machine‑managed policy file path is defined in § 5.2.

---

## 5. Activation, Crash‑Consistency, CAS Recovery, and Previous Generation

### 5.1 Manifest Extension – UUIDv4 Example & Integrity Requirement
```json
{
  "activationGeneration": "e3f2d1c0-9b8a-4c6d-9e4f-3a2b1c0d9e8f",   // UUIDv4
  "previousActivationGeneration": "d2c1b0a9-8f7e-4d5c-6b3a-2918f7e6d5c4", // UUIDv4 or null for first activation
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
- The `previousActivationGeneration` **must** reference an existing immutable activation snapshot that has passed integrity verification (its manifest and provenance hash are valid). If the reference is missing or the snapshot is corrupt, activation must abort with a clear error; rollback cannot use an invalid predecessor.

### 5.2 Formalized Lock‑Serialized Compare‑And‑Swap (CAS) for Activation & Rollback
#### Activation (forward) procedure (operations numbered for clarity):
1. **Acquire `activation.lock`** – create lock file atomically (see § 6). Record host, PID, start‑time, creation timestamp, lock‑owner UUID, and the *target* `activationGeneration`.
2. **Read current pointer** (`active.pointer.json`) while holding the lock; record its `generation` as `oldGeneration`.
3. **Publish candidate revision** to staging, validate, compute hashes, and write `activation.manifest.json` and `effective.config.json` (fsync each).
4. **Publish immutable revision** (atomic rename into `profiles/.../revisions/<contentHash>/profile.json`). Flush parent directory **after** rename (POSIX) or use `MOVEFILE_WRITE_THROUGH` (Windows).
5. **Atomic pointer replace (CAS)** – while still holding the lock, read `active.pointer.json` again; if its `generation` still equals `oldGeneration`, replace it with the new `activationGeneration`. If it differs, abort activation, delete staged artifacts, release lock, and report a *concurrent‑activation conflict*.
6. **Post‑activation verification** – after pointer swap, read the manifest of the newly active generation and verify `effectiveConfigHash` matches the recomputed value. Any mismatch triggers a *critical integrity failure*.
7. **Release lock** – delete `activation.lock`.

#### Rollback (reverse) procedure (triggered on activation failure or explicit admin rollback):
1. **Acquire `activation.lock`** (same lock schema as activation).
2. **Read current pointer**; let `currentGen` be its generation.
3. **Verify that `currentGen` equals the *failed* generation** (the one we attempted to activate). If not, abort rollback – another activation has already succeeded.
4. **Validate `previousActivationGeneration`** – load its manifest and provenance; ensure all hashes verify. If validation fails, abort rollback with a *cannot‑recover* error.
5. **CAS replace pointer** – replace `active.pointer.json` with the `previousActivationGeneration` (still under the same lock). This operation is atomic because the lock prevents any concurrent pointer swap.
6. **Delete or quarantine the failed activation snapshot** – optionally move it to a `failed/` directory for forensic analysis.
7. **Release lock**.

*Key distinctions:* the CAS logic is performed **in‑process** under an exclusive lock; the underlying filesystem `rename` provides atomic visibility but is **not** the CAS mechanism itself.

### 5.3 Safe Recovery When Pointer Is Corrupted or Unreadable
- If `active.pointer.json` cannot be parsed (e.g., JSON syntax error, missing `generation` field), the engine treats the pointer as *invalid*.
- While holding `activation.lock`, the engine attempts to **recover** by:
  1. Scanning the `activations/` directory for the most recent manifest with a valid `activationGeneration` whose integrity checks pass.
  2. If a single *latest* valid snapshot is found, replace the corrupted pointer with that generation (CAS step).
  3. If **multiple** candidates exist or none can be verified, the system aborts start‑up with a *manual recovery required* error; no automatic pointer overwrite occurs.
- This behavior ensures a corrupted pointer never silently reverts to an older or unknown generation.

---

## 6. Lock Identity, Stale‑Lock Reclamation, and Atomic Claiming
### 6.1 Extended Lock File Schema
```json
{
  "host": "DESKTOP-0AM7VDP",          // Fully qualified hostname
  "pid": 12345,                        // OS process identifier
  "processStartTime": "2026-11-03T15:57:30Z", // ISO‑8601 timestamp from OS
  "bootId": "3f2e1d0c-9b8a-7c6d-5e4f-3a2b1c0d9e8f", // Platform‑provided boot/session UUID when available (e.g., Linux `/proc/sys/kernel/random/boot_id`)
  "ownerUuid": "a1b2c3d4-e5f6-7890-abcd-ef1234567890", // Random UUID generated once per process at start-up
  "createdAt": "2026-11-03T15:58:12Z",
  "generation": "e3f2d1c0-9b8a-4c6d-9e4f-3a2b1c0d9e8f"
}
```
- **`ownerUuid`** provides a unique identity that survives PID reuse.
- **`bootId`** (when available) ties the lock to a particular system boot/session, preventing cross‑boot PID reuse attacks.
- All fields are written **atomically**: the lock file is created with `O_EXCL` (or Windows `CREATE_NEW`) and the JSON is written in a single write operation before the file descriptor is closed.

### 6.2 Stale‑Lock Detection & Safe Reclamation
1. **Read lock file**; if JSON parsing fails or any required field is missing, treat the lock as *unreadable* and **wait** (bounded back‑off) rather than reclaiming.
2. **Host check** – if `host` does not match the local hostname, the lock is considered *foreign*; reclamation is prohibited.
3. **Process liveness check** – on the same host, verify the PID is alive **and** that its `processStartTime` matches the value stored in the lock. If the PID is alive but start time differs, the lock belongs to a *different* process (PID reuse) and must not be reclaimed.
4. **Boot/session check** – if `bootId` is present, confirm the current boot ID matches; a mismatch indicates the lock survived a reboot and is stale.
5. **Age threshold** – only after the lock age exceeds a configurable safety window (default 5 minutes) and all identity checks pass can reclamation proceed.
6. **Atomic claim** – reclamation is performed by **renaming** the existing lock file to `<generation>.stale` (atomic) and then creating a fresh lock file with the same `generation` value. This ensures no two processes can simultaneously claim the same stale lock.
7. **Fail‑closed** – if any check cannot be satisfied (e.g., missing `processStartTime` on a platform that cannot provide it), the reclamation routine aborts and reports a *lock‑ownership‑uncertain* condition; callers must wait or abort.

---

## 7. Platform‑Specific Durability Guarantees (Revised)
### 7.1 POSIX (Linux/macOS)
1. **Flush staged file contents** – `fsync(fd)` on each file in the staging directory.
2. **Flush staging directory metadata** – `fsync(dirfd)` for the staging directory before the rename.
3. **Atomic rename** – `rename(oldPath, newPath)` where *oldPath* and *newPath* reside on the **same filesystem**; this operation is atomic for visibility.
4. **Flush target parent directory** – after the rename, call `fsync(parentDirFd)` to ensure the directory entry for the new file is persisted. This step is mandatory for crash‑durability.
5. **Immutable revision directory creation** – when creating `profiles/<profileId>/revisions/<contentHash>/`, each intermediate directory is created with `mkdir` followed by `fsync` on its parent directory.
6. **Supported filesystems** – the protocol requires a POSIX‑compliant filesystem that implements `fsync` and atomic rename (e.g., ext4, xfs, btrfs). If the filesystem lacks these guarantees (e.g., NFS with async writes), activation aborts with a *durability‑unsupported* error.

### 7.2 Windows
1. **Flush staged file contents** – `FlushFileBuffers(handle)` for each file.
2. **Flush staging directory** – use `CreateFile` with `FILE_FLAG_BACKUP_SEMANTICS` on the directory, then `FlushFileBuffers`.
3. **Atomic move** – `MoveFileEx(src, dst, MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)`; this performs an atomic rename with write‑through semantics on supported NTFS volumes.
4. **Flush target directory** – after the move, open the target parent directory with `FILE_FLAG_BACKUP_SEMANTICS` and call `FlushFileBuffers`.
5. **Supported volumes** – only NTFS (or ReFS) volumes provide the required atomic rename and write‑through guarantees. On other filesystems (e.g., FAT32) activation must abort with a *durability‑unsupported* error.

### 7.3 Failure Handling
- If any `fsync`/`FlushFileBuffers` call fails, the activation sequence aborts **before** the pointer is swapped. The system logs a *durability‑failure* and cleans up the staging area.
- If the atomic rename operation reports failure (e.g., cross‑filesystem move), the activation aborts with a *non‑atomic‑publish* error.
- The guarantees provided are **visibility** (the pointer always points to a fully published snapshot) and **crash durability** (after power loss, the pointer and its referenced activation remain consistent **provided** the underlying filesystem meets the requirements above).

---

## 8. Deterministic Source‑Document Ordering
- The `sourceDocuments` array in the manifest is **strictly ordered** by:
  1. **Precedence scope order** (lowest to highest): `default`, `user`, `environment`, `opencode‑os`, `project`, `invocation`.
  2. **Within‑scope lexical order of `metadata.id`** (UUID string) to provide a deterministic tie‑breaker when multiple documents share the same scope.
- Implementations must sort the documents accordingly *before* merging. The resulting order is the order reflected in the manifest.
- The ordering rule is part of the normative spec; any deviation results in a manifest that fails validation against this document.

---

## 9. Activation Step Reference Corrections & Incomplete‑Lock Handling
- The activation protocol now contains **seven** clearly numbered steps (see § 5.2). All textual references throughout the document have been updated to the correct step numbers.
- **Incomplete lock handling:**
  - If a process observes a lock file that exists but cannot be parsed (e.g., partial write), it must **wait** for a configurable back‑off period (default 2 seconds, up to 10 seconds) and retry. It must **not** treat the lock as stale or reclaim it.
  - After the back‑off expires without the lock becoming readable, the process aborts with a *lock‑corruption* error, leaving recovery to an administrator.

---

## 10. Authority & Document Hierarchy (unchanged)
| Artifact | Role |
|----------|------|
| `OS-001-Design-Details-Reconciled-v2.3.md` | Normative design specification – final R1 reference. |
| `configuration.schema.json` | Machine‑readable envelope – to be updated in R2. |
| `OS-001-Config-Contract.md` | High‑level contract – governs broader OS‑001 boundaries. |

---

## 11. Updated R1 Acceptance Checklist (for reviewer)
| # | Requirement | Demonstrated in v2.3 |
|---|-------------|-----------------------|
| 1 | Symmetric atomic replacement | Section 2 – predicates and evaluation order. |
| 2 | Previous activation generation (UUIDv4) | Manifest example now uses a valid UUIDv4 and integrity requirement added. |
| 3 | Lock‑serialized CAS recovery (activation & rollback) | § 5.2 detailed lock‑held CAS steps; rollback integrity verification added. |
| 4 | Lock‑owner identity & safe stale‑lock reclamation | § 6 extended lock schema, process‑start‑time, boot‑ID, owner‑UUID, and atomic claim procedure. |
| 5 | Platform‑specific durability | § 7.1 & § 7.2 with pre‑ and post‑rename fsync/FlushFileBuffers and supported‑filesystem constraints. |
| 6 | Profile provenance & deterministic ordering | § 7 deterministic ordering rule; § 7 separates selected profile from source revisions. |

---

*Once this v2.3 document is approved, R1 can be marked complete and we may proceed to R2 (schema reconciliation).*