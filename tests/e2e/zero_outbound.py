"""The watcher and the report of the zero-outbound test (Phase 6 step 1). Standard library only.

`watch` runs in a throwaway container on Docker's host network (inside Docker Desktop's VM) and
prints one JSON line per event:
  {"kind": "ready"}                                          when it has started
  {"kind": "flow", "t", "proto", "src", "dst", "dport"}      a connection from a watched address
  {"kind": "dns", "t", "name", "type"}                       a DNS question leaving through the VM
  {"kind": "end"}                                            when the period is over
Connections come from the kernel's connection-tracking table (/proc/net/nf_conntrack, read every
second; it keeps even a failed attempt for 30 to 120 s). Name lookups that Docker forwards are
made by Docker itself, so they appear only as DNS packets: the watcher reads each UDP packet to
port 53 and keeps the question's name and type, nothing else (no ID, flags, addresses or answer).
It blocks nothing.

`report` turns those events into the verdict: PASS/FAIL lines on stdout and in --out.

    python3 zero_outbound.py watch --subnet CIDR ... --seconds N
    python3 zero_outbound.py report --events F --containers F --networks F --start T --end T
        --minutes M --probe-ip IP --probe-name NAME --out FILE
"""

import argparse
import ipaddress
import json
import signal
import socket
import struct
import sys
import threading
import time

CONNTRACK = "/proc/net/nf_conntrack"
PROBE_ADDRESS = ("192.0.2.1", 443)  # RFC 5737 TEST-NET-1: reaches nobody
DNS_TYPES = {
    1: "A",
    2: "NS",
    5: "CNAME",
    6: "SOA",
    12: "PTR",
    15: "MX",
    16: "TXT",
    28: "AAAA",
    33: "SRV",
    64: "SVCB",
    65: "HTTPS",
    255: "ANY",
}
ETH_P_ALL = 0x0003


# ---------------------------------------------------------------- watch


def emit(lock: threading.Lock, event: dict) -> None:
    with lock:
        print(json.dumps(event), flush=True)


def parse_conntrack(line: str) -> dict | None:
    """The original direction of one table line: protocol, source, destination, port."""
    parts = line.split()
    if len(parts) < 6:
        return None
    proto = parts[2]
    fields: dict[str, str] = {}
    for part in parts[3:]:
        key, sep, value = part.partition("=")
        if sep and key not in fields:  # the first src/dst/dport are the original direction
            fields[key] = value
    if "src" not in fields or "dst" not in fields:
        return None
    return {
        "proto": proto,
        "src": fields["src"],
        "sport": fields.get("sport", ""),
        "dst": fields["dst"],
        "dport": fields.get("dport", ""),
    }


def watch_conntrack(
    path: str, networks: list, seconds: float, lock: threading.Lock, stop: threading.Event
) -> None:
    seen: set[tuple] = set()
    while True:
        with open(path) as table:
            lines = table.readlines()
        now = round(time.time(), 3)
        for line in lines:
            flow = parse_conntrack(line)
            if flow is None or not watched(flow["src"], networks):
                continue
            key = (flow["proto"], flow["src"], flow["sport"], flow["dst"], flow["dport"])
            if key in seen:
                continue
            seen.add(key)
            # The source port only tells connections apart; it is not stored.
            emit(
                lock,
                {
                    "kind": "flow",
                    "t": now,
                    "proto": flow["proto"],
                    "src": flow["src"],
                    "dst": flow["dst"],
                    "dport": flow["dport"],
                },
            )
        if seconds <= 0 or stop.wait(1.0):
            return


def dns_question(frame: bytes) -> tuple[str, str] | None:
    """(name, type) of a DNS question in an Ethernet frame carrying UDP to port 53, else None."""
    if len(frame) < 14:
        return None
    ethertype = struct.unpack("!H", frame[12:14])[0]
    packet = frame[14:]
    if ethertype == 0x0800 and len(packet) >= 20:
        header = (packet[0] & 0x0F) * 4
        if packet[9] != 17:
            return None
        udp = packet[header:]
    elif ethertype == 0x86DD and len(packet) >= 40:
        if packet[6] != 17:
            return None
        udp = packet[40:]
    else:
        return None
    if len(udp) < 8 or struct.unpack("!H", udp[2:4])[0] != 53:
        return None
    dns = udp[8:]
    if len(dns) < 12 or dns[2] & 0x80 or struct.unpack("!H", dns[4:6])[0] < 1:
        return None  # an answer, or no question
    labels, i = [], 12
    while i < len(dns) and dns[i]:
        length = dns[i]
        if length & 0xC0 or i + 1 + length > len(dns):
            return None
        labels.append(dns[i + 1 : i + 1 + length].decode("ascii", "replace"))
        i += 1 + length
    if i + 3 > len(dns):
        return None
    qtype = struct.unpack("!H", dns[i + 1 : i + 3])[0]
    return ".".join(labels).lower() or ".", DNS_TYPES.get(qtype, str(qtype))


