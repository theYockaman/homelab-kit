/** Every host at a glance: reachable or not, OS, disk and memory, and when it was last checked. */

import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, DataState, PageHeader, ProgressBar, useToast } from "@theyockaman/ui";
import { checkOf, type Host, hostsApi } from "../api";
import { HostForm } from "../components/HostForm";
import { ImportHosts } from "../components/ImportHosts";
import { ago, kb, uptime } from "../lib/format";
import { useLoad } from "../lib/useLoad";
import { useSession } from "../session";

export function HostHealth({ host }: { host: Host }) {
  const check = checkOf(host);
  if (!host.trusted) return <Badge variant="warning">Key not trusted</Badge>;
  if (!check) return <Badge variant="neutral">Not checked</Badge>;
  if (!check.ok) return <Badge variant="danger">Unreachable</Badge>;
  if (check.supported === false) return <Badge variant="warning">Not Ubuntu/Debian</Badge>;
  return <Badge variant="success">Online</Badge>;
}

function HostCard({ host }: { host: Host }) {
  const navigate = useNavigate();
  const check = checkOf(host);
  const memUsed =
    check?.mem_total_kb && check.mem_available_kb != null ? Math.round(100 * (1 - check.mem_available_kb / check.mem_total_kb)) : null;
  return (
    <Card
      interactive
      effect="lift"
      className="host-card"
      onClick={() => navigate(`/hosts/${host.id}`)}
      title={host.name}
      subtitle={`${host.username}@${host.address}${host.port !== 22 ? `:${host.port}` : ""}`}
      actions={<HostHealth host={host} />}
    >
      {check?.ok ? (
        <div className="host-facts">
          <span>{check.os_name}</span>
          <span className="muted small">
            {check.arch} · up {uptime(check.uptime_seconds)} · load {check.load ?? "?"}
          </span>
          {check.disk_used_pct != null && <ProgressBar meter tone="auto" size="sm" value={check.disk_used_pct} label="Disk" showValue />}
          {memUsed != null && (
            <ProgressBar meter tone="auto" size="sm" value={memUsed} label={`Memory of ${kb(check.mem_total_kb)}`} showValue />
          )}
        </div>
      ) : check?.error ? (
        <p className="muted small">{check.error}</p>
      ) : (
        <p className="muted small">{host.trusted ? "Open it and press Check." : "Open it to compare and trust its SSH key."}</p>
      )}
      <p className="muted small host-checked">Checked {ago(host.checked_at)}</p>
    </Card>
  );
}

export function HostsPage() {
  const { isAdmin } = useSession();
  const toast = useToast();
  const navigate = useNavigate();
  const hosts = useLoad((signal) => hostsApi.list(signal), []);
  const [adding, setAdding] = useState(false);
  const [importing, setImporting] = useState(false);

  return (
    <div className="stack-lg">
      <PageHeader
        title="Hosts"
        description="Your Ubuntu and Debian servers. The app checks each one every few minutes."
        actions={
          isAdmin && (
            <>
              <Button variant="secondary" leftIcon="download" onClick={() => setImporting(true)}>
                Import
              </Button>
              <Button leftIcon="plus" onClick={() => setAdding(true)}>
                Add host
              </Button>
            </>
          )
        }
      />
      <DataState
        loading={hosts.loading && !hosts.data}
        error={hosts.error}
        empty={hosts.data?.length === 0}
        skeleton="cards"
        onRetry={hosts.reload}
        emptyState={{
          icon: "server",
          title: "No hosts yet",
          description: isAdmin ? "Add a server, or import the ones in your SSH config." : "An admin adds the servers.",
        }}
      >
        <div className="host-grid">
          {hosts.data?.map((host) => (
            <HostCard key={host.id} host={host} />
          ))}
        </div>
      </DataState>
      {adding && (
        <HostForm
          open
          onClose={() => setAdding(false)}
          onSaved={(host) => {
            setAdding(false);
            toast.success(`Added ${host.name}`);
            navigate(`/hosts/${host.id}`);
          }}
        />
      )}
      {importing && (
        <ImportHosts
          open
          onClose={() => setImporting(false)}
          onImported={(added) => {
            setImporting(false);
            toast.success(added.length ? `Imported ${added.length} host${added.length === 1 ? "" : "s"}` : "Nothing new to import");
            hosts.reload();
          }}
        />
      )}
    </div>
  );
}
