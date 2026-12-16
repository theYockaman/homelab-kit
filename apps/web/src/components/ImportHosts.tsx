/** Import hosts from an OpenSSH config: this computer's ~/.ssh/config, or text pasted in. */

import { useEffect, useState } from "react";
import { Alert, Button, Checkbox, Input, Modal, Tabs, Textarea } from "@theyockaman/ui";
import { type ConfigEntry, type Host, hostsApi } from "../api";
import { messageOf } from "../lib/format";

export function ImportHosts({ open, onClose, onImported }: { open: boolean; onClose: () => void; onImported: (hosts: Host[]) => void }) {
  const [entries, setEntries] = useState<ConfigEntry[] | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [text, setText] = useState("");
  const [username, setUsername] = useState("root");
  const [tab, setTab] = useState("local");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    hostsApi
      .localConfig()
      .then((found) => {
        setEntries(found);
        setPicked(new Set(found.map((e) => e.name)));
        if (!found.length) setTab("paste");
      })
      .catch(() => {
        setEntries([]);
        setTab("paste");
      });
  }, [open]);

  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      const added = tab === "local" ? await hostsApi.import("", [...picked], username) : await hostsApi.import(text, null, username);
      onImported(added);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  const toggle = (name: string) => {
    const next = new Set(picked);
    if (next.has(name)) next.delete(name);
    else next.add(name);
    setPicked(next);
  };

  return (
    <Modal open={open} onClose={onClose} title="Import from SSH config" description="Hosts that are already in the app are skipped." size="md">
      <div className="stack">
        <Tabs
          value={tab}
          onChange={setTab}
          items={[
            {
              id: "local",
              label: "This computer",
              disabled: !entries?.length,
              content: (
                <div className="stack">
                  {entries?.map((entry) => (
                    <Checkbox
                      key={entry.name}
                      checked={picked.has(entry.name)}
                      onChange={() => toggle(entry.name)}
                      label={
                        <span>
                          <strong>{entry.name}</strong>{" "}
                          <span className="muted">
                            {entry.username ? `${entry.username}@` : ""}
                            {entry.address}
                            {entry.port !== 22 ? `:${entry.port}` : ""}
                          </span>
                        </span>
                      }
                    />
                  ))}
                </div>
              ),
            },
            {
              id: "paste",
              label: "Paste",
              content: (
                <Textarea
                  label="SSH config"
                  rows={8}
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder={"Host nas\n  HostName 192.168.1.20\n  User pi"}
                  hint="Running in Docker, the container can't see your ~/.ssh/config: paste it here."
                />
              ),
            },
          ]}
        />
        <Input label="User for hosts without a User line" value={username} onChange={(e) => setUsername(e.target.value)} />
        {error && <Alert variant="danger">{error}</Alert>}
        <div className="form-actions">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={run} loading={busy} disabled={tab === "local" ? !picked.size : !text.trim()}>
            Import
          </Button>
        </div>
      </div>
    </Modal>
  );
}
