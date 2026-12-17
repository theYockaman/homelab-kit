/** Network tools that run where the app runs: ping, DNS, a port check of your own hosts, and a speed test. */

import { type FormEvent, type ReactNode, useState } from "react";
import { Alert, Badge, Button, Card, CodeBlock, Input, NumberInput, PageHeader, Select, Stat, Tabs } from "@theyockaman/ui";
import { type DnsResult, networkApi, type PingResult, type PortResult, type SpeedResult } from "../api";
import { messageOf } from "../lib/format";
import { useLoad } from "../lib/useLoad";

function useTool<T>() {
  const [result, setResult] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async (work: () => Promise<T>) => {
    setBusy(true);
    setError(null);
    try {
      setResult(await work());
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };
  return { result, error, busy, run };
}

function ToolForm({ onSubmit, children, busy, label }: { onSubmit: () => void; children: ReactNode; busy: boolean; label: string }) {
  return (
    <form
      className="tool-form"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        onSubmit();
      }}
    >
      {children}
      <Button type="submit" loading={busy}>
        {label}
      </Button>
    </form>
  );
}

function Ping() {
  const [target, setTarget] = useState("");
  const [count, setCount] = useState(4);
  const tool = useTool<PingResult>();
  const r = tool.result;
  return (
    <div className="stack">
      <ToolForm busy={tool.busy} label="Ping" onSubmit={() => void tool.run(() => networkApi.ping(target.trim(), count))}>
        <Input label="Host or IP" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="192.168.1.1" required />
        <NumberInput label="Count" value={count} min={1} max={20} onChange={(v) => setCount(v ?? 4)} />
      </ToolForm>
      {tool.error && <Alert variant="danger">{tool.error}</Alert>}
      {r && (
        <>
          <div className="stats">
            <Stat label="Received" value={`${r.received}/${r.sent}`} caption={`${r.loss_pct}% lost`} />
            <Stat label="Average" value={r.avg_ms != null ? `${r.avg_ms} ms` : "—"} />
            <Stat label="Fastest" value={r.min_ms != null ? `${r.min_ms} ms` : "—"} />
            <Stat label="Slowest" value={r.max_ms != null ? `${r.max_ms} ms` : "—"} />
          </div>
          {r.method !== "icmp" && <p className="muted small">Measured as TCP connect time ({r.method}).</p>}
          {r.output && <CodeBlock code={r.output} plain maxHeight={240} />}
        </>
      )}
    </div>
  );
}

const TYPES = ["A", "AAAA", "CNAME", "MX", "TXT", "NS", "SOA", "SRV", "PTR"];

function Dns() {
  const [name, setName] = useState("");
  const [type, setType] = useState("A");
  const [server, setServer] = useState("");
  const tool = useTool<DnsResult>();
  const r = tool.result;
  return (
    <div className="stack">
      <ToolForm busy={tool.busy} label="Look up" onSubmit={() => void tool.run(() => networkApi.dns(name.trim(), type, server.trim() || null))}>
        <Input label="Name (or an IP for PTR)" value={name} onChange={(e) => setName(e.target.value)} placeholder="nas.local" required />
        <Select label="Type" value={type} onChange={(e) => setType(e.target.value)} options={TYPES.map((t) => ({ value: t, label: t }))} />
        <Input label="DNS server (optional)" value={server} onChange={(e) => setServer(e.target.value)} placeholder="Pi-hole's IP" />
      </ToolForm>
      {tool.error && <Alert variant="danger">{tool.error}</Alert>}
      {r && (
        <Card
          title={`${r.type} ${r.name}`}
          subtitle={`From ${r.server} in ${r.elapsed_ms} ms${r.ttl != null ? ` · TTL ${r.ttl}s` : ""}`}
          actions={r.error ? <Badge variant="warning">{r.error}</Badge> : <Badge variant="success">{r.answers.length} found</Badge>}
        >
          {r.answers.length > 0 && <CodeBlock code={r.answers.join("\n")} plain copyable />}
        </Card>
      )}
    </div>
  );
}

function Ports() {
  const [target, setTarget] = useState("");
  const [ports, setPorts] = useState("common");
  const tool = useTool<PortResult>();
  const r = tool.result;
  return (
    <div className="stack">
      <p className="muted small">For your own machines only: private and Tailscale addresses, or hosts you've added.</p>
      <ToolForm busy={tool.busy} label="Check" onSubmit={() => void tool.run(() => networkApi.ports(target.trim(), ports.trim()))}>
        <Input label="Host or IP" value={target} onChange={(e) => setTarget(e.target.value)} placeholder="192.168.1.20" required />
        <Input label="Ports" value={ports} onChange={(e) => setPorts(e.target.value)} hint='"common", or e.g. 22,80,8000-8100' />
      </ToolForm>
      {tool.error && <Alert variant="danger">{tool.error}</Alert>}
      {r && (
        <Card title={`${r.open.length} open on ${r.target}`} subtitle={`${r.address} · checked ${r.checked} ports in ${(r.elapsed_ms / 1000).toFixed(1)} s`}>
          {r.open.length ? (
            <ul className="port-list">
              {r.open.map((p) => (
                <li key={p.port}>
                  <strong>{p.port}</strong> <span className="muted">{p.service || "—"}</span> <span className="muted small">{p.ms} ms</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">Nothing answered.</p>
          )}
        </Card>
      )}
    </div>
  );
}

function Speed() {
  const tool = useTool<SpeedResult>();
  const r = tool.result;
  return (
    <div className="stack">
      <p className="muted small">Downloads 25 MB from and uploads 10 MB to Cloudflare's nearest speed test server.</p>
      <div>
        <Button loading={tool.busy} leftIcon="gauge" onClick={() => void tool.run(() => networkApi.speed(25, 10))}>
          {tool.busy ? "Testing…" : "Start speed test"}
        </Button>
      </div>
      {tool.error && <Alert variant="danger">{tool.error}</Alert>}
      {r && (
        <div className="stats">
          <Stat icon="download" label="Download" value={r.download_mbps != null ? `${r.download_mbps} Mbps` : "—"} />
          <Stat icon="upload" label="Upload" value={r.upload_mbps != null ? `${r.upload_mbps} Mbps` : "—"} />
          <Stat icon="activity" label="Latency" value={r.latency_ms != null ? `${r.latency_ms} ms` : "—"} caption={r.jitter_ms != null ? `jitter ${r.jitter_ms} ms` : undefined} />
          <Stat icon="globe" label="Server" value={r.server} />
        </div>
      )}
    </div>
  );
}

export function NetworkPage() {
  const where = useLoad(() => networkApi.where(), []);
  const from = where.data ? `${where.data.docker ? "the Docker container on " : ""}${where.data.hostname} (${where.data.os})` : "the machine the app runs on";
  return (
    <div className="stack-lg">
      <PageHeader title="Network" description={`These run from ${from}.`} />
      <Card>
        <Tabs
          items={[
            { id: "ping", label: "Ping", icon: "activity", content: <Ping /> },
            { id: "dns", label: "DNS", icon: "globe", content: <Dns /> },
            { id: "ports", label: "Ports", icon: "plug", content: <Ports /> },
            { id: "speed", label: "Speed test", icon: "gauge", content: <Speed /> },
          ]}
        />
      </Card>
    </div>
  );
}
