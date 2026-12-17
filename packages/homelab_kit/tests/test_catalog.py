"""Every task builds its steps for a typical host, and the fixes over the old Bash scripts hold."""

from __future__ import annotations

import pytest
from pydantic import BaseModel, ValidationError

from homelab_kit.features.tasks import catalog
from homelab_kit.features.tasks.catalog.base import public_params, schema, secrets_in
from homelab_kit.features.tasks.catalog.files import (
    BackupParams,
    RestoreParams,
    ShareParams,
    set_block,
    share_block,
)
from homelab_kit.features.tasks.catalog.network import (
    COMPOSE,
    StackParams,
    StaticIpParams,
    netplan_yaml,
    stack_env,
)
from homelab_kit.remote.facts import parse
from homelab_kit.remote.steps import Always, AptRepository, Command, File, Firewall, StepFailed

FACTS = parse("os_id=ubuntu\nos_version=24.04\ncodename=noble\narch=amd64\nhas_apt-get=1\nhas_docker=1\n"
              "systemd_running=1\ntailscale_ip=100.64.1.2")

SAMPLE: dict[str, dict] = {
    "samba-share": {"users": [{"name": "alice", "password": "pw-alice-1"}]},
    "photoprism": {"admin_password": "photo-pass-1"},
    "static-ip": {"interface": "enp1s0", "address": "192.168.1.50/24", "gateway": "192.168.1.1"},
    "tailscale-stack": {"pihole_password": "pihole-pass"},
    "backup-job": {"sources": ["/srv/share"]},
    "jellyfin:restore": {"archive": "/srv/backups/jellyfin/jellyfin-2026-12-01-030000.tar.gz"},
    "backup-job:restore": {"snapshot": "2026-12-13_030000", "source": "/srv/share", "target": "/srv/restored"},
    "media-stack": {"user": "pi"},
}


def params_for(task_id: str, action: str) -> BaseModel:
    task = catalog.get(task_id)
    key = task_id if action in ("install",) else f"{task_id}:{action}"
    return task.params_model(action).model_validate(SAMPLE.get(key, {}))


@pytest.mark.parametrize("task_id", sorted(catalog.TASKS))
def test_every_action_builds_steps(task_id: str) -> None:
    task = catalog.get(task_id)
    assert task.title and task.summary and task.group in catalog.GROUPS
    for action in task.actions():
        assert action.params.get("type") == "object"
        steps = task.steps(action.id, params_for(task_id, action.id), FACTS)
        assert steps, f"{task_id} {action.id} has no steps"
        assert all(step.title for step in steps)


def test_all_old_menu_items_are_covered() -> None:
    old = {"media-stack", "jellyfin", "photoprism",
           "samba-share", "filebrowser", "nextcloud", "backup-job", "python", "ssh-server", "static-ip",
           "tailscale", "tailscale-stack", "nordvpn"}
    assert old <= set(catalog.TASKS)


def test_media_stack_calls_media_kit_and_stays_private_by_default() -> None:
    task = catalog.get("media-stack")
    steps = task.steps("install", params_for("media-stack", "install"), FACTS)
    up = next(s for s in steps if isinstance(s, Always) and "stack up" in s.run)
    assert "--set MEDIA_BIND=127.0.0.1" in up.run and "--set DATA_DIR=/srv/media" in up.run
    assert "PUID=$(id -u pi)" in up.run and "--timeout 600" in up.run
    assert {s.rule for s in steps if isinstance(s, Firewall)} == {"6881/tcp", "6881/udp"}
    opened = task.steps("install", task.params_model("install").model_validate({"user": "pi", "open_to_network": True}),
                        FACTS)
    assert "--set MEDIA_BIND=0.0.0.0" in next(s.run for s in opened if isinstance(s, Always))
    assert "8989/tcp" in {s.rule for s in opened if isinstance(s, Firewall)}
    with pytest.raises(ValidationError):
        task.params_model("install").model_validate({"user": "pi; rm -rf /"})


def test_media_stack_uninstall_keeps_settings_unless_asked() -> None:
    steps = catalog.get("media-stack").steps("uninstall", params_for("media-stack", "uninstall"), FACTS)
    purge = [s for s in steps if isinstance(s, Command) and "--purge" in s.run]
    assert len(purge) == 1 and purge[0].destructive
    assert not any("rm -rf" in getattr(s, "run", "") for s in steps)