def watch_dns(
    packets_file: str | None, seconds: float, lock: threading.Lock, stop: threading.Event
) -> None:
    if packets_file is not None:
        with open(packets_file) as replay:
            for line in replay:
                if line.strip():
                    report_question(dns_question(bytes.fromhex(line.strip())), lock, {})
        return
    sniffer = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(ETH_P_ALL))
    sniffer.settimeout(0.5)
    recent: dict = {}
    while not stop.is_set():
        try:
            frame, address = sniffer.recvfrom(65535)
        except TimeoutError:
            continue
        if address[0] == "lo":
            continue
        report_question(dns_question(frame), lock, recent)


def report_question(question, lock: threading.Lock, recent: dict) -> None:
    """One event per question: the same name and type seen again within 1 s (the same packet on
    another interface of the VM) is not repeated."""
    if question is None:
        return
    now = time.time()
    if now - recent.get(question, 0) < 1.0:
        return
    recent[question] = now
    emit(lock, {"kind": "dns", "t": round(now, 3), "name": question[0], "type": question[1]})


def watched(address: str, networks: list) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return any(ip in net and ip != gateway for net, gateway in networks)


def cmd_watch(args) -> int:
    networks = []
    for cidr in args.subnet:
        net = ipaddress.ip_network(cidr, strict=False)
        networks.append((net, next(net.hosts())))  # Docker's gateway: the first address
    lock, stop = threading.Lock(), threading.Event()
    conntrack = args.conntrack_file or CONNTRACK
    try:
        open(conntrack).close()
        threads = [
            threading.Thread(
                target=watch_conntrack,
                daemon=True,
                args=(conntrack, networks, args.seconds, lock, stop),
            ),
            threading.Thread(
                target=watch_dns, daemon=True, args=(args.packets_file, args.seconds, lock, stop)
            ),
        ]
        if args.packets_file is None:
            socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.ntohs(ETH_P_ALL)).close()
    except OSError as exc:
        emit(lock, {"kind": "error", "message": f"{type(exc).__name__}: {exc.strerror or exc}"})
        return 1
    # `docker stop` sends SIGTERM: end the period early and still print "end".
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    for thread in threads:
        thread.start()
    emit(lock, {"kind": "ready"})
    if args.seconds > 0:
        stop.wait(args.seconds)
    stop.set()
    for thread in threads:
        thread.join(timeout=5)
    emit(lock, {"kind": "end"})
    return 0


# ---------------------------------------------------------------- report


def load_lines(path: str) -> list[dict]:
    events = []
    with open(path) as file:
        for line in file:
            line = line.strip()
            if line.startswith("{"):
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return events


class Containers:
    """Which container had an address at a time, from snapshots taken during the period."""

    def __init__(self, records: list[dict]):
        self.by_ip: dict[str, list[dict]] = {}
        self.names_stack: dict[str, bool] = {}
        self.first: dict[str, float] = {}
        self.last: dict[str, float] = {}
        for record in sorted(records, key=lambda r: r["t"]):
            name = record["name"]
            self.names_stack[name] = bool(record.get("stack"))
            self.first.setdefault(name, record["t"])
            self.last[name] = record["t"]
            if record.get("ip"):
                self.by_ip.setdefault(record["ip"], []).append(record)

    def name_at(self, ip: str, t: float) -> str:
        best = None
        for record in self.by_ip.get(ip, []):
            if record["t"] <= t + 5:  # snapshots every 2 s; a new container may be a little late
                best = record["name"]
        if best is None and self.by_ip.get(ip):
            best = self.by_ip[ip][0]["name"]
        return best or f"unknown container ({ip})"

    def running_at(self, t: float) -> list[str]:
        return sorted(
            name
            for name, stack in self.names_stack.items()
            if stack and self.first[name] - 5 <= t <= self.last[name] + 5
        )


def clock(t: float) -> str:
    return time.strftime("%H:%M:%S", time.localtime(t))


