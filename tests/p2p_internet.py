"""Cross-network P2P qualification for Raven internet mode.

local    Two independent Raven network processes on this computer, each with its own identity and
         storage, in internet mode with LAN discovery off. Pairs them with /invite, /add and SAS, then
         measures connection paths, latency, restart recovery, refusal of strangers and /offline.
         One computer cannot prove cross-network connectivity: its direct paths stay on this host.
measure  Quit Raven first. Uses this computer's own Raven identity to measure an already paired
         friend on another network: connection time, path over time, round trips, one message and,
         optionally, one remote AI request the friend has allowed.
stranger An unpaired identity asks a running Raven for status, a message, AI and pairing without an
         invitation. Every request must reach that Raven and be refused by it.
idle     Idle internet-mode traffic and CPU of one Raven network with a throwaway identity, from Iroh's
         own transport counters (payload bytes; macOS nettop measured about 7% more on the wire).
record   The public DNS name of a Raven ID's address record, to inspect what Iroh publishes.
tui      Two real Raven terminals choose Internet in /online, pair with /invite, /add and SAS, exchange
         messages, show the connection path, restart and reconnect, then go /offline. macOS and Linux.

Run from the Raven folder after Raven has installed Iroh (enter /online once), or with the Iroh wheel
importable (see README).
"""
import argparse
import json
from pathlib import Path
import secrets
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _network(home, name, *, fake_ai=False):
    """Internet mode without LAN discovery. fake_ai answers allowed AI requests without a model."""
    from raven.peers.network import Network
    ai = {"ai_handler": lambda _peer, _key, kind, text: f"{kind} question received ({len(text)} chars)",
          "ai_available": lambda: True} if fake_ai else {}
    return Network(home, name, lambda _m: None, None, internet=True, discovery_port=0, **ai)


async def _watch(node, peer, seconds):
    """Sample the observed path until it is direct or seconds pass."""
    import asyncio
    start, samples = time.monotonic(), []
    while time.monotonic() - start < seconds:
        link = node.link(peer)
        samples.append((round((time.monotonic() - start) * 1000), link.get("path"), link.get("rtt_ms")))
        if str(link.get("path", "")).startswith("Direct"):
            break
        await asyncio.sleep(0.05)
    return samples


COUNTERS = ("recv_data_relay", "send_relay", "holepunch_attempts", "num_conns_direct", "recv_data_ipv4", "recv_data_ipv6")


def _counters(node):
    """Iroh's own transport counters: whether the relay carried data and whether hole punching ran."""
    stats = node.endpoint.stats()
    return {name: stats[f"socket:{name}"].value for name in COUNTERS if f"socket:{name}" in stats}


async def _fresh_status(node, peer):
    """Status over a new connection, so connection establishment is measured."""
    if (conn := node.conns.get(peer)) is not None:
        node._drop(peer, conn)
    start = time.monotonic()
    state = await node.status(peer)
    return {"state": state, "ms": (time.monotonic() - start) * 1000, **node.link(peer)}


def child(home, name):
    """Serve JSON commands on stdin for the local driver. One network, one process."""
    net = _network(Path(home), name, fake_ai=True)
    print(json.dumps({"id": net.id, "relay": net.call(lambda n: n.relay())}), flush=True)
    try:
        serve(net)
    finally:
        net.close()  # Also when the driver dies and stdin closes.