def test_samba_share_is_safe() -> None:
    params = ShareParams.model_validate(SAMPLE["samba-share"])
    block = share_block(params)
    assert "valid users = @share-shared" in block and "guest ok = no" in block
    assert "0777" not in block and "force user = root" not in block
    steps = catalog.get("samba-share").steps("install", params, FACTS)
    password = next(s for s in steps if isinstance(s, Always) and "Samba password" in s.title)
    assert "pw-alice-1" not in password.run and password.input == "pw-alice-1\npw-alice-1\n"
    assert any("SMB1" in s.title for s in steps)
    with pytest.raises(ValidationError):
        ShareParams.model_validate({"path": "/", "users": [{"name": "bob"}]})
    with pytest.raises(ValidationError):
        ShareParams.model_validate({"path": "/etc", "users": [{"name": "bob"}]})


def test_smb_conf_blocks_are_replaced_in_place() -> None:
    original = "[global]\n   workgroup = WORKGROUP\n"
    added = set_block(original, "Media", "[Media]\n   path = /srv/media")
    assert added.startswith(original) and "# BEGIN homelab-kit share Media" in added
    assert set_block(added, "Media", "[Media]\n   path = /srv/media") == added
    with_other = added + "\n[Other]\n   path = /srv/other\n"
    changed = set_block(with_other, "Media", "[Media]\n   path = /srv/new")
    assert changed.index("/srv/new") < changed.index("[Other]")       # stays where it was
    removed = set_block(changed, "Media", None)
    assert "Media" not in removed and "[Other]" in removed and removed.startswith("[global]")
    assert set_block(original, "Media", None) == original


def test_restores_never_write_over_system_folders() -> None:
    with pytest.raises(ValidationError):
        RestoreParams.model_validate({"snapshot": "2026-12-13_030000", "source": "/srv/a", "target": "/"})
    with pytest.raises(ValidationError):
        BackupParams.model_validate({"sources": ["/"]})
    steps = catalog.get("backup-job").steps("restore", params_for("backup-job", "restore"), FACTS)
    assert "is not empty" in steps[0].run and "--delete" not in steps[0].run


def test_static_ip_netplan_and_validation() -> None:
    params = StaticIpParams.model_validate(SAMPLE["static-ip"])
    text = netplan_yaml(params)
    assert "enp1s0:" in text and "addresses: [192.168.1.50/24]" in text and "via: 192.168.1.1" in text
    with pytest.raises(ValidationError):
        StaticIpParams.model_validate({**SAMPLE["static-ip"], "address": "192.168.1.50"})
    with pytest.raises(ValidationError):
        StaticIpParams.model_validate({**SAMPLE["static-ip"], "interface": "eth0; rm -rf /"})


def test_tailscale_stack_has_no_hardcoded_owner_values() -> None:
    params = StackParams.model_validate(SAMPLE["tailscale-stack"])
    env = stack_env(params, "100.64.1.2")
    assert "TAILSCALE_IP=100.64.1.2" in env and "pihole.lab.home" in env and "jellyfin.lab.home" in env
    assert "yockey-crop" not in COMPOSE and "100.111" not in COMPOSE and "pihole-pass" not in COMPOSE
    steps = catalog.get("tailscale-stack").steps("install", params, FACTS)
    env_file = next(s for s in steps if isinstance(s, File) and s.path.endswith(".env"))
    assert env_file.secret and env_file.mode == "0600"
    with pytest.raises(StepFailed):
        catalog.get("tailscale-stack").steps("install", params, FACTS.model_copy(update={"tailscale_ip": ""}))


def test_secret_params_are_masked_and_marked() -> None:
    params = params_for("samba-share", "install")
    assert secrets_in(params) == ["pw-alice-1"]
    assert "pw-alice-1" not in str(public_params(params))
    nord = schema(catalog.get("nordvpn").install_params)
    assert nord["properties"]["token"]["secret"] is True


def test_repositories_use_signed_by_keys() -> None:
    for task_id in ("docker", "jellyfin", "tailscale", "nordvpn"):
        steps = catalog.get(task_id).steps("install", params_for(task_id, "install"), FACTS)
        repo = next(s for s in steps if isinstance(s, AptRepository))
        assert "signed-by=" in repo.source_line and repo.key_url.startswith("https://")
