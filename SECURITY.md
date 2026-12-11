# Security

Report suspected security issues privately to the repository maintainer. Include the version, deployment shape and affected path. Remove credentials and live operational data from your report.

## Trust boundaries

Relaysill uses a local SQLite database per organization. The OS account can administer users and source targets. Treat possession of the SQLite file or service account as access to the whole deployment. Run as a dedicated user, keep database and backups on restricted local storage, and use distinct hosts and databases for organizations serving separate trust domains.

| Risk | Control |
|---|---|
| Broken access control | A server-side role check protects mutating endpoints, source administration and financial/support detail. The role and live session are rechecked inside case-write transactions. Disabled accounts lose sessions. All ordinary cases are shared within the organization. Keep restricted financial or support text out of case notes. |
| Unauthorized decision | Case owner or administrator proposes and resolves. A distinct approver approves or returns. Version checks and the single active case constraint prevent stale writes and duplicate active cases. The desk records decisions without executing supplier, order or payment changes. |
| Session theft and CSRF | Scrypt password derivation with per-account salt. Session tokens are random and stored as digests. Cookies are HttpOnly and SameSite Strict. Form tokens protect authenticated POSTs. Sign-in uses an independent cookie token, with a process-wide attempt limit. Use secure cookies and a managed TLS proxy for remote access. |
| Injection and file access | Bound parameters for request-derived SQL. Autoescaped templates, strict content policy, cache restrictions, and bounded payloads. Browser routes cannot register a source or ask for an arbitrary URL or filesystem path. Trusted OS configuration supplies source targets. |
| Connector misuse | Reject URL passwords, query strings and redirects. Read-only source DB. HTTP allowed only for configured loopback targets, with no authentication token. HTTPS uses normal certificate checking. Network egress restrictions remain the deployer's responsibility. |
| Integrity and availability | Transactions commit provenance and checkpoints atomically. Case decisions append through the application; an OS administrator can alter SQLite. Use restricted backups for recovery. Caps on batches, form data, connection count and active snapshot rows limit resource use. Retain and monitor source history on a local filesystem. |

Authentication is local. This release has no SSO, MFA, per-tenant database sharing, record-level case assignments, independent audit witness or network intrusion detection. Browser checks do not constitute a conformance certification. Treat recommendations as operator decision support. See the [operator guide](docs/operator.md) for recovery and deployment assumptions.
