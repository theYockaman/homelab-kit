"""Network tool parsing and limits, and the secret stores."""

from __future__ import annotations

import os
import stat
import sys

import httpx
import pytest

from homelab_kit.features.network import probes
from homelab_kit.features.secrets.store import FileStore, MemoryStore, open_store

WINDOWS = """Pinging 192.168.1.1 with 32 bytes of data:
Reply from 192.168.1.1: bytes=32 time=3ms TTL=64
Reply from 192.168.1.1: bytes=32 time<1ms TTL=64
Request timed out.
Reply from 192.168.1.1: bytes=32 time=12ms TTL=64
"""
LINUX = """PING 1.1.1.1 (1.1.1.1) 56(84) bytes of data.
64 bytes from 1.1.1.1: icmp_seq=1 ttl=57 time=11.4 ms
64 bytes from 1.1.1.1: icmp_seq=2 ttl=57 time=10.9 ms
"""


def test_ping_parsing_on_each_os() -> None:
    assert probes.parse_ping(WINDOWS, 4) == [3.0, 1.0, 12.0, None]
    assert probes.parse_ping(LINUX, 2) == [11.4, 10.9]
    result = probes.summarize("x", "icmp", probes.parse_ping(WINDOWS, 4))
    assert result.loss_pct == 25.0 and result.min_ms == 1.0 and result.max_ms == 12.0
    assert probes.ping_command("h", 3, "Windows")[:3] == ["ping", "-n", "3"]
    assert probes.ping_command("h", 3, "Darwin")[:3] == ["ping", "-c", "3"]
    assert probes.ping_command("h", 3, "Linux")[:3] == ["ping", "-c", "3"]


def test_port_specs_and_own_network() -> None:
    assert probes.parse_ports("22, 80,8000-8002") == [22, 80, 8000, 8001, 8002]
    assert probes.parse_ports("common") == probes.COMMON_PORTS
    for bad in ("0", "70000", "a-b", "1-2000"):
        with pytest.raises(probes.ToolError):
            probes.parse_ports(bad)
    assert probes.is_own_network("192.168.1.5") and probes.is_own_network("100.100.1.1")
    assert probes.is_own_network("127.0.0.1") and not probes.is_own_network("8.8.8.8")


async def test_port_check_allows_hosts_in_the_app() -> None:
    with pytest.raises(probes.ToolError):
        await probes.check_ports("8.8.8.8", "53")
    result = await probes.check_ports("8.8.8.8", "1", allowed={"8.8.8.8"}, timeout=0.01)
    assert result.checked == 1


async def test_dns_rejects_bad_input() -> None:
    with pytest.raises(probes.ToolError):
        await probes.lookup("example.com", "BOGUS")
    with pytest.raises(probes.ToolError):
        await probes.lookup("example.com", "A", server="not-an-ip")


async def test_speed_test_measures_against_the_endpoint() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/__down":
            size = int(request.url.params["bytes"])
            return httpx.Response(200, content=b"\0" * size, headers={"cf-meta-colo": "ORD"})
        return httpx.Response(200)

    result = await probes.speed_test(1, 1, base="https://speed.test", transport=httpx.MockTransport(respond))
    assert result.server == "ORD" and result.downloaded_mb == 1.0 and result.uploaded_mb == 1.0
    assert result.download_mbps and result.upload_mbps and result.latency_ms is not None


def test_file_store_round_trip_and_wrong_key(tmp_path) -> None:  # noqa: ANN001
    store = FileStore(tmp_path)
    store.set("host:1:password", "hunter22")
    assert store.get("host:1:password") == "hunter22"
    assert b"hunter22" not in (tmp_path / "secrets.enc").read_bytes()
    if sys.platform != "win32":
        assert stat.S_IMODE(os.stat(tmp_path / "secret.key").st_mode) == 0o600
    store.delete("host:1:password")
    assert store.get("host:1:password") is None
    other = FileStore(tmp_path, key="x" * 43 + "=")
    with pytest.raises(Exception):  # noqa: B017 - wrong key or malformed key both refuse
        other.get("anything")


def test_memory_store_is_used_in_tests(tmp_path) -> None:  # noqa: ANN001
    assert isinstance(open_store("memory", tmp_path), MemoryStore)
    assert os.environ["HOMELAB_KIT_KEYSTORE__BACKEND"] == "memory"
