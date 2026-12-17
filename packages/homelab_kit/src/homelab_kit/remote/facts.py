"""Facts about a host, gathered with one read-only command: OS, architecture, tools, load."""

from __future__ import annotations

from pydantic import BaseModel

from homelab_kit.remote.shell import Shell

SUPPORTED = ("ubuntu", "debian")

# POSIX sh, read-only, no sudo. One "key=value" per line.
PROBE = r"""
if [ -r /etc/os-release ]; then . /etc/os-release; fi
echo "os_id=${ID:-unknown}"
echo "os_like=${ID_LIKE:-}"
echo "os_version=${VERSION_ID:-}"
echo "codename=${VERSION_CODENAME:-${UBUNTU_CODENAME:-}}"
echo "os_name=${PRETTY_NAME:-unknown}"
echo "arch=$(dpkg --print-architecture 2>/dev/null || uname -m)"
echo "kernel=$(uname -r)"
echo "hostname=$(hostname 2>/dev/null || cat /etc/hostname)"
echo "uid=$(id -u)"
for tool in systemctl apt-get ufw snap docker tailscale netplan; do
  if command -v "$tool" >/dev/null 2>&1; then echo "has_$tool=1"; else echo "has_$tool=0"; fi
done
if [ -d /run/systemd/system ]; then echo "systemd_running=1"; else echo "systemd_running=0"; fi
echo "uptime_seconds=$(cut -d. -f1 /proc/uptime 2>/dev/null)"
df -P / 2>/dev/null | awk 'NR==2 {sub("%","",$5); print "disk_used_pct=" $5; print "disk_total_kb=" $2}'
awk '/^MemTotal:/ {print "mem_total_kb=" $2} /^MemAvailable:/ {print "mem_available_kb=" $2}' /proc/meminfo 2>/dev/null
echo "load=$(cut -d' ' -f1 /proc/loadavg 2>/dev/null)"
echo "tailscale_ip=$(tailscale ip -4 2>/dev/null | head -n 1)"
""".strip()


class Facts(BaseModel):
    """What ``gather`` found. Unknown numbers are None."""

    os_id: str = "unknown"
    os_like: str = ""
    os_version: str = ""
    codename: str = ""
    os_name: str = "unknown"
    arch: str = "amd64"
    kernel: str = ""
    hostname: str = ""
    uid: int | None = None
    tools: dict[str, bool] = {}
    systemd_running: bool = False
    uptime_seconds: int | None = None
    disk_used_pct: int | None = None
    disk_total_kb: int | None = None
    mem_total_kb: int | None = None
    mem_available_kb: int | None = None
    load: float | None = None
    tailscale_ip: str = ""

    @property
    def family(self) -> str:
        """``ubuntu``, ``debian``, or what the OS calls itself."""
        if self.os_id in SUPPORTED:
            return self.os_id
        if "ubuntu" in self.os_like.split():
            return "ubuntu"
        if "debian" in self.os_like.split():
            return "debian"
        return self.os_id

    @property
    def supported(self) -> bool:
        """Whether setup tasks can run here (Ubuntu or Debian, with apt)."""
        return self.family in SUPPORTED and self.tools.get("apt-get", False)

    def has(self, tool: str) -> bool:
        """Whether ``tool`` is on the PATH."""
        return self.tools.get(tool, False)


def parse(text: str) -> Facts:
    """Read ``PROBE``'s output."""
    values: dict[str, str] = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep:
            values[key.strip()] = value.strip()
    tools = {key[4:]: value == "1" for key, value in values.items() if key.startswith("has_")}

    def number(key: str, kind: type = int):  # noqa: ANN202 - small local helper
        try:
            return kind(values[key])
        except (KeyError, ValueError):
            return None

    return Facts(
        os_id=values.get("os_id", "unknown") or "unknown",
        os_like=values.get("os_like", ""),
        os_version=values.get("os_version", ""),
        codename=values.get("codename", ""),
        os_name=values.get("os_name", "unknown") or "unknown",
        arch=values.get("arch", "amd64") or "amd64",
        kernel=values.get("kernel", ""),
        hostname=values.get("hostname", ""),
        uid=number("uid"),
        tools=tools,
        systemd_running=values.get("systemd_running") == "1",
        uptime_seconds=number("uptime_seconds"),
        disk_used_pct=number("disk_used_pct"),
        disk_total_kb=number("disk_total_kb"),
        mem_total_kb=number("mem_total_kb"),
        mem_available_kb=number("mem_available_kb"),
        load=number("load", float),
        tailscale_ip=values.get("tailscale_ip", ""),
    )


async def gather(shell: Shell) -> Facts:
    """Run ``PROBE`` on the host."""
    result = await shell.run(PROBE, timeout=30)
    return parse(result.output)
