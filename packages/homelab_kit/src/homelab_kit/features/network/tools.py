"""Network tools that run where the app runs (Windows, macOS, Linux, or the Docker container): ping, DNS lookup,
a port check limited to your own network, and a speed test against Cloudflare's public speed endpoint."""

from __future__ import annotations

import asyncio
import ipaddress
import os
import platform
import re
import shutil
import socket
import sys
import time
from collections.abc import Iterable

import dns.exception
import dns.resolver
import dns.reversename
import httpx
from pydantic import BaseModel

TARGET = r"^[A-Za-z0-9]([A-Za-z0-9._:-]*[A-Za-z0-9])?$"
RECORD_TYPES = ("A", "AAAA", "CNAME", "MX", "TXT", "NS", "SOA", "SRV", "PTR")
MAX_PORTS = 1024
SPEED_URL = "https://speed.cloudflare.com"

# Ports a homelab is likely to have open, with what usually listens there.
KNOWN_PORTS = {
    22: "SSH", 53: "DNS", 80: "HTTP", 139: "SMB (NetBIOS)", 443: "HTTPS", 445: "SMB", 2049: "NFS",
    2342: "PhotoPrism", 3000: "web app", 5055: "Jellyseerr", 8080: "FileBrowser / Pi-hole UI", 8096: "Jellyfin",
    8686: "Lidarr", 8888: "qBittorrent", 8989: "Sonarr", 7878: "Radarr", 9696: "Prowlarr", 9443: "Portainer",
    32400: "Plex", 41641: "Tailscale",
}
COMMON_PORTS = sorted(KNOWN_PORTS)


class ToolError(ValueError):
    """Bad input, or the tool can't run here."""


def where() -> dict[str, str | bool]:
    """Where the tools run from, so the UI can say so."""
    in_docker = os.path.exists("/.dockerenv") or os.environ.get("HOMELAB_KIT_IN_DOCKER") == "1"
    return {"os": platform.system(), "release": platform.release(), "python": sys.version.split()[0],
            "docker": in_docker, "hostname": socket.gethostname()}


# ------------------------------------------------------------------------------------------------------- ping


class PingResult(BaseModel):
    """Round trips, in milliseconds (None for a lost packet)."""

    target: str
    method: str                      # "icmp" (the system ping) or "tcp" (connect time, when ping is missing)
    times_ms: list[float | None]
    sent: int
    received: int
    loss_pct: float
    min_ms: float | None
    avg_ms: float | None
    max_ms: float | None
    output: str = ""


TIME = re.compile(r"time[=<]\s*([0-9.]+)\s*ms", re.IGNORECASE)


def ping_command(target: str, count: int, system: str | None = None) -> list[str]:
    """The system ping's arguments for this OS (no shell involved)."""
    system = system or platform.system()
    if system == "Windows":
        return ["ping", "-n", str(count), "-w", "2000", target]
    if system == "Darwin":
        return ["ping", "-c", str(count), "-W", "2000", target]
    return ["ping", "-c", str(count), "-W", "2", target]


def parse_ping(output: str, count: int) -> list[float | None]:
    """Round-trip times from any OS's ping output, padded with None for lost packets."""
    times: list[float | None] = [float(match.group(1)) for match in TIME.finditer(output)][:count]
    return times + [None] * (count - len(times))


def summarize(target: str, method: str, times: list[float | None], output: str = "") -> PingResult:
    got = [t for t in times if t is not None]
    return PingResult(target=target, method=method, times_ms=times, sent=len(times), received=len(got),
                      loss_pct=round(100 * (1 - len(got) / len(times)), 1) if times else 100.0,
                      min_ms=min(got) if got else None, avg_ms=round(sum(got) / len(got), 2) if got else None,
                      max_ms=max(got) if got else None, output=output)


def check_target(target: str) -> str:
    target = target.strip()
    if not re.match(TARGET, target) or len(target) > 253:
        raise ToolError("Give a host name or an IP address")
    return target


async def tcp_time(host: str, port: int, timeout: float = 2) -> float | None:
    """How long a TCP connect takes, in ms (None if it fails)."""
    start = time.perf_counter()
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, TimeoutError):
        return None
    elapsed = (time.perf_counter() - start) * 1000
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return round(elapsed, 2)


