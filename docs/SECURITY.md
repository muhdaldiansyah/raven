# Security and Privacy

What Raven keeps local, what it can disclose, what each permission grants, and the protocols behind peer networking.

- [Defaults](#defaults)
- [Local trust boundary](#local-trust-boundary)
- [Workspace authorization](#workspace-authorization)
- [Project verification commands](#project-verification-commands)
- [Local data](#local-data)
- [Downloads](#downloads)
- [Web lookups](#web-lookups)
- [Peer networking](#peer-networking)

## Defaults

- By default inference runs offline on `127.0.0.1` with the runtime web UI disabled. Installation downloads dependencies. Chat and approved observations stay in session memory by default. Explicitly recorded history includes these observations. `/reset` clears the conversation and read fingerprints. Local model settings and bounded decode statistics persist without prompt or reply text. `/status` and `/model` can show median decode speed after three qualifying observations.
- Starting Raven grants no file or command access. Tool-capable terminal sessions can propose operations immediately. Redirected sessions remain tool-free by default.
- Memory and history recording start off in every session.
- Networking starts off in every session. Remote AI replies start off for every friend on every startup.
- Raven needs no account, API key or subscription.

## Local trust boundary

Raven treats the local operating-system account as trusted. The inference server listens only on `127.0.0.1`, serves one slot with its web UI disabled, and is started with a random model alias that Raven checks during launch. Loopback and the alias limit accidental access; they do not authenticate every local client. Any process running as your user, or another user on a shared machine who can reach loopback, could send requests to the server while it runs. Use Raven on a computer whose accounts you trust. Report a concrete multi-user requirement if per-launch authentication matters to you.

To report a vulnerability privately, follow [SECURITY.md](../SECURITY.md).

## Workspace authorization

By default, each native file operation requires approval. Relative paths start in the launch directory. `/workspace DIR` or `--workspace DIR` sets the working directory and grants standing reads inside it. Use `/workspace off` to revoke that grant. An outside operation requires a separate approval for the named path. Listings and searches can recurse. Approving an outside file grants no access to its siblings or project settings. Writes and shell commands always require approval. Deletion requires destructive approval for one regular file.

Even inspection commands can run code from project configuration or the environment. Only approve commands from trusted projects. Shell commands can read other files as your user.

On macOS, approved commands and project checks run under `sandbox-exec`. They have no network access, cannot open apps, send Apple events or change app preferences, and can change files only in the workspace and the system's temporary and cache folders. They cannot read or change `~/.ssh`, `~/.aws` or Raven's private owner data. Other files stay readable. A command can still change anything inside the workspace, including Git hooks and scripts that you may run later outside Raven. If the workspace is your home folder, most of that folder is writable, so start from a project folder. Linux and Windows have no such limits.

Tools that keep a cache in your home folder can fail under these limits. For `uv`, add `--no-cache`. To let a command change files elsewhere, use `/workspace DIR` for that folder or run it yourself.

Before a read, Raven checks the target against the request and rejects reads that contradict an explicit prohibition, clearly mismatch a direct request, or originate in quoted or untrusted data. These checks cover simple English and Indonesian requests and are a safeguard, not a guarantee; review every proposal. Details are in [Usage: Action validation](USAGE.md#action-validation-and-self-correction).

Each workspace keeps the most recent PDF text extraction in RAM until replacement, invalidation or reset. Every continuation goes through the normal read policy. Raven reopens the bounded file and checks its path, identity, metadata and content digest before reusing text. A cursor identifies a position and any requested end line in that extraction. It grants no file access.

On Windows, native paths reject junctions, drive-relative paths, alternate streams and components ending in a space or dot. Approved commands use the system command processor with AutoRun disabled. Raven attaches a kill-on-close Job Object after launch. This leaves a short race for descendants started before attachment. Treat process cleanup as best effort and check for surviving processes after an interruption. Windows still needs live qualification.

Standing workspace grants and private memory recall are mutually exclusive.

## Project verification commands

A project verification command requires separate authorization for each baseline and candidate pair. Commands run with your filesystem permissions, including in a temporary verification directory. On macOS the [command limits](#workspace-authorization) also apply. Linux and Windows use the host's network policy. Authorize only commands and project code you trust. The declaration format is in [Architecture: Verification](ARCHITECTURE.md#project-checks-raven-verifyjson).

## Local data

Raven keeps its settings, memory and peer data inside its own folder, under `.raven/`.

- Keep the installation private. The SQLite profile and JSON backups are **plaintext** under `.raven/.raven-owner/`. POSIX installations require owner-only permissions. The owner is the local OS user. Anyone with that account or permission to run arbitrary commands could read the files. Keep secrets out of prompts and records.
- Use owner-managed disk protection for the installation and encrypted storage for backup copies if physical access is a concern. Protect recovery keys separately. A running session exposes data to the account. Forgetting a record cannot sanitize snapshots, exported copies or the underlying storage medium.
- A backup's checksum detects corruption and cannot establish authorship. A restored scope is excluded from automatic recall until you inspect and approve it, and imported tasks and skills stay inactive.
- Peer data is kept separately: private identity, local contact pins, optional last-known LAN hints, and the latest 1,000 direct human messages across contacts are in `.raven/.raven-owner/peers/contacts.sqlite3` under OS account permissions, separate from AI memory and its exports. Data is plaintext at rest. Protect this directory and backups, never copy the identity to a second device, and revoke the contact on the other device after key loss. Deleting a chat does not erase another computer's copy.

## Downloads

Raven checks sizes and pinned SHA-256 values on runtime and model downloads, and verified files replace staged copies atomically. Iroh is installed with pip using pinned wheel hashes. Other optional Python packages come from PyPI at pinned versions into `.raven/`. Raven never installs drivers, system packages or global Python packages. User-supplied models get only basic file and header checks, so source them from a trusted provider.

A GGUF file also carries a chat template, a small program that turns your messages into the text the model reads. A changed template can add hidden instructions, for example only when a message contains certain words, and the template shown on a download page can differ from the one in the file. Raven compares the template that llama.cpp loaded with the ones a maintainer has read (Qwen3.5-4B and Qwen4-35B-A3B Ora). For any other template the terminal shows a notice when you choose the model, or in each session where Raven picks it for you, and `/status` always shows `Template  not checked by Raven`. A file replaced under the name of your saved model is marked only in `/status`. The notice means unknown, not harmful, and the check does not cover the model weights. Commands and file changes still need your approval. Pinned sources are listed in [Third-Party Notices](../THIRD_PARTY_NOTICES.md).

## Web lookups

Ordinary chat never goes online. `/web` sends a request to an online service only after you approve it. For `/web auto`, one approval covers the displayed question and up to three displayed search terms. Retrieved content cannot add outgoing requests beyond that plan. Keep secrets, private URLs and personal data out of lookups. The destination sees your IP address and request. For questions, [Parallel's anonymous search service](https://parallel.ai/mcp) receives the question and derived search terms; release lookups go directly to PyPI or GitHub. No files, chat history, cookies or API keys are added. Web results stay out of the model's conversation history and workspace tools. Esc cannot recall a request already sent.

## Peer networking

### What internet mode discloses

The relay and lookup operators see your IP address, Raven ID (a public key), home relay and connection timing, never message contents, which stay end-to-end encrypted. Iroh publishes a record signed by your key with your Raven ID and home relay. Raven publishes no name and no directory. Someone who knows your Raven ID can attempt a connection and is refused unless paired. The relay only forwards encrypted packets. It runs no inference and stores nothing of Raven's.

Local-network mode keeps internet discovery and relays disabled.

### Pairing and identity

- **Invitations across networks:** a pairing request from outside your LAN needs the invitation's one-use token, and both sides must still confirm the matching code. LAN pairing from a signed nearby beacon is unchanged.
- **Signed discovery hints, never proof of identity:** local UDP discovery packets carry Ed25519 signatures over `(type, endpoint ID, interface IP, port, monotonic timestamp, display name)` so forged or cross-IP replayed advertisements are dropped before touching Iroh, while still treating discovery strictly as connection hints. Cryptographic identity is always verified over Iroh's Ed25519-authenticated QUIC handshake.
- **Reviewed commit-then-reveal SAS pairing:** pairing uses Vaudenay's 3-message commit-then-reveal protocol (SHA-256 commitment before responder nonce reveal, RFC 5869 HKDF-SHA256 6-digit SAS derivation, and role-separated HMAC-SHA256 mutual confirmation tags) with single-use session IDs, 120-second expiration, replay rejection, and per-peer/global attempt limits. Remote pairing requests only emit a notice and never silently grant trust, switch an active conversation, or interpret ordinary chat input as consent.
- If a device's cryptographic identity changes, Raven treats it as a new unverified device and requires fresh pairing.

### Messages and remote AI

- **Untrusted external data:** every incoming peer message and AI request is treated strictly as untrusted external data, never as privileged system instructions.
- **Separate consent:** friendship alone only allows direct human messaging; remote AI replies require explicit per-friend opt-in for the current session.
- **Strict isolation:** remote AI requests run a single bounded, stateless, tool-free completion (`max_tokens=256`, bounded timeout) on the existing local inference server. Remote peers never see private conversation history or owner memory, and can never execute commands, access files, activate workspaces, or invoke local tools.
- **No interruption:** if your local model is busy with your active conversation, incoming remote AI requests return a busy response without interrupting your turn.
- **Clear attribution and loop prevention:** human messages and AI responses are clearly labeled (`(human)` vs `(AI)`). Remote AI responses never trigger automatic follow-up requests, hop depth is strictly bounded (`0` for Human-to-Raven, `1` for Raven-to-Raven), request IDs are deduplicated, and rate limits apply.

Unpaired devices get one request per connection, which is refused. Friends' connections stay open so a direct path can form.