def serve(net):
    for line in sys.stdin:
        cmd = json.loads(line)
        op, peer = cmd["op"], cmd.get("peer")
        try:
            if op == "invite":
                out = net.call(lambda n: n.invite())
            elif op == "add":
                session = net.call(lambda n: n.add(cmd["inv"]), timeout=30)
                out = {"sid": session.session_id, "sas": session.sas}
            elif op == "incoming":
                session = net.call(lambda n: n.pairing.wait_incoming_for(peer, timeout=15), timeout=20)
                out = {"sid": session.session_id, "sas": session.sas}
            elif op == "confirm":
                out = net.call(lambda n: n.confirm_pair(cmd["sid"], True), timeout=130)
            elif op == "pair":
                out = net.call(lambda n: n.start_pair(peer, "probe"), timeout=30).session_id
            elif op == "allow_ai":
                out = net.call(lambda n: n.allow_ai(peer, True))
            elif op == "fresh_status":
                out = net.call(lambda n: _fresh_status(n, peer), timeout=20)
            elif op == "status":
                start = time.monotonic()
                out = {"state": net.call(lambda n: n.status(peer), timeout=20), "ms": (time.monotonic() - start) * 1000}
            elif op == "send":
                start = time.monotonic()
                ms = net.call(lambda n: n.send(peer, cmd["text"]), timeout=30)
                out = {"ms": ms, "wall_ms": (time.monotonic() - start) * 1000, **net.call(lambda n: n.link(peer))}
            elif op == "ask":
                answer, ms = net.call(lambda n: n.ask_ai(peer, cmd["text"]), timeout=60)
                out = {"answer": answer, "ms": ms, **net.call(lambda n: n.link(peer))}
            elif op == "watch":
                out = net.call(lambda n: _watch(n, peer, cmd.get("seconds", 5)), timeout=30)
            elif op == "counters":
                out = net.call(_counters)
            elif op == "history":
                out = net.call(lambda n: n.book.history(peer))
            elif op == "close":
                net.close()
                print(json.dumps({"ok": True, "out": "closed"}), flush=True)
                return
            else:
                raise ValueError(op)
            print(json.dumps({"ok": True, "out": out}, default=str), flush=True)
        except BaseException as error:
            print(json.dumps({"ok": False, "error": f"{type(error).__name__}: {error}"}), flush=True)


class Peer:
    def __init__(self, home, name):
        self.proc = subprocess.Popen([sys.executable, "-B", __file__, "child", str(home), name],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, cwd=ROOT)
        start = time.monotonic()
        hello = json.loads(self.proc.stdout.readline())
        self.start_ms, self.id, self.relay = (time.monotonic() - start) * 1000, hello["id"], hello["relay"]

    def __call__(self, op, **kw):
        self.proc.stdin.write(json.dumps({"op": op, **kw}) + "\n")
        self.proc.stdin.flush()
        reply = json.loads(self.proc.stdout.readline())
        if not reply["ok"]:
            raise RuntimeError(reply["error"])
        return reply["out"]

    def close(self):
        if self.proc.poll() is None:
            self("close")
            self.proc.wait(20)

    def kill(self):
        self.proc.kill()
        self.proc.wait()


def _sockets(pid):
    """Open network sockets of a process: netstat on Windows, lsof elsewhere."""
    if sys.platform == "win32":
        out = subprocess.run(["netstat", "-ano"], capture_output=True, text=True).stdout
        return [line for line in out.splitlines() if line.split()[-1:] == [str(pid)]]
    out = subprocess.run(["lsof", "-a", "-p", str(pid), "-i"], capture_output=True, text=True).stdout
    return out.splitlines()[1:]


def _stats(values):
    values = sorted(values)
    return {"n": len(values), "median": round(statistics.median(values), 2),
            "p95": round(values[max(0, round(0.95 * len(values)) - 1)], 2), "max": round(values[-1], 2)}


def _cross_network_invite(invite):
    """Replace the inviter's LAN hints with an unreachable private address, as seen from another network."""
    import iroh
    ticket, token = invite.split(".")
    eid = iroh.EndpointTicket.from_string(ticket).endpoint_addr().id()
    return str(iroh.EndpointTicket.from_addr(iroh.EndpointAddr(eid, None, ["10.255.255.1:9"]))) + "." + token