async def ping(target: str, count: int = 4) -> PingResult:
    """The system ping, or TCP connect times to port 443/80/22 when there's no ping command."""
    target = check_target(target)
    count = max(1, min(count, 20))
    if shutil.which("ping"):
        process = await asyncio.create_subprocess_exec(*ping_command(target, count), stdout=asyncio.subprocess.PIPE,
                                                       stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(process.communicate(), timeout=count * 3 + 10)
        output = out.decode(errors="replace")
        return summarize(target, "icmp", parse_ping(output, count), output.strip())
    for port in (443, 80, 22):
        first = await tcp_time(target, port)
        if first is not None:
            times = [first] + [await tcp_time(target, port) for _ in range(count - 1)]
            return summarize(target, f"tcp:{port}", times, f"No ping command here; timed TCP connects to {port}.")
    return summarize(target, "tcp", [None] * count, "No ping command here, and ports 443, 80 and 22 didn't answer.")


# -------------------------------------------------------------------------------------------------------- DNS


class DnsResult(BaseModel):
    """A DNS lookup's answers."""

    name: str
    type: str
    server: str
    answers: list[str]
    ttl: int | None
    elapsed_ms: float
    error: str | None = None


async def lookup(name: str, record_type: str = "A", server: str | None = None) -> DnsResult:
    """Look ``name`` up (an IP with type PTR does a reverse lookup), with the system's resolver or ``server``."""
    name = check_target(name)
    record_type = record_type.upper()
    if record_type not in RECORD_TYPES:
        raise ToolError(f"Type must be one of {', '.join(RECORD_TYPES)}")
    resolver = dns.resolver.Resolver(configure=server is None)
    if server:
        try:
            resolver.nameservers = [str(ipaddress.ip_address(server.strip()))]
        except ValueError as exc:
            raise ToolError("The DNS server must be an IP address") from exc
    resolver.lifetime = 5
    query = name
    if record_type == "PTR":
        try:
            query = dns.reversename.from_address(name).to_text()
        except (dns.exception.SyntaxError, ValueError):
            query = name
    start = time.perf_counter()
    used = ", ".join(resolver.nameservers) if resolver.nameservers else "system"
    try:
        answer = await asyncio.to_thread(resolver.resolve, query, record_type)
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers,
            dns.exception.Timeout) as exc:
        message = {"NXDOMAIN": "No such name", "NoAnswer": f"No {record_type} records",
                   "Timeout": "The DNS server didn't answer"}.get(type(exc).__name__, str(exc))
        return DnsResult(name=name, type=record_type, server=used, answers=[], ttl=None,
                         elapsed_ms=round((time.perf_counter() - start) * 1000, 1), error=message)
    return DnsResult(name=name, type=record_type, server=used, answers=[r.to_text() for r in answer],
                     ttl=answer.rrset.ttl if answer.rrset is not None else None,
                     elapsed_ms=round((time.perf_counter() - start) * 1000, 1))


# ------------------------------------------------------------------------------------------------- port check


class OpenPort(BaseModel):
    port: int
    service: str
    ms: float


class PortResult(BaseModel):
    """Which of the checked TCP ports accepted a connection."""

    target: str
    address: str
    checked: int
    open: list[OpenPort]
    elapsed_ms: float


def parse_ports(spec: str) -> list[int]:
    """``"22,80,8000-8100"`` or ``"common"`` -> sorted unique ports (at most ``MAX_PORTS``)."""
    spec = spec.strip().lower()
    if spec in ("", "common"):
        return COMMON_PORTS
    ports: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        low, _, high = part.partition("-")
        try:
            start, end = int(low), int(high or low)
        except ValueError as exc:
            raise ToolError(f"Not a port or range: {part}") from exc
        if not (1 <= start <= end <= 65535):
            raise ToolError(f"Ports run from 1 to 65535: {part}")
        ports.update(range(start, end + 1))
        if len(ports) > MAX_PORTS:
            raise ToolError(f"At most {MAX_PORTS} ports at a time")
    return sorted(ports)


