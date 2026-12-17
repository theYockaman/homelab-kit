"""Network tasks: a static IP with automatic rollback, Tailscale, NordVPN, and the Pi-hole + Caddy stack on the
tailnet. From network-utility. PXE is gone: it started a second DHCP server on the LAN."""

from __future__ import annotations

import asyncio
import ipaddress
import shlex
from typing import ClassVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

from homelab_kit.features.tasks.catalog.base import Port, Status, Task, secret, service_status
from homelab_kit.remote.facts import Facts
from homelab_kit.remote.shell import ShellError
from homelab_kit.remote.steps import (
    AptPackages,
    AptRepository,
    Command,
    Context,
    Directory,
    File,
    Fn,
    RemoveFiles,
    Service,
    Step,
    StepFailed,
    changed,
)

NETPLAN_FILE = "/etc/netplan/90-homelab-kit.yaml"
NETPLAN_PREV = "/etc/netplan/.90-homelab-kit.yaml.prev"
ROLLBACK_UNIT = "homelab-kit-netplan-rollback"


def q(value: str) -> str:
    """Shell-quote."""
    return shlex.quote(value)


# --------------------------------------------------------------------------------------------------- Static IP


class StaticIpParams(BaseModel):
    """The address to give one network interface."""

    model_config = ConfigDict(extra="forbid")

    interface: str = Field(title="Interface", pattern=r"^[A-Za-z0-9._-]{1,15}$",
                           description="As `ip link` shows it, e.g. enp1s0 or eth0")
    address: str = Field(title="Address with prefix", description="For example 192.168.1.50/24")
    gateway: str = Field(title="Gateway", description="Usually your router, e.g. 192.168.1.1")
    nameservers: list[str] = Field(default_factory=lambda: ["1.1.1.1", "9.9.9.9"], title="DNS servers")
    rollback_seconds: int = Field(default=120, ge=60, le=600, title="Roll back after (seconds)",
                                  description="If the app can't reach the host at its new address by then, the "
                                              "host goes back to its old settings by itself.")

    @field_validator("address")
    @classmethod
    def cidr(cls, value: str) -> str:
        """An IPv4 address with a prefix length."""
        interface = ipaddress.ip_interface(value)
        if interface.version != 4 or "/" not in value:
            raise ValueError("use an IPv4 address with a prefix, like 192.168.1.50/24")
        return str(interface)

    @field_validator("gateway")
    @classmethod
    def ipv4(cls, value: str) -> str:
        """An IPv4 address."""
        return str(ipaddress.IPv4Address(value))

    @field_validator("nameservers")
    @classmethod
    def ips(cls, values: list[str]) -> list[str]:
        """IP addresses."""
        return [str(ipaddress.ip_address(value)) for value in values]


def netplan_yaml(params: StaticIpParams) -> str:
    """The netplan file: this interface only, no DHCP, the address, a default route and DNS."""
    servers = ", ".join(params.nameservers)
    return f"""# Written by homelab-kit. Remove this file and run `netplan apply` to go back to the other files' settings.
network:
  version: 2
  ethernets:
    {params.interface}:
      dhcp4: false
      addresses: [{params.address}]
      routes:
        - to: default
          via: {params.gateway}
      nameservers:
        addresses: [{servers}]
"""


