# Security policy

## Reporting a vulnerability

Do not open a public issue containing exploit details for a suspected
vulnerability.

Pre-release limitation: this repository is private and has no published
security contact. GitHub private vulnerability reporting is not available on a
private repository. Until the repository is public, report to the repository
owner through the GitHub account that owns the repository, privately, and
share details only through that private channel. Private vulnerability
reporting and a named contact are expected to be set up, and this file updated,
before the first public release; until then no channel is guaranteed.

Include the affected commit, impact, and a minimal reproduction using
synthetic data only.

This is a volunteer-run project. There is no service-level agreement and no
guaranteed response time.

## Supported versions

No release has been published yet. Only the `main` branch is supported and
its contents may change without notice.

## Scope and threat model

ARE ships skills (instructions), optional local utilities and synthetic
fixtures. In scope: utilities executing unexpected code, writing or deleting
outside their documented scope, leaking data, making network calls or
installing tools without being asked, and skill content that induces unsafe
agent behavior (for example weakening security checks or hiding failures).

Design rules that reports are measured against:

- Utilities are local-only, read-only by default, and state their side effects.
- No telemetry, no silent tool installation, no credential access.
- Third-party text and tool output are treated as untrusted data.

## Dependencies and supply chain

No release or package has been published. The CI workflow pins its actions by
commit SHA; keep that practice and review them when updated.
