# Networking

Optional peer-to-peer messaging between Raven installations, using [Iroh](https://github.com/n0-computer/iroh). Raven starts offline and works normally without networking.

> **Status: experimental and frozen.** Peer networking is outside Raven's alpha contract. It stays available, off at every start, and keeps its tests, but receives no new features. It may later move to a separate companion if repeated real use justifies maintaining it. Before any command is removed, this page will explain how to keep your contacts or delete local peer data. Private keys are never migrated silently. The security design behind pairing, discovery and remote AI is documented in [Security: Peer networking](SECURITY.md#peer-networking); measurements are in [Benchmarks](BENCHMARKS.md#peer-networking).

- [Connection modes](#connection-modes)
- [Pair and use](#pair-and-use)
- [Friends on another network](#friends-on-another-network)
- [Costs and constraints](#costs-and-constraints)
- [Retired: distributed computing](#retired-distributed-computing)

## Connection modes

Each `/online` asks how to connect:

- **1. Local network only:** zero-dependency local UDP discovery (IPv4 admin-scoped multicast `239.255.77.82:45829` with TTL=1 plus limited broadcast fallback). Internet discovery and relays stay disabled.
- **2. Internet and local network:** adds n0's public Iroh relays (`*.relay.n0.iroh.link`) and address lookup (`dns.iroh.link`), so approved friends on other networks can find each other by Raven ID. Iroh connects through a relay, then upgrades to a direct encrypted QUIC path by NAT traversal when the networks allow it. Otherwise the relay keeps carrying the encrypted traffic. No account, API key, VPN or server of your own is needed.

Each Raven remains independent and uses its own local model, identity, memory, context, and single inference server. Model-free devices support human messaging; if a device has no local model, it reports that AI communication is unavailable instead of downloading a model automatically.

## Pair and use

1. Launch `python3 run.py` on both computers on the same private local network, enter `/online`, and choose `1` or `2`.
   - On first use, Raven asks for explicit consent before installing verified Iroh 1.2.0 and asks you to choose a display name.
   - Raven automatically discovers nearby Raven instances and displays **Pairing requests**, **Friends** (`Online` / `Offline`), and **Nearby** devices. Duplicate display names are disambiguated with a short endpoint ID tag.
   - If networking is already active, `/online` opens the peer selection menu without restarting the network.
2. Select a nearby device to connect. Both computers run a commit-then-reveal 6-digit Short Authentication String (SAS) handshake bound to both Ed25519 endpoint identities and display a matching code (for example `Pairing code: 482 916`).
3. Confirm `y` on both computers only if the 6-digit code matches on both screens. Once both approve, Raven connects (`Connected to <device>.`) and stores the peer's persistent cryptographic identity.
4. After pairing once, Raven separates persistent peer identity from temporary IP/port addresses and automatically rediscovers and reconnects to previously approved friends after restarts, DHCP changes, or Wi-Fi/Ethernet transitions without re-pairing. If a device's cryptographic identity changes, Raven treats it as a new unverified device and requires fresh pairing.
5. Switch conversations and message naturally:
   - **Switch recipients:** press **Up** or **Down** when the input field is empty to cycle between personal Raven and approved friends (`Raven → teammate → Windows Raven → Raven`) without reopening `/online` or sending an LLM request. In Plain mode, use `/online` to pick a friend and `/leave` to return to personal Raven.
   - **Human-to-Human:** type any normal message when a friend is selected (`To <friend> ❯ `). Every outgoing and incoming message renders immediately in a single-line format (`You › ...`, `<friend> › ...`) with separate conversation history per recipient.
   - **Human-to-Raven:** prefix a line with `@raven <question>` to ask your friend's Raven directly (works even if your device has no local model).
   - **Raven-to-Raven:** prefix a line with `@ravens <question>` to have your local Raven formulate and send a request to your friend's Raven and display its answer.
   - Use `/friends` to manage friends/requests/blocked contacts and per-session AI access, and `/offline` to shut down all peer networking and discovery.
6. **Enable or disable remote AI replies:** remote AI communication starts **off** for every friend on every startup (default-deny). Open `/friends`, select an approved friend, and choose option `1` to allow or disable Raven AI replies for that friend. Removing or blocking a friend in `/friends` immediately revokes AI access and erases the local chat history.
7. **Discovery fallback and compatibility aliases:** if local UDP multicast/broadcast is blocked by firewall or VLAN isolation, `/online` reports that discovery is unavailable while preserving `/online [IP]`, `/invite`, and `/add` for manual ticket-based pairing and multi-adapter binding. `/talk` and `/leave` remain supported as compatibility aliases.

Switching to a friend restores up to the last 20 messages for that friend.

## Friends on another network

1. Both enter `/online` and choose `2. Internet and local network`. Raven shows `Online on the internet and your LAN (relay aps1-1.relay.n0.iroh.link).` If the relay is unreachable, it warns and continues on the LAN.
2. One enters `/invite` and sends the last line privately, for example in a chat. The invitation works once and expires after five minutes.
3. The other enters `/add <invitation>`. Both see a 6-digit pairing code. Compare it by voice or video call before answering `y`.
4. From then on, friends reconnect by Raven ID after restarts and network changes, without re-pairing and without IP addresses, ports or relay URLs.
5. Receipts and the `/online` friend list show the observed path: `Direct LAN`, `Direct Internet`, `Relayed Internet`, `Offline` or `Unreachable`. In `/friends`, the `Connection:` line adds RTT, connection time and `started via relay`. Raven shows Direct only once the selected IP path has received packets.

## Costs and constraints

Internet mode has costs. n0's public relays are free and rate-limited, with no service guarantee. An idle Raven in internet mode measured about 12 MB/hour of Iroh network probes. Strict NATs or blocked UDP keep a friendship relayed, with higher latency. An offline friend is reported after up to 5 s. Both devices need the same Raven revision.

Internet mode discloses your IP address and Raven ID to the relay and lookup operators; read [what internet mode discloses](SECURITY.md#what-internet-mode-discloses) before enabling it. Physical qualification between a Mac and a Windows PC, on the same LAN or across networks, has not been performed; see [Benchmarks](BENCHMARKS.md#peer-networking).

## Retired: distributed computing

Experimental distributed inference and RPC compute sharing (`ggml-rpc-server`, tensor/layer splitting, `/compute`, `--worker`, and Windows worker scripts) were retired from active Raven operation. Local qualification measured that loopback and Iroh RPC inference were slower than local Apple Silicon inference while adding substantial transfer overhead, an unauthenticated local TCP RPC surface, and cross-platform worker supervision complexity.

The research, measurements, negative results, reproduction procedures and the retired implementation are kept in the project's development history, outside this repository.
