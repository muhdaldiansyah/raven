# Security Policy

## Supported versions

Raven is a supervised alpha. Security fixes target `main` and the latest tagged prerelease once available.

## Reporting a vulnerability

Please report security problems privately. Do not open a public issue, discussion or pull request for them, and do not attach logs, memory exports or private files.

1. If available, use **Security → Report a vulnerability** in the [repository](https://github.com/muhdaldiansyah/raven/security). GitHub shares private reports with authorized maintainers.
2. Describe the affected revision, operating system, the steps to reproduce with synthetic data, what happened, and what you expected.
3. Please indicate whether you would like public credit. The acknowledgement target is seven days.

If that option is unavailable, use the [security contact request](https://github.com/muhdaldiansyah/raven/issues/new?template=security-contact.yml). **This request is public.** Leave the title unchanged and provide no details. Wait for a private channel before sending evidence.

Repository owners or administrators must separately [enable private vulnerability reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository). Verify that a contributor can access the form before advertising it as active.

## In scope

- An operation that runs, writes, deletes or reads outside its approval or outside the selected workspace.
- Untrusted content (files, tool output, web results, peer messages) that grants a permission, triggers a tool call without approval, or reaches the conversation it should be excluded from.
- Disclosure of local data (memory, history, peer identity, file contents) to the network or to a peer without consent.
- Tampering with pinned downloads that passes verification.

## Out of scope

- Other processes or users running under the same operating-system account. Raven treats the local account as trusted; see [the threat model](docs/SECURITY.md#local-trust-boundary).
- Model output quality, including wrong answers that Raven reports as unverified.
- Vulnerabilities in llama.cpp, model files or Python packages themselves. Report those upstream; tell us if Raven's pinned version needs an update.

The full description of permissions, local data and network behaviour is in [docs/SECURITY.md](docs/SECURITY.md).
