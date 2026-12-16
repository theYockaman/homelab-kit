/**
 * One host: trust its SSH key, install the app's key, check it, and see and run every task on it.
 */

import { type FormEvent, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  CodeBlock,
  DataState,
  DescriptionList,
  ErrorState,
  PageHeader,
  PasswordInput,
  Skeleton,
  useConfirm,
  useToast,
} from "@theyockaman/ui";
import { checkOf, type Host, type HostStatus, hostsApi, type KeyScan, runsApi, type TaskInfo, tasksApi, type TaskState } from "../api";
import { HostForm } from "../components/HostForm";
import { RunDialog } from "../components/RunDialog";
import { RunList } from "../components/RunList";
import { ago, kb, messageOf, uptime } from "../lib/format";
import { useLoad } from "../lib/useLoad";
import { useSession } from "../session";
import { HostHealth } from "./HostsPage";

/** The host key file's middle name for a public key line: "ed25519", "ecdsa" or "rsa". */
export function keyFile(key: string): string {
  if (key.startsWith("ssh-ed25519")) return "ed25519";
  if (key.startsWith("ecdsa-")) return "ecdsa";
  if (key.startsWith("ssh-rsa")) return "rsa";
  return key.split(" ")[0] ?? "ed25519";
}

function TrustKey({ host, onTrusted }: { host: Host; onTrusted: (host: Host) => void }) {
  const [scan, setScan] = useState<KeyScan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const act = async (work: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="Trust this host's SSH key" subtitle="So nobody can pretend to be your server. You do this once per host.">
      <div className="stack">
        {!scan ? (
          <div>
            <Button loading={busy} leftIcon="scan" onClick={() => act(async () => setScan(await hostsApi.scan(host.id)))}>
              Get its key
            </Button>
          </div>
        ) : (
          <>
            <p>
              {host.address} presents this key. On the server, run <code>ssh-keygen -lf /etc/ssh/ssh_host_{keyFile(scan.key)}_key.pub</code> and
              check the fingerprint matches:
            </p>
            <CodeBlock code={scan.fingerprint} plain copyable />
            <div>
              <Button loading={busy} leftIcon="shield-check" onClick={() => act(async () => onTrusted(await hostsApi.trust(host.id, scan.fingerprint)))}>
                It matches: trust it
              </Button>
            </div>
          </>
        )}
        {error && <Alert variant="danger">{error}</Alert>}
      </div>
    </Card>
  );
}

function InstallKey({ host, onDone }: { host: Host; onDone: (host: Host) => void }) {
  const appKey = useLoad(() => hostsApi.appKey(), []);
  const [password, setPassword] = useState("");
  const [keep, setKeep] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onDone(await hostsApi.installKey(host.id, password, keep));
      setPassword("");
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="Install the app's key" subtitle={`Sign in once as ${host.username} with its password; after that the app uses its own key.`}>
      <form onSubmit={submit} className="stack narrow">
        <PasswordInput label={`${host.username}'s password`} autoComplete="off" value={password} onChange={(e) => setPassword(e.target.value)} required />
        <Checkbox label="Keep it for sudo (saved in this computer's keychain)" checked={keep} onChange={(e) => setKeep(e.target.checked)} />
        {error && <Alert variant="danger">{error}</Alert>}
        <div>
          <Button type="submit" loading={busy} disabled={!password} leftIcon="key">
            Install key
          </Button>
        </div>
      </form>
      {appKey.data && (
        <details className="manual-key">
          <summary className="muted small">Or add it yourself to ~/.ssh/authorized_keys</summary>
          <CodeBlock code={appKey.data.public_key} plain copyable />
        </details>
      )}
    </Card>
  );
}

function Facts({ host }: { host: Host }) {
  const check = checkOf(host);
  if (!check) return null;
  if (!check.ok) {
    return (
      <Alert variant="danger" title={`Couldn't reach ${host.name} ${ago(host.checked_at)}`}>
        {check.error}
      </Alert>
    );
  }
  const memUsed = check.mem_total_kb && check.mem_available_kb != null ? check.mem_total_kb - check.mem_available_kb : null;
  return (
    <Card title="System" subtitle={`Checked ${ago(host.checked_at)}`}>
      <DescriptionList
        layout="columns"
        columns={3}
        items={[
          { label: "OS", value: check.os_name ?? "?" },
          { label: "CPU", value: check.arch ?? "?" },
          { label: "Host name", value: check.hostname ?? "?" },
          { label: "Up", value: uptime(check.uptime_seconds) ?? "?" },
          { label: "Load", value: check.load ?? "?" },
          { label: "Disk used", value: check.disk_used_pct != null ? `${check.disk_used_pct}%` : "?" },
          { label: "Memory", value: memUsed != null ? `${kb(memUsed)} of ${kb(check.mem_total_kb)}` : "?" },
          { label: "Tailscale", value: (check.tailscale_ip as string) || "—" },
          { label: "SSH key", value: <span className="mono small">{host.fingerprint}</span> },
        ]}
      />
    </Card>
  );
}

function stateBadge(state: TaskState | undefined) {
  if (!state) return null;
  if (state.error) return <Badge variant="warning">Couldn't tell</Badge>;
  const status = state.status;
  if (!status) return null;
  if (!status.installed) return <Badge variant="neutral">Not installed</Badge>;
  if (status.running === false) return <Badge variant="danger">Stopped</Badge>;
  return <Badge variant="success">{status.running ? "Running" : "Installed"}</Badge>;
}