def static_ip_step(params: StaticIpParams) -> Fn:
    """Write the netplan file and apply it with a dead man's switch:

    1. keep the previous file (if any) and validate the new one with ``netplan generate``;
    2. arm a systemd timer that restores the previous file and re-applies after ``rollback_seconds``;
    3. apply in the background (the SSH session may drop when the address changes);
    4. reconnect at the new address; only then disarm the timer.
    """
    content = netplan_yaml(params)
    new_ip = params.address.split("/")[0]

    async def check(ctx: Context) -> bool:
        current = await ctx.read(f"cat {NETPLAN_FILE} 2>/dev/null")
        if current.rstrip("\n") != content.rstrip("\n"):
            return False
        addresses = await ctx.read(f"ip -4 -o addr show dev {q(params.interface)}", sudo=False)
        return f" {params.address} " in f" {addresses} " or f"inet {params.address}" in addresses

    async def apply(ctx: Context) -> None:
        if not await ctx.test(f"ip link show dev {q(params.interface)} >/dev/null 2>&1", sudo=False):
            raise StepFailed(f"This host has no interface called {params.interface}")
        if not ctx.facts.systemd_running:
            raise StepFailed("systemd isn't running, so the automatic rollback can't be armed")
        await ctx.must(f"if [ -f {NETPLAN_FILE} ]; then cp -p {NETPLAN_FILE} {NETPLAN_PREV}; "
                       f"else rm -f {NETPLAN_PREV}; fi")
        await ctx.shell.write_file(NETPLAN_FILE, content, mode="0600")
        if not (await ctx.sh("netplan generate")).ok:
            await ctx.sh(f"if [ -f {NETPLAN_PREV} ]; then mv {NETPLAN_PREV} {NETPLAN_FILE}; "
                         f"else rm -f {NETPLAN_FILE}; fi")
            raise StepFailed("netplan rejected the new settings; nothing was applied")
        rollback = (f"if [ -f {NETPLAN_PREV} ]; then mv {NETPLAN_PREV} {NETPLAN_FILE}; else rm -f {NETPLAN_FILE}; "
                    "fi; netplan apply")
        await ctx.sh(f"systemctl stop {ROLLBACK_UNIT}.timer {ROLLBACK_UNIT}.service 2>/dev/null; "
                     f"systemctl reset-failed {ROLLBACK_UNIT}.service 2>/dev/null; true")
        await ctx.must(f"systemd-run --unit={ROLLBACK_UNIT} --on-active={params.rollback_seconds} "
                       f"/bin/sh -c {q(rollback)}")
        ctx.log("info", f"Rollback armed: the host goes back to its old settings in {params.rollback_seconds}s "
                        "unless the app reaches it at the new address first.")
        await ctx.must("systemd-run --unit=homelab-kit-netplan-apply --on-active=2 /usr/sbin/netplan apply")
        target = new_ip
        deadline = asyncio.get_running_loop().time() + params.rollback_seconds - 20
        await asyncio.sleep(8)
        while True:
            try:
                if ctx.reconnect is None:
                    raise ShellError("no way to reconnect")
                ctx.shell = await ctx.reconnect(target)
                break
            except ShellError as exc:
                if asyncio.get_running_loop().time() > deadline:
                    raise StepFailed(f"Couldn't reach the host at {target} ({exc}). It rolls back to its old "
                                     f"settings by itself within {params.rollback_seconds}s.") from exc
                await asyncio.sleep(5)
        await ctx.must(f"systemctl stop {ROLLBACK_UNIT}.timer; rm -f {NETPLAN_PREV}")
        ctx.notes["new_address"] = target
        ctx.log("info", f"Reached the host at {target}: rollback disarmed. The host's address is updated.")

    return Fn(f"Give {params.interface} the address {params.address} (with automatic rollback)", check, apply,
              detail=content)


class StaticIp(Task):
    """A static IPv4 address with netplan."""

    id = "static-ip"
    title = "Static IP"
    group = "Network"
    summary = "Give the host a fixed IPv4 address with netplan, with an automatic rollback if it drops off."
    install_params = StaticIpParams
    can_uninstall = True
    notes = ("Writes /etc/netplan/90-homelab-kit.yaml for one interface. If the app can't reach the host at the new "
             "address in time, the host puts its old settings back by itself. Uninstall removes the file and "
             "returns the interface to the other netplan files (usually DHCP): the address may change.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            return [Command("Remove homelab-kit's netplan file and apply", test=f"! test -e {NETPLAN_FILE}",
                            run=f"rm -f {NETPLAN_FILE} && systemd-run --on-active=2 /usr/sbin/netplan apply")]
        assert isinstance(params, StaticIpParams)
        return [AptPackages(["netplan.io"]), static_ip_step(params)]

    async def status(self, ctx: Context) -> Status:
        content = await ctx.read(f"cat {NETPLAN_FILE} 2>/dev/null")
        if not content:
            return Status(installed=False)
        address = next((line.split("[")[1].rstrip("]") for line in content.splitlines() if "addresses: [" in line
                        and "/" in line), "")
        return Status(installed=True, detail=f"static address {address}" if address else "")


