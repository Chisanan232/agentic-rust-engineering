# Security policy

## Reporting a vulnerability

Do not open a public issue containing exploit details for a suspected
vulnerability.

The reporting channel is GitHub private vulnerability reporting (security
advisories): open the repository's Security tab and choose "Report a
vulnerability". The project publishes no e-mail address or other private
contact.

This channel depends on a repository setting. It exists only while a
maintainer has enabled private vulnerability reporting for this repository, and
GitHub does not offer it on a private repository. If the "Report a
vulnerability" option is not shown, the channel is not enabled and no private
channel is guaranteed; in that case do not post exploit details anywhere
public.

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
