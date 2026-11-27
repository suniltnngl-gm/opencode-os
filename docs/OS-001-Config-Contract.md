# OS-001 — Portable Configuration and Customization Contract

> **Status:** Design proposal — not implemented or runtime-enforced  
> **Version:** 0.1.0  
> **Schema:** JSON Schema Draft 2020-12  
> **Scope:** OpenCode OS configuration, optional customization, portability, adapter overlays and recovery

## 1. Purpose and boundary

OS-001 defines a portable configuration contract for an optional OpenCode OS enhancement layer.

**OpenCode remains independently usable. OpenCode OS customization must be independently enabled, disabled, upgraded, or removed without making the OpenCode core or a project permanently dependent on it.**

This document is a design proposal for the existing OpenCode OS repository. It does not change the repository's frozen v0.1 command scope, implement a configuration loader, modify OpenCode configuration, install integrations, or authorize provider/agent execution.

## 2. Canonical formats

- **Configuration document:** UTF-8 JSON.
- **Schema language:** JSON Schema Draft 2020-12.
- **Canonical schema location:** `config/schemas/configuration.schema.json`.
- **Contract location:** `docs/OS-001-Config-Contract.md`.
- **Canonical content identity:** SHA-256 over RFC 8785 JSON Canonicalization Scheme (JCS) bytes.
- YAML, TOML, JSONC, or other formats may be supported later as import formats, but must be converted to canonical JSON before validation, hashing, merging, or activation.

The schema validates the common configuration envelope. Domain-specific setting keys must be validated by additional schemas owned by the relevant subsystem or adapter. Unknown setting keys are not implicitly trusted merely because the envelope accepts them.

## 3. Configuration envelope

Every managed configuration document has:

- `$schema`: schema URI.
- `schemaVersion`: version of the envelope contract.
- `metadata.id`: stable profile/document identifier.
- `metadata.version`: semantic version of this profile document.
- `metadata.owner`: accountable owner (`system`, `user`, or `project`).
- `metadata.scope`: precedence scope.
- `settings`: configuration values.

Ownership and scope are different concepts. **Owner** identifies who is accountable for the document; **scope** determines where it participates in precedence resolution. A project-scoped document, for example, must identify its project owner.

The schema is intentionally an envelope. It does not grant a project permission to set protected machine-wide or security-sensitive settings.

## 4. Scope precedence

The v1 precedence order, lowest to highest, is:

1. `default`
2. `user`
3. `environment`
4. `opencode-os`
5. `project`
6. `invocation`

A higher-precedence scope may override a lower-precedence value only where the setting's domain schema and security policy permit it.

A future scope must be added through a versioned precedence registry and a contract amendment. Unknown scopes are rejected; implementations must not guess where to insert them. A future `session` scope may be considered between `project` and `invocation`, but is not active in v1.

## 5. Deterministic merge and conflict policy

The merge algorithm is deterministic:

1. Load documents in the declared scope order.
2. Validate each document against the envelope schema and its applicable domain schemas.
3. Merge JSON objects recursively by key.
4. For scalar values, a permitted higher-precedence value replaces the lower-precedence value.
5. Arrays are atomic values: a higher-precedence array replaces the entire lower-precedence array. Arrays are never implicitly concatenated.
6. A different value at a higher scope is recorded in the provenance/conflict report, including both source scopes and the winning source.
7. Conflicting definitions at the same precedence scope fail closed unless the values are byte-equivalent after canonicalization.
8. A type change at the same setting path is rejected unless that setting's domain schema explicitly permits the union of types.
9. Protected settings (permissions, execution approvals, tool grants, credential policy, and other security invariants) cannot be escalated by precedence alone. Such changes require the applicable explicit authorization outside ordinary configuration merging.
10. There is no general `--force` bypass in v1.

A missing key means “no opinion”; it does not delete a lower-scope value. `null` is an ordinary JSON value only where the domain schema allows it. V1 does not define implicit deletion/tombstone semantics.

The resolver must emit the effective value and its provenance. It must also report overridden values and rejected conflicts. It must never silently resolve same-scope ambiguity.

## 6. Ownership and provenance

Each source document must declare `metadata.owner` and `metadata.scope`. The runtime must additionally record source identity (path or source identifier), content hash, schema version, load time, and whether the document was accepted.

The owner field is an assertion to validate against the source location and applicable project policy; it is not an authorization grant. A project cannot claim system ownership by writing `"owner": "system"`.

The effective configuration report must identify the winning source for each resolved setting. Sensitive values and secret references must be redacted from logs.

## 7. Versioning and identity

Two version concepts are distinct:

- `schemaVersion` identifies the configuration-envelope contract.
- `metadata.version` is Semantic Versioning (SemVer) for the profile document.

The runtime must not automatically activate a profile merely because its SemVer is greater. Activation is an explicit lifecycle operation subject to compatibility checks.

The exact content identity is a SHA-256 digest of the JCS-canonicalized document. A digest identifies exact content; SemVer communicates intended compatibility. Timestamps are audit metadata and are not version-ordering authorities.