# --------------------------------------------------------------------------------------------------- Tailscale


class TailscaleParams(BaseModel):
    """Tailscale options."""

    model_config = ConfigDict(extra="forbid")

    auth_key: SecretStr | None = Field(default=None, title="Auth key",
                                       description="From the Tailscale admin console. Blank: install only, and "
                                                   "run `sudo tailscale up` on the host yourself.")
    hostname: str = Field(default="", title="Name on the tailnet", pattern=r"^$|^[a-z0-9-]{1,63}$")


class Tailscale(Task):
    """Tailscale from its own apt repository; ``tailscale up`` with the key read from a file, not the command line."""

    id = "tailscale"
    title = "Tailscale"
    group = "Network"
    summary = "Join the host to your tailnet (private WireGuard network)."
    ports = (Port(port=41641, protocol="udp", what="WireGuard"),)
    install_params = TailscaleParams

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        keyring = "/usr/share/keyrings/tailscale-archive-keyring.gpg"
        if action == "uninstall":
            return [Command("Log out of the tailnet", test="! tailscale status >/dev/null 2>&1",
                            run="tailscale logout || true"),
                    Service("tailscaled", running=False), AptPackages(["tailscale"], absent=True),
                    RemoveFiles(["/etc/apt/sources.list.d/tailscale.list", keyring],
                                title="Remove the Tailscale repository")]
        assert isinstance(params, TailscaleParams)
        base = f"https://pkgs.tailscale.com/stable/{facts.family}"
        steps: list[Step] = [
            AptPackages(["curl", "ca-certificates"]),
            AptRepository("tailscale", f"{base}/{facts.codename}.noarmor.gpg",
                          f"deb [signed-by={keyring}] {base} {facts.codename} main", key_path=keyring),
            AptPackages(["tailscale"]),
            Service("tailscaled"),
        ]
        key = secret(params.auth_key)
        if key:
            hostname = f" --hostname={q(params.hostname)}" if params.hostname else ""
            steps.append(Command(
                "Connect to the tailnet",
                test="tailscale status --json 2>/dev/null | grep -Eq '\"BackendState\": *\"Running\"'",
                run=("f=$(mktemp) && chmod 600 \"$f\" && cat > \"$f\" && "
                     f"tailscale up --auth-key=file:\"$f\"{hostname}; status=$?; rm -f \"$f\"; exit $status"),
                input=key, timeout=180))
        return steps

    async def status(self, ctx: Context) -> Status:
        result = await service_status(ctx, "tailscaled", package="tailscale")
        if result.installed:
            ip = (await ctx.read("tailscale ip -4 2>/dev/null | head -n 1", sudo=False)).strip()
            result.detail = f"tailnet address {ip}" if ip else "not connected to a tailnet"
        return result


# ---------------------------------------------------------------------------------------------------- NordVPN


class NordVpnParams(BaseModel):
    """NordVPN options."""

    model_config = ConfigDict(extra="forbid")

    token: SecretStr | None = Field(default=None, title="Access token",
                                    description="From your Nord Account. Blank: install only.")
    autoconnect: bool = Field(default=True, title="Connect at boot")
    meshnet: bool = Field(default=False, title="Turn on Meshnet",
                          description="The old script turned this on without asking.")