def local(out_dir):
    results, checks = {}, []

    def check(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}", flush=True)

    with tempfile.TemporaryDirectory(prefix="raven-internet-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        a, b = Peer(root / "A", "Mac Raven"), Peer(root / "B", "Windows Raven")
        try:
            results["online_ms"] = {"A": round(a.start_ms), "B": round(b.start_ms)}
            check("both endpoints online with a home relay", a.relay and b.relay, f"{a.relay} / {b.relay}")
            check("separate persistent identities", a.id != b.id)

            # Remote invitation: the invitee cannot reach the inviter's LAN hints, so Iroh uses lookup and relay.
            invite = _cross_network_invite(a("invite"))
            start = time.monotonic()
            sess_b = b("add", inv=invite)
            sess_a = a("incoming", peer=b.id)
            results["invitation_to_sas_ms"] = round((time.monotonic() - start) * 1000)
            check("SAS codes match on both devices", sess_a["sas"] == sess_b["sas"], sess_a["sas"])
            done_b = subprocess_call(b, "confirm", sid=sess_b["sid"])
            res_a = a("confirm", sid=sess_a["sid"])
            res_b = done_b()
            check("mutual SAS confirmation", res_a[0] == res_b[0] == "connected")
            # A third identity: the spent invitation and every unauthorized request are refused.
            eve = Peer(root / "E", "Eve")
            try:
                eve("add", inv=invite)
                check("spent invitation refused", False)
            except RuntimeError as error:
                check("spent invitation refused", "already used" in str(error), str(error)[:90])
            eve.close()
            probe = subprocess.run([sys.executable, "-B", __file__, "stranger", a.id], capture_output=True, text=True, cwd=ROOT)
            results["stranger_probe"] = probe.stdout.strip().splitlines()
            check("stranger status, message, AI and uninvited pairing refused", probe.returncode == 0,
                  " | ".join(line[:60] for line in results["stranger_probe"]))

            # Cold restarts of B: a fresh endpoint dials A by identity alone (relay), then Iroh hole-punches.
            cold = []
            for _ in range(3):
                b.close()
                b = Peer(root / "B", "")
                first = b("fresh_status", peer=a.id)
                samples = b("watch", peer=a.id, seconds=5)
                direct = next((s for s in samples if str(s[1]).startswith("Direct")), None)
                cold.append({"restart_ms": round(b.start_ms), "connect_ms": round(first.get("connect_ms", 0)),
                             "first_round_trip_ms": round(first["ms"]), "handshake_path": first.get("via"),
                             "first_path": first.get("path"),
                             "time_to_direct_ms": direct[0] if direct else None,
                             "direct_path": direct[1] if direct else None, "samples": samples,
                             "counters": b("counters")})
                check("friend reachable by identity after restart", first["state"] == "online",
                      f"{first.get('path')} connect {first.get('connect_ms', 0):.0f} ms")
            results["cold_restarts"] = cold
            # On one computer hole punching finishes within milliseconds, so the relay phase is shown
            # by Iroh's counters rather than by sampling the selected path.
            check("dial by identity starts through the relay, then hole-punches",
                  all(c["counters"].get("recv_data_relay", 0) > 0 and c["counters"].get("holepunch_attempts", 0) > 0 for c in cold),
                  str([(c["handshake_path"], c["first_path"], c["counters"].get("recv_data_relay"), c["counters"].get("holepunch_attempts")) for c in cold]))
            check("verified direct path replaces the relay", all(c["time_to_direct_ms"] is not None for c in cold),
                  str([(c["time_to_direct_ms"], c["direct_path"]) for c in cold]))

            # Bidirectional messaging and round trips on the reused connection.
            rtts = [b("status", peer=a.id)["ms"] for _ in range(20)]
            results["status_round_trip_ms"] = _stats(rtts)
            sends = [b("send", peer=a.id, text=f"B to A {i}") for i in range(10)]
            sends += [a("send", peer=b.id, text=f"A to B {i}") for i in range(10)]
            results["message_round_trip_ms"] = _stats([s["ms"] for s in sends])
            results["message_paths"] = sorted({s.get("path") for s in sends})
            check("bidirectional messages delivered", len(a("history", peer=b.id)) == 20)

            # Remote AI is default-deny, then works once allowed.
            try:
                b("ask", peer=a.id, text="What is 2+2?")
                check("remote AI denied by default", False)
            except RuntimeError as error:
                check("remote AI denied by default", "not enabled" in str(error), str(error)[:90])
            a("allow_ai", peer=b.id)
            ai = b("ask", peer=a.id, text="What is 2+2?")
            results["ai_round_trip_ms"] = round(ai["ms"], 1)
            check("authorized remote AI answered", "question received" in ai["answer"], f"{ai['ms']:.0f} ms {ai.get('path')}")

            # Graceful restart: A exits and returns with the same identity.
            a.close()
            down = b("status", peer=a.id)
            check("offline friend reported, not delivered", down["state"] != "online", f"{down['ms']:.0f} ms")
            a = Peer(root / "A", "")
            start = time.monotonic()
            resend = b("send", peer=a.id, text="after restart")
            results["reconnect_after_restart_ms"] = round((time.monotonic() - start) * 1000)
            check("reconnect after restart without re-pairing", "ms" in resend, f"{results['reconnect_after_restart_ms']} ms {resend.get('path')}")

            # Crash: B's reused connection goes stale with no close; the next send must replace it once.
            b("send", peer=a.id, text="warm")
            a.kill()
            a = Peer(root / "A", "")
            start = time.monotonic()
            resend = b("send", peer=a.id, text="after crash")
            results["reconnect_after_crash_ms"] = round((time.monotonic() - start) * 1000)
            history = [m for _, m in a("history", peer=b.id)]
            check("reconnect after crash, message stored once", history.count("after crash") == 1,
                  f"{results['reconnect_after_crash_ms']} ms")

            # /offline: the endpoint closes all sockets and relay connections.
            pid = a.proc.pid
            before = _sockets(pid)
            a("close")
            a.proc.wait(20)
            results["sockets_before_offline"] = len(before)
            check("offline releases every socket and exits", a.proc.returncode == 0 and len(before) > 0, f"{len(before)} sockets before")
            gone = b("status", peer=a.id)
            check("friend sees offline after /offline", gone["state"] != "online", f"{gone['ms']:.0f} ms")
        finally:
            for peer in (a, b):
                if peer.proc.poll() is None:
                    peer.kill()

    report = {"results": results, "checks": checks, "passed": all(c["ok"] for c in checks)}
    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / "local.json").write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(results, indent=2, default=str))
    print("LOCAL QUALIFICATION", "PASSED" if report["passed"] else "FAILED")
    return 0 if report["passed"] else 1


