"""System tasks: base tools, the SSH server, Python and Docker Engine."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from homelab_kit.features.tasks.catalog.base import Port, Status, Task, service_status
from homelab_kit.remote.facts import Facts
from homelab_kit.remote.steps import (
    AptPackages,
    AptRepository,
    Command,
    Context,
    Firewall,
    Service,
    Step,
)

BASE_PACKAGES = ("git", "curl", "wget", "unzip", "ca-certificates", "gnupg", "rsync", "ufw")


class BaseTools(Task):
    """The tools every other task expects (the old launcher's default package list, minus whiptail)."""

    id = "base-tools"
    title = "Base tools"
    group = "System"
    summary = "git, curl, wget, unzip, CA certificates, GnuPG, rsync and the ufw firewall."
    can_uninstall = False

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        return [AptPackages(BASE_PACKAGES)]

    async def status(self, ctx: Context) -> Status:
        missing = await AptPackages(BASE_PACKAGES).missing(ctx)
        return Status(installed=not missing, detail=f"missing: {', '.join(missing)}" if missing else "")


class SshServer(Task):
    """OpenSSH server, started at boot, allowed through ufw."""

    id = "ssh-server"
    title = "SSH server"
    group = "System"
    summary = "OpenSSH server, started at boot and allowed through the firewall."
    ports = (Port(port=22, what="SSH"),)
    notes = ("This app reaches hosts over SSH, so a host already has it. Use this to make sure it starts at boot "
             "and the firewall allows it. Uninstalling it is left to you, so the app can't lock itself out.")
    can_uninstall = False

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        return [AptPackages(["openssh-server"]), Service("ssh"), Firewall("OpenSSH")]

    async def status(self, ctx: Context) -> Status:
        return await service_status(ctx, "ssh", package="openssh-server")


class Python(Task):
    """Python 3 with pip and venv. No system upgrade (the old scripts ran ``apt upgrade -y``)."""

    id = "python"
    title = "Python 3"
    group = "System"
    summary = "Python 3 with pip and venv from the distribution's packages."
    notes = "Unlike the old scripts, this doesn't run a full system upgrade or make a venv in root's home."
    can_uninstall = False

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        return [AptPackages(["python3", "python3-pip", "python3-venv"])]

    async def status(self, ctx: Context) -> Status:
        version = (await ctx.read("python3 --version 2>&1", sudo=False)).strip()
        return Status(installed=version.startswith("Python 3"), version=version.removeprefix("Python ") or None)


class DockerParams(BaseModel):
    """Docker Engine options."""

    model_config = ConfigDict(extra="forbid")

    user: str = Field(default="", title="Let this user run docker",
                      description="Adds the user to the docker group (that is root-equivalent). Leave blank to skip.",
                      pattern=r"^$|^[a-z_][a-z0-9_-]*$")


class Docker(Task):
    """Docker Engine and the Compose plugin from Docker's own repository."""

    id = "docker"
    title = "Docker Engine"
    group = "System"
    summary = "Docker Engine and the Compose plugin from Docker's apt repository."
    install_params = DockerParams
    packages = ("docker-ce", "docker-ce-cli", "containerd.io", "docker-buildx-plugin", "docker-compose-plugin")

    def steps(self, action: str, params: BaseModel, facts: Facts) -> list[Step]:
        if action == "uninstall":
            return [Service("docker", running=False), AptPackages(self.packages, absent=True),
                    Command("Remove the Docker repository", test="! test -e /etc/apt/sources.list.d/docker.list",
                            run="rm -f /etc/apt/sources.list.d/docker.list /etc/apt/keyrings/docker.asc")]
        assert isinstance(params, DockerParams)
        family = facts.family
        line = (f"deb [arch={facts.arch} signed-by=/etc/apt/keyrings/docker.asc] "
                f"https://download.docker.com/linux/{family} {facts.codename} stable")
        steps: list[Step] = [
            AptPackages(["ca-certificates", "curl"]),
            AptRepository("docker", f"https://download.docker.com/linux/{family}/gpg", line),
            AptPackages(self.packages),
            Service("docker"),
        ]
        if params.user:
            steps.append(Command(f"Add {params.user} to the docker group",
                                 test=f"id -nG {params.user} | tr ' ' '\\n' | grep -qx docker",
                                 run=f"usermod -aG docker {params.user}"))
        return steps

    async def status(self, ctx: Context) -> Status:
        return await service_status(ctx, "docker", package="docker-ce")


TASKS = (BaseTools(), SshServer(), Python(), Docker())