class NordVpn(Task):
    """NordVPN from its apt repository, logged in with a token."""

    id = "nordvpn"
    title = "NordVPN"
    group = "Network"
    summary = "NordVPN's Linux client, logged in with an access token."
    install_params = NordVpnParams
    notes = ("No full system upgrade (the old script ran apt upgrade -y). NordVPN's login command takes the token "
             "as an argument, so it is briefly visible to other users of the host while it runs.")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            return [Command("Log out of NordVPN", test="! nordvpn account >/dev/null 2>&1",
                            run="nordvpn logout --persist-token || true"),
                    AptPackages(["nordvpn"], absent=True),
                    RemoveFiles(["/etc/apt/sources.list.d/nordvpn.list", "/etc/apt/keyrings/nordvpn.asc"],
                                title="Remove the NordVPN repository")]
        assert isinstance(params, NordVpnParams)
        steps: list[Step] = [
            AptPackages(["curl", "ca-certificates"]),
            AptRepository("nordvpn", "https://repo.nordvpn.com/gpg/nordvpn_public.asc",
                          "deb [signed-by=/etc/apt/keyrings/nordvpn.asc] "
                          "https://repo.nordvpn.com/deb/nordvpn/debian stable main"),
            AptPackages(["nordvpn"]),
            Service("nordvpnd"),
        ]
        token = secret(params.token)
        if token:
            steps.append(Command("Log in with the token",
                                 test="nordvpn account 2>/dev/null | grep -qi 'email'",
                                 run="IFS= read -r t && nordvpn login --token \"$t\"", input=f"{token}\n"))
            for setting, on in (("autoconnect", params.autoconnect), ("meshnet", params.meshnet)):
                label = "Auto-connect" if setting == "autoconnect" else "Meshnet"
                state = "enabled" if on else "disabled"
                steps.append(Command(f"Turn {label} {'on' if on else 'off'}",
                                     test=f"nordvpn settings 2>/dev/null | grep -qi '^{label}: {state}'",
                                     run=f"nordvpn set {setting} {'on' if on else 'off'}"))
        return steps

    async def status(self, ctx: Context) -> Status:
        result = await service_status(ctx, "nordvpnd", package="nordvpn")
        if result.installed:
            state = await ctx.read("nordvpn status 2>/dev/null | grep -i '^Status'")
            result.detail = state.strip()
        return result


# ---------------------------------------------------------------------------------------- Pi-hole + Caddy stack

STACK_DIR = "/opt/tailscale-stack"
PIHOLE_IMAGE = "pihole/pihole@sha256:30f803ad5dd60ff96cc0a63008a2e9271af481c1b0399a182192b2e91152c1f9"
CADDY_IMAGE = "caddy@sha256:331f98eb44dac52de20de040cc38635bae9db91a4cec39b713963fb39b2b5350"