def subprocess_call(peer, op, **kw):
    """Send a command now and collect its reply later (both SAS confirmations must overlap)."""
    peer.proc.stdin.write(json.dumps({"op": op, **kw}) + "\n")
    peer.proc.stdin.flush()

    def result():
        reply = json.loads(peer.proc.stdout.readline())
        if not reply["ok"]:
            raise RuntimeError(reply["error"])
        return reply["out"]
    return result


def measure(friend, rounds, ai, out_dir):
    """Measure a paired friend with this computer's Raven identity. Raven itself must not be running."""
    from raven.peers.store import peer_home
    net = _network(peer_home(), "")
    try:
        print(f"This Raven ID: {net.id}\nHome relay: {net.call(lambda n: n.relay())}", flush=True)
        friends = {k: v[0] for k, v in net.call(lambda n: n.book.peers()).items() if v[2] == "friend"}
        matches = [k for k, name in friends.items() if name.casefold().startswith(friend.casefold()) or k.startswith(friend)]
        if len(matches) != 1:
            raise SystemExit(f"Choose one friend by name or ID prefix: {sorted(friends.values())}")
        key = matches[0]
        print(f"Friend: {friends[key]} [{key[:12]}]", flush=True)
        report = {"friend": key[:12], "relay": net.call(lambda n: n.relay()), "when": time.strftime("%Y-%m-%d %H:%M:%S")}
        report["first_connection"] = first = net.call(lambda n: _fresh_status(n, key), timeout=20)
        report["counters"] = net.call(_counters)
        print(f"First connection: {first['state']} in {first['ms']:.0f} ms (connect {first.get('connect_ms', 0):.0f} ms), "
              f"handshake via {first.get('via')}, now {first.get('path')}", flush=True)
        if first["state"] not in ("online", "online+ai"):
            raise SystemExit("Friend unreachable. Check that Raven is online in Internet mode on both devices.")
        report["path_samples"] = samples = net.call(lambda n: _watch(n, key, 8), timeout=20)
        print("Path over time: " + ", ".join(f"{t} ms {p}" for t, p, _ in samples[:: max(1, len(samples) // 8)] + samples[-1:]), flush=True)
        rtts, paths = [], []
        for _ in range(rounds):
            start = time.monotonic()
            net.call(lambda n: n.status(key), timeout=20)
            rtts.append((time.monotonic() - start) * 1000)
            paths.append(net.call(lambda n: n.link(key)).get("path"))
            time.sleep(0.2)
        report["round_trip_ms"], report["paths"] = _stats(rtts), {p: paths.count(p) for p in set(paths)}
        print(f"Round trip over {rounds}: {report['round_trip_ms']} paths {report['paths']}", flush=True)
        report["counters_after"] = net.call(_counters)
        print(f"Iroh counters: {report['counters_after']}", flush=True)
        ms = net.call(lambda n: n.send(key, "Raven cross-network measurement message"), timeout=30)
        report["message_ms"], report["message_path"] = ms, net.call(lambda n: n.link(key)).get("path")
        print(f"Message delivered in {ms:.0f} ms via {report['message_path']}", flush=True)
        if ai:
            answer, ms = net.call(lambda n: n.ask_ai(key, "Reply with one short sentence."), timeout=60)
            report["ai_ms"], report["ai_answer"] = ms, answer
            print(f"Remote AI answered in {ms:.0f} ms: {answer[:120]}", flush=True)
    finally:
        net.close()
    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        path = Path(out_dir) / f"measure-{time.strftime('%Y%m%d-%H%M%S')}.json"
        path.write_text(json.dumps(report, indent=2, default=str))
        print(f"Saved {path}")
    return 0


def stranger(target):
    """An unpaired identity probes a running Raven. Each request must reach it and be refused by it.

    A timeout or failed connection proves nothing, so it counts as UNREACHABLE and fails the probe.
    """
    from raven.errors import RavenError
    with tempfile.TemporaryDirectory(prefix="raven-stranger-", ignore_cleanup_errors=True) as tmp:
        net = _network(Path(tmp), "Stranger")
        refused = 0
        try:
            for label, action in (
                ("status", lambda n: n._request(target, ["status"])),
                ("message", lambda n: n._request(target, ["message", "hello", secrets.token_hex(16)])),
                ("remote AI", lambda n: n._json_request(target, ["ai_request", secrets.token_hex(16), "human", 0, "hi"])),
                ("pairing without invitation", lambda n: n.start_pair(target, "probe")),
            ):
                try:
                    out = net.call(action, timeout=30)
                    verdict = "REFUSED" if isinstance(out, dict) and not out.get("ok") else "ACCEPTED"
                    detail = str(out)
                except Exception as error:
                    detail = error.message() if callable(getattr(error, "message", None)) else str(error)
                    answered = isinstance(error, (RavenError, PermissionError)) or any(
                        mark in detail for mark in ("Reset(", "ApplicationClosed"))
                    verdict, detail = "REFUSED" if answered else "UNREACHABLE", f"{type(error).__name__} {detail}"
                print(f"{verdict:11} {label}: {' '.join(detail.split())[:110]}", flush=True)
                refused += verdict == "REFUSED"
        finally:
            net.close()
    print("STRANGER PROBE", "PASSED" if refused == 4 else "FAILED")
    return 0 if refused == 4 else 1


def idle(seconds, out_dir):
    """Idle internet-mode cost of one Raven network: Iroh payload bytes and this process's CPU time."""
    with tempfile.TemporaryDirectory(prefix="raven-idle-", ignore_cleanup_errors=True) as tmp:
        net = _network(Path(tmp), "Idle")
        try:
            print(f"Home relay: {net.call(lambda n: n.relay())}. Settling 15 s, then measuring {seconds} s.", flush=True)
            read = lambda: {k: v.value for k, v in net.call(lambda n: n.endpoint.stats()).items()}
            time.sleep(15)
            first, cpu = read(), time.process_time()
            time.sleep(seconds)
            last, cpu = read(), time.process_time() - cpu
        finally:
            net.close()
    delta = lambda *names: sum(last.get(f"socket:{n}", 0) - first.get(f"socket:{n}", 0) for n in names)
    rx, tx = delta("recv_data_ipv4", "recv_data_ipv6", "recv_data_relay"), delta("send_ipv4", "send_ipv6", "send_relay")
    report = {"when": time.strftime("%Y-%m-%d %H:%M:%S"), "platform": sys.platform, "seconds": seconds,
              "rx_bytes": rx, "tx_bytes": tx, "rx_kb_per_s": round(rx / seconds / 1000, 2),
              "tx_kb_per_s": round(tx / seconds / 1000, 2), "mb_per_hour": round((rx + tx) / seconds * 3.6 / 1000, 1),
              "net_reports": last.get("net_report:reports", 0) - first.get("net_report:reports", 0),
              "cpu_seconds": round(cpu, 2), "cpu_percent": round(100 * cpu / seconds, 2)}
    print(json.dumps(report, indent=2), flush=True)
    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        path = Path(out_dir) / f"idle-{time.strftime('%Y%m%d-%H%M%S')}.json"
        path.write_text(json.dumps(report, indent=2))
        print(f"Saved {path}")
    return 0


def record(raven_id):
    """Print the DNS name of the signed address record Iroh publishes for a Raven ID."""
    from raven.peers.discovery import valid_endpoint_id
    if not valid_endpoint_id(raven_id):
        raise SystemExit("Give a full 64-character Raven ID, as /invite shows it.")
    alphabet, bits = "ybndrfg8ejkmcpqxot1uwisza345h769", "".join(f"{b:08b}" for b in bytes.fromhex(raven_id))
    bits += "0" * (-len(bits) % 5)
    name = "_iroh." + "".join(alphabet[int(bits[i:i + 5], 2)] for i in range(0, len(bits), 5)) + ".dns.iroh.link"
    print(f"{name}\nInspect it with: nslookup -type=TXT {name}")
    return 0


def tui():
    """Real run.py terminals in internet mode. Needs Iroh on PYTHONPATH, as tests/p2p_terminal.py does."""
    from contextlib import ExitStack
    from p2p_terminal import terminal
    path = r"(Direct LAN|Direct Internet|Relayed Internet)"
    with tempfile.TemporaryDirectory(prefix="raven-internet-tui-") as tmp:
        root = Path(tmp)
        with ExitStack() as stack:
            alice, _ = stack.enter_context(terminal(root / "alice", "alice"))
            bob, bob_write = stack.enter_context(terminal(root / "bob", "bob"))
            alice("/online", r"How should Raven connect\?[\s\S]*2\. Internet and local network[\s\S]*"
                  r"relay\.n0\.iroh\.link[\s\S]*dns\.iroh\.link[\s\S]*Select 1 or 2")
            alice("2", r"display name")
            alice("Alice", r"Online on the internet and your LAN \(relay [^)]+\)\.")
            invite = alice("/invite", r"compare a 6-digit pairing code\.\s*\n\s*(\S+\.[0-9a-f]{32})").group(1)
            bob("/online", r"How should Raven connect")
            bob("2", r"display name")
            if bob("Bob", r"Online on the internet[^\n]*\n[\s\S]*?(Select:|No friends yet)").group(1) == "Select:":
                bob("", r"cancelled")
            code_b = bob(f"/add {_cross_network_invite(invite)}", r"Pairing code:\s*(\d{3} \d{3})[\s\S]*Code matches\? \[y/N\]:").group(1)
            alice(None, r"Pairing request from Bob")
            alice("/online", r"Pairing requests[\s\S]*1\. Bob[\s\S]*Select:")
            code_a = alice("1", r"Pairing code:\s*(\d{3} \d{3})[\s\S]*Code matches\? \[y/N\]:").group(1)
            assert code_a == code_b, (code_a, code_b)
            bob_write("y")
            alice("y", r"Connected to Bob\.")
            bob(None, r"Connected to Alice\.")
            print(bob("Hello Alice over the internet", rf"Delivered[^\n]*{path}").group(0), flush=True)
            alice(None, r"Bob [›>] Hello Alice over the internet")
            print(alice("Hello Bob", rf"Delivered[^\n]*{path}").group(0), flush=True)
            bob(None, r"Alice [›>] Hello Bob")
            alice("/leave", r"Returned to personal Raven")
            alice("/friends", r"1\. Bob")
            print(alice("1", rf"Connection: {path}[^\n]*").group(0), flush=True)
            alice("1", r"\[y/N\]")
            alice("y", r"Raven AI replies enabled for Bob")
            bob("@raven What is 2+2?", r"no local model available")
            bob("/offline", r"Offline\.")
        with ExitStack() as stack:
            alice, _ = stack.enter_context(terminal(root / "alice", "alice-restart"))
            bob, _ = stack.enter_context(terminal(root / "bob", "bob-restart"))
            alice("/online", r"How should Raven connect")
            alice("2", r"Friends[\s\S]*1\. Bob — Offline[\s\S]*Select:")
            alice("", r"cancelled")
            bob("/online", r"How should Raven connect")
            print(bob("2", rf"Friends[\s\S]*1\. Alice — Online[^\n]*{path}[^\n]*").group(0).splitlines()[-1], flush=True)
            bob("1", r"Connected to Alice")
            print(bob("Back after restart", rf"Delivered[^\n]*{path}").group(0), flush=True)
            alice(None, r"Bob [›>] Back after restart")
            alice("/offline", r"Offline\.")
            bob("/offline", r"Offline\.")
    print("INTERNET TUI PASSED", flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("local").add_argument("--out", default="")
    m = sub.add_parser("measure")
    m.add_argument("friend", help="Friend display name or ID prefix")
    m.add_argument("--rounds", type=int, default=30)
    m.add_argument("--ai", action="store_true", help="Also send one remote AI request the friend allowed")
    m.add_argument("--out", default="qualification/internet")
    sub.add_parser("stranger").add_argument("target", help="Full Raven ID of a running Raven")
    i = sub.add_parser("idle")
    i.add_argument("--seconds", type=int, default=300)
    i.add_argument("--out", default="qualification/internet")
    sub.add_parser("record").add_argument("raven_id", help="Full Raven ID")
    sub.add_parser("tui")
    c = sub.add_parser("child")
    c.add_argument("home")
    c.add_argument("name")
    args = parser.parse_args()
    from raven.setup.peers import transport_available
    if not transport_available():
        raise SystemExit("Install Iroh 1.2.0 first (enter /online in Raven once).")
    if args.cmd == "child":
        return child(args.home, args.name)
    if args.cmd == "local":
        return local(args.out)
    if args.cmd == "measure":
        return measure(args.friend, args.rounds, args.ai, args.out)
    if args.cmd == "tui":
        return tui()
    if args.cmd == "idle":
        return idle(args.seconds, args.out)
    if args.cmd == "record":
        return record(args.raven_id)
    return stranger(args.target)


if __name__ == "__main__":
    raise SystemExit(main())
