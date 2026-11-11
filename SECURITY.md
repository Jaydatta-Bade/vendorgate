# Security policy

VendorGate is a portfolio project, not a hosted service. It still follows the
controls in [ADR-0007](docs/adr/0007-guardrails-and-security-baseline.md).

## Reporting a vulnerability

Please report suspected vulnerabilities privately through GitHub's
"Report a vulnerability" (private security advisory) on this repository,
not in a public issue. Include the affected version or commit, steps to
reproduce, and the impact you expect.

You can expect an acknowledgement within a week.

## Scope

In scope: this repository's code, container and CI configuration.
Out of scope: the separately maintained ClauseLens and AnchorAG projects,
and third-party services.

## Sample data

All vendors, contracts and policies under `data/` are fictional. Never commit
real contracts, personal data or credentials; the gitleaks pre-commit hook
and CI audit are there to catch mistakes, not to replace care.