COMPOSE = """# Pi-hole (DNS) + Caddy (reverse proxy, HTTPS from its own CA) on this host's tailnet address.
# Written by homelab-kit; settings are in .env. Edit them in the app, not here.
name: tailscale-stack

x-logging: &default-logging
  driver: json-file
  options: {max-size: "10m", max-file: "3"}

services:
  pihole:
    image: ${PIHOLE_IMAGE}
    container_name: pihole
    restart: unless-stopped
    ports:
      - "${TAILSCALE_IP}:53:53/tcp"
      - "${TAILSCALE_IP}:53:53/udp"
      - "127.0.0.1:${PIHOLE_UI_PORT}:80/tcp"
    environment:
      TZ: ${TZ}
      FTLCONF_webserver_api_password: ${PIHOLE_PASSWORD}
      FTLCONF_dns_listeningMode: all
      FTLCONF_dns_upstreams: ${PIHOLE_UPSTREAMS}
      FTLCONF_dns_dnssec: "true"
      FTLCONF_dns_domainNeeded: "true"
      FTLCONF_dns_bogusPriv: "true"
      FTLCONF_dns_rateLimit_count: "1000"
      FTLCONF_dns_rateLimit_interval: "60"
      FTLCONF_dns_hosts: ${PIHOLE_HOSTS}
    volumes:
      - ./etc-pihole:/etc/pihole
    security_opt: ["no-new-privileges:true"]
    mem_limit: 512m
    pids_limit: 200
    logging: *default-logging

  caddy:
    image: ${CADDY_IMAGE}
    container_name: caddy
    restart: unless-stopped
    ports:
      - "${TAILSCALE_IP}:80:80"
      - "${TAILSCALE_IP}:443:443"
    extra_hosts: ["host.docker.internal:host-gateway"]
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - caddy_data:/data
      - caddy_config:/config
    read_only: true
    tmpfs: [/tmp]
    cap_drop: [ALL]
    cap_add: [NET_BIND_SERVICE]
    security_opt: ["no-new-privileges:true"]
    mem_limit: 256m
    pids_limit: 200
    logging: *default-logging
    depends_on: [pihole]

volumes:
  caddy_data:
  caddy_config:
"""


class Route(BaseModel):
    """One name on the local domain and the app it points at."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(title="Name", pattern=r"^[a-z0-9-]{1,63}$", description="jellyfin → jellyfin.<domain>")
    upstream: str = Field(title="App address", pattern=r"^[A-Za-z0-9._-]+:[0-9]{1,5}$",
                          description="host.docker.internal:8096 for an app on this host")


class StackParams(BaseModel):
    """Pi-hole + Caddy settings."""

    model_config = ConfigDict(extra="forbid")

    domain: str = Field(default="lab.home", title="Local domain", pattern=r"^[a-z0-9-]+(\.[a-z0-9-]+)*$")
    pihole_password: SecretStr = Field(title="Pi-hole admin password", min_length=8)
    upstreams: str = Field(default="1.1.1.1;1.0.0.1", title="Upstream DNS (semicolon-separated)",
                           pattern=r"^[0-9a-fA-F.:;#]+$")
    timezone: str = Field(default="America/Chicago", title="Time zone", pattern=r"^[A-Za-z0-9_+/-]+$")
    ui_port: int = Field(default=8080, ge=1024, le=65535, title="Pi-hole UI port on the host (localhost only)")
    routes: list[Route] = Field(default_factory=lambda: [Route(name="jellyfin", upstream="host.docker.internal:8096")],
                                title="Names")


def caddyfile(params: StackParams) -> str:
    """Caddy's config: the Pi-hole UI plus one site per route, HTTPS from Caddy's local CA."""
    sites = [f"pihole.{params.domain} {{\n\timport common\n\treverse_proxy pihole:80\n}}"]
    sites += [f"{route.name}.{params.domain} {{\n\timport common\n\treverse_proxy {route.upstream}\n}}"
              for route in params.routes]
    common = """(common) {
\ttls internal
\tencode zstd gzip
\theader {
\t\tStrict-Transport-Security "max-age=2592000"
\t\tX-Content-Type-Options "nosniff"
\t\t?Referrer-Policy "no-referrer"
\t\t?X-Frame-Options "SAMEORIGIN"
\t\t-Server
\t}
\tlog
}"""
    return "# Written by homelab-kit.\n" + "\n\n".join([common, *sites]) + "\n"


def stack_env(params: StackParams, tailscale_ip: str) -> str:
    """The stack's .env (root only: it holds the Pi-hole password)."""
    names = ["pihole", *[route.name for route in params.routes]]
    hosts = ";".join(f"{tailscale_ip} {name}.{params.domain}" for name in names)
    return "\n".join([
        f"TZ={params.timezone}",
        f"PIHOLE_PASSWORD={secret(params.pihole_password)}",
        f"PIHOLE_UPSTREAMS={params.upstreams}",
        f"PIHOLE_UI_PORT={params.ui_port}",
        f"PIHOLE_HOSTS={hosts}",
        f"TAILSCALE_IP={tailscale_ip}",
        f"PIHOLE_IMAGE={PIHOLE_IMAGE}",
        f"CADDY_IMAGE={CADDY_IMAGE}",
    ])