Schema compatibility rules:

- Patch: clarifications or compatible corrections that do not change accepted document meaning.
- Minor: additive optional fields or scopes that preserve existing behavior.
- Major: breaking envelope, precedence, or merge semantics.

A profile that declares an unsupported schema version must be rejected, not partially interpreted.

## 8. Secret references

Raw credentials must not be stored in configuration documents, examples, generated reports, or Git.

V1 defines a typed secret reference:

```json
{
  "$secretRef": "OPENROUTER_API_KEY"
}
```

The default environment-variable convention is:

```text
OPENCODE_OS_SECRET_OPENROUTER_API_KEY
```

An optional OS credential-store adapter may be added later. Secret resolution occurs only at the point where an authorized adapter consumes the secret. Resolved secret values must not be written into merged configuration files, caches, manifests, or logs.

A missing secret causes the dependent adapter operation to fail closed with a redacted diagnostic. The system must not silently switch providers or use another credential.

A VCS-ignored local secret file is not part of the v1 default. If introduced later, it requires a separate format, permission model, lifecycle and leakage tests.

## 9. Overlay activation and atomicity

An overlay is staged and validated before it becomes active:

1. Capture the current active-profile pointer and effective-configuration hash.
2. Write the candidate into a staging directory on the same filesystem as the managed profile store.
3. Validate envelope, domain schemas, compatibility, ownership and security policy.
4. Generate a manifest containing source hashes, schema versions, merge-engine version and provenance.
5. Move the validated candidate into an immutable versioned profile directory.
6. Atomically replace the small active-profile pointer/manifest on the same filesystem.
7. Re-read and verify the active pointer and effective configuration.
8. Record success or restore the previous pointer and report recovery.

The implementation must not claim cross-volume atomicity. If the filesystem cannot provide the required atomic replacement, activation must fail closed or use a separately verified platform-specific transaction strategy.

The default OpenCode configuration is not destructively rewritten. OpenCode OS should prefer a separate managed overlay/projection. If a host integration later requires a generated configuration file, it must preserve the user's original file, use a verified replacement strategy, and keep rollback independent of the active overlay.

## 10. Caching

A merged-configuration cache is an optimization only, never an authority.

Its cache key must include the canonical hashes of all input documents, schema versions, precedence-registry version and merge-engine version. A mismatch invalidates the cache and requires recomputation. Secret values must never enter the cache.

The initial reference implementation may omit caching until correctness and lifecycle behavior are verified.

## 11. Profiles and lifecycle

The profile states are:

- **DEFAULT:** standard OpenCode configuration; no OpenCode OS enhancement dependency.
- **ENHANCED:** explicitly selected, validated OpenCode OS overlays are active.
- **DISABLED:** OpenCode OS enhancements are inactive; standard OpenCode behavior remains available.
- **RECOVERY:** a previously verified profile or the default baseline is being restored.

Disable is not uninstall. Reset is not deletion. Uninstalling OpenCode OS is not uninstalling OpenCode. These operations must remain separate.

## 12. Adapter contract

Each optional adapter must declare identity, version, configuration schema, dependencies, health state, required permissions, activation state, disable behavior and recovery behavior.

An unavailable or invalid optional adapter must not prevent unrelated capabilities from operating. Adapter activation must not create implicit MCP, plugin, agent, provider, or project permissions.

## 13. Test harness design

A future `tests/configuration/` suite should cover at least:

- Valid and invalid envelope documents.
- Unsupported schema versions.
- Scope ordering and deterministic object merge.
- Array replacement (not concatenation).
- Same-scope conflicts.
- Higher-scope overrides and provenance.
- Protected-setting escalation rejection.
- Secret reference validation, missing-secret failure and redaction.
- SemVer compatibility and content-hash stability.
- Interrupted activation and rollback.
- Cache invalidation.
- Default/enable/disable/reset transitions.
- Multiple projects and relocated project roots.
- Optional adapter failure isolation.

These are test requirements, not test results. No test harness is implemented by this document.

## 14. Contract amendment governance

Changes to this contract require:

1. A scoped proposal identifying the affected invariant or rule.
2. Compatibility and migration analysis.
3. Schema and precedence-registry version impact.
4. Tests covering existing and new behavior.
5. Review of security, portability and recovery implications.
6. Explicit operator approval before implementation.
7. Verification evidence and a recorded disposition.

A design proposal, passing schema validation, or agent recommendation is not itself implementation authorization.

## 15. Non-goals for OS-001

This proposal does not implement a CLI, configuration loader, overlay engine, secret backend, cache, adapter registry, OpenCode plugin, MCP, provider setup, or automatic project mutation. Those require separate implementation scopes and verification.

## 16. Exit criteria

OS-001 may be marked design-verified when the envelope, ownership model, precedence, merge/conflict policy, versioning, secret references, activation/rollback contract, portability rules and test scenarios have been reviewed and accepted.

**Foundational rule: standard OpenCode remains the permanent fallback; customization is optional, portable, isolated, reversible and independently governed.**
