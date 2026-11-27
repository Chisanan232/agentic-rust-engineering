# Security policy

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability. Use GitHub's
private vulnerability reporting on this repository ("Security" tab, "Report a
vulnerability"). Include affected version or commit, impact, and a minimal
reproduction using synthetic data only.

You can expect an acknowledgement within 7 days. This is a volunteer-run
project; there is no service-level agreement.

## Supported versions

No release has been published yet. Until `v0.1.0`, only the `main` branch is
supported and its contents may change without notice.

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

Releases are built from this repository only. Dependencies and CI actions are
pinned (CI actions by commit SHA) and reviewed when updated.