def compose_up_step() -> Fn:
    """``docker compose up -d`` when the stack isn't running or its files changed."""
    command = f"docker compose --project-directory {STACK_DIR} -f {STACK_DIR}/compose.yaml"

    async def check(ctx: Context) -> bool:
        if changed(ctx, "tailscale-stack"):
            return False
        running = await ctx.read(f"{command} ps --status running --services 2>/dev/null")
        return {"pihole", "caddy"} <= set(running.split())

    async def apply(ctx: Context) -> None:
        ctx.notes.pop("changed:tailscale-stack", None)
        await ctx.must(f"{command} up -d --remove-orphans", timeout=900)

    return Fn("Start Pi-hole and Caddy (docker compose up -d)", check, apply)


class TailscaleStack(Task):
    """Pi-hole + Caddy bound to the host's tailnet address (network-utility's Tailscale stack, without the owner's
    hardcoded IP, domain and routes)."""

    id = "tailscale-stack"
    title = "Pi-hole + Caddy on the tailnet"
    group = "Network"
    summary = "Private DNS names and HTTPS for your apps, reachable only over Tailscale."
    ports = (Port(port=53, protocol="udp", what="DNS (tailnet only)"), Port(port=443, what="HTTPS (tailnet only)"))
    install_params = StackParams
    deletes_data_on_uninstall = True
    notes = ("Needs Docker Engine and Tailscale (connected) on the host first. Point the tailnet's DNS at this host "
             "in the Tailscale admin console, and trust Caddy's root certificate on each device.")
    extra_actions: ClassVar = {}

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        command = f"docker compose --project-directory {STACK_DIR} -f {STACK_DIR}/compose.yaml"
        if action == "uninstall":
            return [Command("Stop Pi-hole and Caddy (their data stays)",
                            test=f"! test -f {STACK_DIR}/compose.yaml || ! {command} ps -q 2>/dev/null | grep -q .",
                            run=f"{command} down"),
                    Command("Delete the stack's files, Pi-hole's settings and Caddy's certificates",
                            test=f"! test -e {STACK_DIR}",
                            run=f"{command} down -v 2>/dev/null; rm -rf {STACK_DIR}", destructive=True)]
        assert isinstance(params, StackParams)
        if not facts.has("docker"):
            raise StepFailed("Install Docker Engine on this host first (System > Docker Engine)")
        ip = facts.tailscale_ip
        if not ip.startswith("100."):
            raise StepFailed("This host isn't connected to a tailnet: run the Tailscale task first")
        return [
            Directory(STACK_DIR, mode="0750"),
            File(f"{STACK_DIR}/compose.yaml", COMPOSE, notify="tailscale-stack"),
            File(f"{STACK_DIR}/Caddyfile", caddyfile(params), notify="tailscale-stack"),
            File(f"{STACK_DIR}/.env", stack_env(params, ip), mode="0600", secret=True, notify="tailscale-stack"),
            compose_up_step(),
        ]

    async def status(self, ctx: Context) -> Status:
        if not await ctx.test(f"test -f {STACK_DIR}/compose.yaml"):
            return Status(installed=False)
        running = await ctx.read(f"docker compose --project-directory {STACK_DIR} -f {STACK_DIR}/compose.yaml "
                                 "ps --status running --services 2>/dev/null")
        services = set(running.split())
        return Status(installed=True, running={"pihole", "caddy"} <= services,
                      detail=f"running: {', '.join(sorted(services)) or 'nothing'}")


TASKS = (StaticIp(), Tailscale(), NordVpn(), TailscaleStack())