def is_own_network(address: str) -> bool:
    """Private, loopback, link-local, or a tailnet (100.64.0.0/10) address."""
    ip = ipaddress.ip_address(address)
    return (ip.is_private or ip.is_loopback or ip.is_link_local
            or (ip.version == 4 and ip in ipaddress.ip_network("100.64.0.0/10")))


async def resolve(target: str) -> str:
    """The first address ``target`` resolves to."""
    try:
        return str(ipaddress.ip_address(target))
    except ValueError:
        pass
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(target, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ToolError(f"Can't resolve {target}") from exc
    return infos[0][4][0]


async def check_ports(target: str, spec: str = "common", *, allowed: Iterable[str] = (),
                      timeout: float = 1.0) -> PortResult:
    """Try a TCP connect to each port. Only for your own hosts: private, loopback, tailnet, or one in the app."""
    target = check_target(target)
    ports = parse_ports(spec)
    address = await resolve(target)
    if not is_own_network(address) and target not in allowed and address not in allowed:
        raise ToolError("Port checks are only for your own network: a private or tailnet address, or a host "
                        "you've added to the app")
    limit = asyncio.Semaphore(100)
    start = time.perf_counter()

    async def probe(port: int) -> OpenPort | None:
        async with limit:
            ms = await tcp_time(address, port, timeout)
        return OpenPort(port=port, service=KNOWN_PORTS.get(port, ""), ms=ms) if ms is not None else None

    found = [result for result in await asyncio.gather(*(probe(p) for p in ports)) if result]
    return PortResult(target=target, address=address, checked=len(ports), open=found,
                      elapsed_ms=round((time.perf_counter() - start) * 1000, 1))


# ------------------------------------------------------------------------------------------------- speed test


class SpeedResult(BaseModel):
    """Download and upload speed, and latency, to Cloudflare's nearest server."""

    server: str
    latency_ms: float | None
    jitter_ms: float | None
    download_mbps: float | None
    upload_mbps: float | None
    downloaded_mb: float
    uploaded_mb: float


SPEED_LOCK = asyncio.Lock()


async def speed_test(download_mb: int = 25, upload_mb: int = 10, base: str = SPEED_URL,
                     transport: httpx.AsyncBaseTransport | None = None) -> SpeedResult:
    """Time a few tiny requests (latency), one download and one upload. One test at a time."""
    download_mb = max(1, min(download_mb, 200))
    upload_mb = max(1, min(upload_mb, 100))
    async with SPEED_LOCK, httpx.AsyncClient(base_url=base, timeout=60,
                                             transport=transport,
                                             headers={"User-Agent": "homelab-kit-speedtest"}) as client:
        pings = []
        server = ""
        for _ in range(5):
            start = time.perf_counter()
            response = await client.get("/__down", params={"bytes": 0})
            pings.append((time.perf_counter() - start) * 1000)
            server = response.headers.get("cf-meta-colo", server)
        pings.sort()
        latency = round(pings[len(pings) // 2], 1) if pings else None
        jitter = round(sum(abs(a - b) for a, b in zip(pings, pings[1:])) / (len(pings) - 1), 1) if len(pings) > 1 \
            else None

        size = download_mb * 1_000_000
        start = time.perf_counter()
        received = 0
        async with client.stream("GET", "/__down", params={"bytes": size}) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                received += len(chunk)
        down_seconds = time.perf_counter() - start

        payload = os.urandom(upload_mb * 1_000_000)
        start = time.perf_counter()
        response = await client.post("/__up", content=payload)
        response.raise_for_status()
        up_seconds = time.perf_counter() - start

    def mbps(byte_count: int, seconds: float) -> float | None:
        return round(byte_count * 8 / seconds / 1_000_000, 1) if seconds > 0 else None

    return SpeedResult(server=server or "cloudflare", latency_ms=latency, jitter_ms=jitter,
                       download_mbps=mbps(received, down_seconds), upload_mbps=mbps(len(payload), up_seconds),
                       downloaded_mb=round(received / 1_000_000, 1), uploaded_mb=round(len(payload) / 1_000_000, 1))