function TaskRow({ task, state, canRun, onRun }: { task: TaskInfo; state?: TaskState; canRun: boolean; onRun: (task: TaskInfo, action?: string) => void }) {
  const installed = state?.status?.installed;
  return (
    <li className="task-row">
      <div className="task-text">
        <span className="task-title">
          {task.title} {stateBadge(state)}
        </span>
        <span className="muted small">{state?.status?.detail || task.summary}</span>
      </div>
      {canRun && (
        <div className="task-actions">
          {task.actions.map((action) =>
            action.id === "uninstall" && !installed ? null : (
              <Button
                key={action.id}
                size="sm"
                variant={action.id === "install" && !installed ? "secondary" : "ghost"}
                onClick={() => onRun(task, action.id)}
              >
                {action.id === "install" && installed ? "Reapply" : action.title}
              </Button>
            ),
          )}
        </div>
      )}
    </li>
  );
}

function Tasks({ host, canRun }: { host: Host; canRun: boolean }) {
  const tasks = useLoad((signal) => tasksApi.list(signal), []);
  const online = host.trusted && checkOf(host)?.ok === true;
  const [status, setStatus] = useState<HostStatus | null>(null);
  const [statusError, setStatusError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [running, setRunning] = useState<{ task: TaskInfo; action?: string } | null>(null);

  const look = async () => {
    setChecking(true);
    setStatusError(null);
    try {
      setStatus(await tasksApi.status(host.id));
    } catch (e) {
      setStatusError(messageOf(e));
    } finally {
      setChecking(false);
    }
  };
  const states = new Map(status?.tasks.map((t) => [t.task_id, t]));
  const groups = [...new Set(tasks.data?.map((t) => t.group))];

  return (
    <Card
      title="Tasks"
      subtitle="Install, configure and remove services. Every run can be a dry run first."
      actions={
        online && (
          <Button size="sm" variant="secondary" leftIcon="search" loading={checking} onClick={look}>
            {status ? "Look again" : "See what's installed"}
          </Button>
        )
      }
    >
      {!online && <Alert variant="info">Trust the host's key and check it before running tasks.</Alert>}
      {statusError && <Alert variant="danger">{statusError}</Alert>}
      <DataState loading={tasks.loading} error={tasks.error} onRetry={tasks.reload} skeleton="list">
        {groups.map((group) => (
          <section key={group} className="task-group">
            <h3>{group}</h3>
            <ul className="task-list">
              {tasks.data
                ?.filter((t) => t.group === group)
                .map((task) => (
                  <TaskRow key={task.id} task={task} state={states.get(task.id)} canRun={canRun && online} onRun={(t, a) => setRunning({ task: t, action: a })} />
                ))}
            </ul>
          </section>
        ))}
      </DataState>
      {running && <RunDialog host={host} task={running.task} action={running.action} onClose={() => setRunning(null)} />}
    </Card>
  );
}

export function HostPage() {
  const { id } = useParams();
  const hostId = Number(id);
  const { isAdmin } = useSession();
  const toast = useToast();
  const confirm = useConfirm();
  const navigate = useNavigate();
  const host = useLoad((signal) => hostsApi.get(hostId, signal), [hostId]);
  const runs = useLoad((signal) => runsApi.list({ host_id: hostId, limit: 8 }, signal), [hostId]);
  const [checking, setChecking] = useState(false);
  const [editing, setEditing] = useState(false);

  if (host.error) return <ErrorState title="Couldn't load this host" description={messageOf(host.error)} onRetry={host.reload} />;
  if (!host.data) return <Skeleton lines={8} />;
  const h = host.data;
  const check = checkOf(h);
  const needsKey = h.trusted && h.auth === "app-key" && !check?.ok;

  const runCheck = async () => {
    setChecking(true);
    try {
      const checked = await hostsApi.check(h.id);
      host.set(checked);
      const result = checkOf(checked);
      if (result?.ok) toast.success(`${h.name} is reachable`);
      else toast.error(`Couldn't reach ${h.name}`, { description: result?.error });
    } catch (e) {
      toast.error("Check failed", { description: messageOf(e) });
    } finally {
      setChecking(false);
    }
  };

  const remove = async () => {
    const ok = await confirm({
      title: `Remove ${h.name} from the app?`,
      description: "Nothing on the server changes. Its saved passwords are deleted from this computer.",
      confirmLabel: "Remove",
      destructive: true,
    });
    if (!ok) return;
    await hostsApi.remove(h.id);
    toast.success(`Removed ${h.name}`);
    navigate("/");
  };

  return (
    <div className="stack-lg">
      <PageHeader
        back={{ href: "/", label: "Hosts" }}
        title={h.name}
        description={`${h.username}@${h.address}${h.port !== 22 ? `:${h.port}` : ""}${h.notes ? ` · ${h.notes}` : ""}`}
        badges={<HostHealth host={h} />}
        actions={
          <>
            {h.trusted && (
              <Button variant="secondary" leftIcon="refresh" loading={checking} onClick={runCheck}>
                Check
              </Button>
            )}
            {isAdmin && (
              <>
                <Button variant="ghost" leftIcon="edit" onClick={() => setEditing(true)}>
                  Edit
                </Button>
                <Button variant="ghost" leftIcon="trash" onClick={remove}>
                  Remove
                </Button>
              </>
            )}
          </>
        }
      />
      {isAdmin && !h.trusted && <TrustKey host={h} onTrusted={(trusted) => host.set(trusted)} />}
      {isAdmin && needsKey && <InstallKey host={h} onDone={(done) => host.set(done)} />}
      <Facts host={h} />
      <Tasks host={h} canRun={isAdmin} />
      <Card title="Recent runs">
        <RunList runs={runs} showHost={false} />
      </Card>
      {editing && (
        <HostForm
          host={h}
          open
          onClose={() => setEditing(false)}
          onSaved={(saved) => {
            setEditing(false);
            host.set(saved);
            toast.success("Saved");
          }}
        />
      )}
    </div>
  );
}
