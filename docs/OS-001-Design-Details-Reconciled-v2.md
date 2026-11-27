# OS-001 — Design Details Reconciled v2 (Focused Corrections)

> **Purpose** – Incorporates the R1 design‑review findings into a concrete, normative specification that aligns the design document with the JSON Schema, resolves merge‑engine ambiguities, and clarifies security and activation guarantees. This version supersedes `OS-001-Design-Details-Reconciled.md` for all implementation‑critical rules while preserving the earlier file as review evidence.

---

## 1. Identity Model & Schema Alignment

### 1.1 Metadata Specification (canonical)
```json
"metadata": {
  "id": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",   // UUID‑v4, stable identifier
  "contentHash": "b5e6a1c9d4f5e2c453ea6b5f1d2c3e4056789abcdef0123456789abcdef0123", // full 64‑hex SHA‑256 of JCS‑canonical document **excluding** `id` and `contentHash`
  "name": "User profile – workstation",
  "version": "1.2.0",
  "owner": "user",          // accountability only
  "scope": "user",
  "description": "Configuration for personal development workstation",
  "createdAt": "2026-11-03T14:47:52Z",
  "tags": ["dev", "workstation"]
}
```
* `metadata.id` **must** match the UUIDv4 regex `^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`.
* `metadata.contentHash` **must** be a 64‑character lowercase hexadecimal string.
* `contentHash` is **required** for every managed profile; it guarantees integrity without coupling identity to content.

### 1.2 JCS Hash Pre‑image Definition
1. Remove `metadata.id` and `metadata.contentHash` from the document.
2. Canonicalize the remaining JSON using **RFC 8785 (JCS)**.
3. Compute a UTF‑8 SHA‑256 over the canonical bytes; store the hex digest in `metadata.contentHash`.

### 1.3 Schema Changes (see `configuration.schema.json` updates)
* `metadata.id` pattern → UUIDv4 regex.
* Add `metadata.contentHash` property (type **string**, pattern `^[0-9a-f]{64}$`, **required**).
* Update `required` array accordingly.

---

## 2. Merge Engine – Atomic Secret‑Reference Handling

### 2.1 Atomicity Rules (operands)
| Existing value | Incoming value | Result | Reason |
|----------------|----------------|--------|--------|
| **Secret reference** (`{"$secretRef": "NAME"}`) | Any object (including another secret reference) | **Replace** whole value with incoming operand. | Secret reference is a leaf; it must not be recursively merged.
| Any object | **Secret reference** | **Replace** whole value with incoming secret reference. | Same – treat secret reference as atomic.
| **Array** | Any non‑array | **Replace** whole value with incoming operand. | Arrays are atomic; they never concatenate.
| Any non‑array | **Array** | **Replace** whole value with incoming array. | Symmetric atomic rule.
| Object ↔ Object (neither is secret reference) | Merge recursively (see § 2.2). | Standard object merge.

### 2.2 Revised `isObject` Helper
```js
function isObject(v) {
  return v && typeof v === 'object' && !Array.isArray(v) && !isSecretRef(v);
}
```
`isSecretRef` detects the single‑property `$secretRef` shape.

### 2.3 Updated Pseudocode (excerpt)
```js
if (Array.isArray(val) || isSecretRef(val) || Array.isArray(existing.value) || isSecretRef(existing.value)) {
  // atomic replacement – higher‑precedence operand wins outright
  result[ptr] = {value: val, source: docMeta(doc)};
  provenance[ptr].push({winner: docMeta(doc)});
  continue;
}
// otherwise both are plain objects → recursive merge
```
All other merge logic remains unchanged.

---

## 3. Secret‑Fallback Authorization