def cmd_report(args) -> int:
    events = load_lines(args.events)
    containers = Containers(load_lines(args.containers))
    with open(args.networks) as file:
        networks = [
            (ipaddress.ip_network(n["subnet"], strict=False), ipaddress.ip_address(n["gateway"]))
            for n in json.load(file)
        ]
    probe_name = args.probe_name.lower().rstrip(".")
    lines: list[str] = []
    errors = [e for e in events if e.get("kind") == "error"]
    for error in errors:
        lines.append(f"FAIL  rule 6: the watcher could not start: {error.get('message', '')}")

    attempts: list[tuple[float, str]] = []
    probe_seen = dns_probe_seen = False
    for event in events:
        kind, t = event.get("kind"), event.get("t", 0)
        if kind == "flow":
            src, dst, dport, proto = (
                event["src"],
                event["dst"],
                event.get("dport", ""),
                event["proto"],
            )
            if src == args.probe_ip:
                if (dst, dport, proto) == (PROBE_ADDRESS[0], str(PROBE_ADDRESS[1]), "tcp"):
                    probe_seen = True
                continue
            if not watched(src, networks) or watched(dst, networks):
                continue  # not from the stack, or inside the stack's networks (rule 4)
            target = f"{dst}:{dport}" if dport else dst
            attempts.append((t, f"{clock(t)} {containers.name_at(src, t)} {proto} {target}"))
        elif kind == "dns":
            if event["name"].rstrip(".") == probe_name:
                dns_probe_seen = True
                continue
            running = ", ".join(containers.running_at(t)) or "none"
            attempts.append(
                (
                    t,
                    f"{clock(t)} lookup {event['name']} {event['type']}, container: unknown "
                    f"(Docker asks for every container); running then: {running}",
                )
            )

    if probe_seen:
        lines.append(
            f"PASS  rule 8: the watcher saw the TCP probe to {PROBE_ADDRESS[0]}:{PROBE_ADDRESS[1]}"
        )
    else:
        lines.append(
            f"FAIL  rule 8: watcher blind: it did not see the TCP probe to "
            f"{PROBE_ADDRESS[0]}:{PROBE_ADDRESS[1]}"
        )
    if dns_probe_seen:
        lines.append(f"PASS  rule 8: the watcher saw the probe's lookup of {probe_name}")
    else:
        lines.append(
            f"FAIL  rule 8: watcher blind (DNS): it did not see the probe's lookup of {probe_name}"
        )

    for _t, text in sorted(attempts):
        lines.append(f"FAIL  rule 5: {text}")

    on_networks = {
        record["name"]
        for ip, records in containers.by_ip.items()
        if watched(ip, networks)
        for record in records
    }
    watched_names = {
        name
        for name in on_networks
        if containers.names_stack[name] and name != containers.name_at(args.probe_ip, args.start)
    }
    others = sorted(
        name
        for name, stack in containers.names_stack.items()
        if not stack and name not in on_networks
    )
    count = len(attempts)
    verdict = "PASS" if count == 0 and probe_seen and dns_probe_seen and not errors else "FAIL"
    noun = "attempt" if count == 1 else "attempts"
    lines.append(
        f"{verdict}  rule 9: {count} outbound {noun} from {len(watched_names)} containers "
        f"in {args.minutes} minutes"
    )
    if others:
        word = (
            "container on this machine was"
            if len(others) == 1
            else "containers on this machine were"
        )
        lines.append(
            f"INFO  rule 10: {len(others)} other {word} not watched (not part of the stack, "
            f"not on its networks): {', '.join(others)}"
        )
    text = "\n".join(lines)
    print(text)
    with open(args.out, "w") as file:
        file.write(text + "\n")
    return 0 if verdict == "PASS" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    w = sub.add_parser("watch")
    w.add_argument("--subnet", action="append", required=True)
    w.add_argument("--seconds", type=float, required=True)
    w.add_argument("--conntrack-file", help="read this recorded table instead (tests)")
    w.add_argument("--packets-file", help="replay these hex Ethernet frames instead (tests)")
    r = sub.add_parser("report")
    for name in ("events", "containers", "networks", "probe-ip", "probe-name", "out"):
        r.add_argument(f"--{name}", required=True)
    r.add_argument("--start", type=float, required=True)
    r.add_argument("--end", type=float, required=True)
    r.add_argument("--minutes", required=True)
    args = parser.parse_args()
    return cmd_watch(args) if args.command == "watch" else cmd_report(args)


if __name__ == "__main__":
    sys.exit(main())