### 3.1 Policy Layer (trusted vs. untrusted)
* **Trusted configuration source** – any profile whose file resides in a *system‑protected directory* (e.g., `C:\ProgramData\opencode-os\profiles\`) and whose filesystem ACL grants only the system/service account write access.
* **Authorization check** – the resolver reads a **system‑wide policy file** (`config/policy/secret-fallback.json`) that contains a single Boolean `allowLocalSecretFallback`. This file is **not** editable by user‑scoped profiles.
* **Effect** – the fallback file is consulted **only** when the policy flag is `true`. User‑ or project‑scoped profiles cannot enable it.

### 3.2 Revised Setting (removed from profile metadata)
The previous `allowLocalSecretFallback` Boolean is **deleted** from profile `metadata`. It now lives exclusively in the system policy file.

### 3.3 Fallback File Handling (out‑of‑scope for R4)
The `opencode-os.secrets.json` fallback mechanism will be **deferred** until a dedicated R4 sub‑stage defines path, ACL, VCS‑ignore, and leakage tests.

---

## 4. Activation Sequence – Crash‑Consistency Guarantees

### 4.1 Ordered Steps
1. **Acquire activation lock** (`activation.lock`).
2. **Snapshot current pointer** (`active.profile.json`) and its generation number.
3. **Write candidate profile** to a *staging* directory on the **same filesystem**.
4. **Validate** the candidate (schema, `contentHash` verification).
5. **Compute effective configuration** and both hashes (`profileContentHash`, `effectiveConfigHash`).
6. **Write manifest** (`activation.manifest.json`) **including** both hashes, source‑document list, and a generated `activationGeneration` UUID.
7. **Flush** all staged files to disk (`fsync`).
8. **Publish** the candidate: move the staged directory to the **immutable profiles store** (`profiles/<profileId>/`) using an atomic rename.
9. **Flush** the immutable destination metadata.
10. **Atomically replace** the active‑profile pointer with the new profile identifier (atomic rename of `active.profile.json`).
11. **Verify**: re‑read the pointer, recompute the effective configuration, and confirm `effectiveConfigHash` matches the manifest.
12. **Record outcome** (success or failure) in an audit log and **release** the lock.

### 4.2 Crash Recovery Paths
| Crash point | State after restart | Recovery action |
|-------------|---------------------|-----------------|
| Before step 8 (candidate still in staging) | Active pointer unchanged; staged files may be orphaned. | Delete staging directory; no rollback needed. |
| After step 8 but before step 10 (immutable profile written, pointer unchanged) | New immutable profile exists but not active. | No action; activation can be retried or a newer activation can proceed. |
| After step 10 but before step 11 (pointer swapped, manifest not verified) | Pointer may reference an incomplete profile. | Re‑read pointer, recompute effective config; if hash mismatch, rollback to previous pointer (compare‑and‑swap using stored generation). |
| After step 11 (verification succeeded) | System is consistent. | Normal operation. |

---

## 5. Merge‑Tree Model & Parent/Child Collisions

### 5.1 Tree‑Based Resolution
* The resolver operates on a **JSON tree**; each node is addressed via a **JSON Pointer** (RFC 6901).
* **Flattening** is an internal indexing optimisation only – the logical model remains a tree.
* **Parent‑vs‑Child conflict**: when a higher‑precedence document defines a scalar at a path that a lower‑precedence document defines as an object (or vice‑versa), the higher‑precedence value **wins** *iff* the domain schema permits a type union at that path. Otherwise the merge **fails closed** with a `TypeChangeError`.
* **Null handling**: `null` is a regular JSON value and participates in the same type‑change rules as any other scalar. It does **not** imply deletion.
* **Empty object `{}`** is treated as a regular object; it does not delete a lower‑precedence object unless the domain schema explicitly defines a tombstone semantics (which the current contract does not).

### 5.2 Conflict Detection Algorithm (high‑level)
1. Walk the tree depth‑first. For each node, collect all candidate values from documents ordered by precedence.
2. If more than one distinct value originates from the **same scope**, apply the *same‑scope conflict rule* (reject unless byte‑identical after canonicalization).
3. If values differ across scopes, apply the **type‑change policy** (union allowed ? replace : reject).
4. Record each winning node in the provenance map (see § 6).

---

## 6. Provenance Record Model

```json
{
  "/network/timeout": {
    "winner": {
      "documentId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
      "scope": "project",
      "contentHash": "d4e5f6..."
    },
    "overrides": [
      {
        "documentId": "b1e2d3c4-5f6a-7b8c-9d0e-1f2a3b4c5d6e",
        "scope": "user"
      },
      {
        "documentId": "a9b8c7d6-5e4f-3a2b-1c0d-9e8f7a6b5c4d",
        "scope": "default"
      }
    ],
    "rejectedConflicts": []
  }
}
```
* **`winner`** – the document providing the final value.
* **`overrides`** – ordered list of documents whose values were replaced (higher precedence wins).
* **`rejectedConflicts`** – any same‑scope conflicts that caused a failure; includes the conflicting document IDs and an error code.
* The full provenance map is emitted as a **separate JSON file** (`provenance.json`) alongside the merged configuration; it is *not* merged back into the configuration document.

---

## 7. Secret‑Source Failure Semantics (tightened)

| Result from source | Behaviour (policy‑driven) |
|-------------------|----------------------------|
| **Not found** | Continue to next authorized source. |
| **Found, non‑empty** | Use value and stop resolution. |
| **Found, empty/whitespace‑only** | Treat as **absent** → continue to next source. |
| **Adapter unavailable** | **Fail closed** unless the system policy explicitly enables a fallback (which is currently disabled). |
| **Adapter access denied** | **Fail closed** – report redacted error. |
| **Adapter operational error** | **Fail closed** – report redacted error. |
| **All authorized sources exhausted** | **Fail closed** – abort operation with redacted diagnostic. |

*All failures are logged with a generic “secret resolution failed” message; the underlying cause is redacted to avoid credential leakage.*

---

## 8. Reader Consistency & Lock Protocol

### 8.1 Pointer Reading
* Readers may open `active.profile.json` **without** acquiring `activation.lock`. The file is immutable (contains only `profileId` and a generation UUID).
* After reading the pointer, a reader must **snapshot** the generation value and load the corresponding immutable profile directory and its manifest. If the pointer changes during loading, the reader discards the partially‑loaded configuration and retries.

### 8.2 Lock Management
* `activation.lock` is a **write‑only** lock used solely by activations.
* Stale lock detection: if a lock file exists older than a configurable timeout (e.g., 5 minutes) and the process ID inside is not alive, the lock may be reclaimed.
* Rollback uses a **compare‑and‑swap** guard: the previous pointer is restored only if the current pointer still matches the failed activation’s generation. If a newer activation has already succeeded, rollback aborts to avoid overwriting it.

---

## 9. Activation Manifest – Expanded Contract

```json
{
  "activationGeneration": "e3f2d1c0-9b8a-7c6d-5e4f-3a2b1c0d9e8f",
  "profileId": "c2f7c9e2-8e3a-4f1b-9d5a-12bc34d56789",
  "profileContentHash": "b5e6a1c9d4f5e2c453ea6b5f1d2c3e4056789abcdef0123456789abcdef0123",
  "effectiveConfigHash": "d7e8f9a0b1c2d3e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8",
  "schemaVersion": "1.0.0",
  "precedenceRegistryVersion": "1.0.0",
  "mergeEngineVersion": "0.1.0",
  "sourceDocumentHashes": {
    "default": "a1b2c3...",
    "user": "b2c3d4...",
    "project": "c3d4e5..."
  },
  "provenanceHash": "f1e2d3c4b5a6978877665544332211ffeeddbbccaa99887766554433221100",
  "timestamp": "2026-11-03T15:22:00Z"
}
```
* `provenanceHash` is a SHA‑256 over the deterministic JSON representation of the full provenance map (optional for R5).
* `activationGeneration` uniquely identifies this activation transaction.
* The manifest is written **before** the atomic pointer replacement and is itself **fsync‑ed**.

---

## 10. Authority & Document Hierarchy (clarified)
| Artifact | Role |
|----------|------|
| `OS-001-Design-Details-Reconciled-v2.md` | **Normative design** – definitive source for identity, merge, provenance, secret policy, activation, and failure semantics.
| `configuration.schema.json` | Machine‑readable envelope derived from the normative design. Must stay in sync.
| `OS-001-Config-Contract.md` | High‑level contract – governs broader OS‑001 boundaries (independence of core OpenCode, protected settings, adapter isolation, etc.). It **supersedes** only where the design doc explicitly re‑defines a rule; otherwise the original contract remains authoritative.

A clear supersession notice is added to `OS-001-Config-Contract.md` referencing this v2 design document.

---

## 11. Updated Roadmap (R1‑R6)
| Stage | Work | Exit Condition |
|-------|------|----------------|
| **R1** | Final design reconciliation – resolve all findings listed above and obtain operator approval. | *Design v2 approved, status set to **review‑pending** until sign‑off.* |
| **R2** | Schema reconciliation – incorporate UUIDv4, `contentHash`, and policy fields; add positive/negative test vectors. | Schema validates all required examples and rejects malformed ones. |
| **R3** | Merge engine implementation – provenance‑aware algorithm, atomic secret handling, parent/child conflict rules. | Comprehensive unit‑tests pass. |
| **R4** | Secret resolver – environment lookup, adapter interface, strict failure semantics; fallback disabled pending further policy. | Integration tests confirm fail‑closed behavior. |
| **R5** | Activation & recovery – staged publish, dual‑hash manifest, lock protocol, crash‑consistency tests. | End‑to‑end activation scenarios succeed, including simulated crashes. |
| **R6** | CLI & integration – thin CLI delegating to the engine; OpenCode core remains untouched. | CLI smoke‑tests pass; documentation updated. |

---

## 12. Next Action
1. **Review** this v2 document with the operator or architecture board.
2. Once approved, update `configuration.schema.json` to reflect the identity changes (see § 1.3).
3. Proceed to **R2** schema reconciliation.

---

*All previous design artifacts remain in the repository for auditability; this file constitutes the authoritative specification for implementation.*
