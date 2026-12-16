/** Add or edit a host. Passwords go to the OS keychain (or the encrypted secrets file in Docker), never the database. */

import { type FormEvent, useState } from "react";
import { Alert, Button, Input, Modal, NumberInput, PasswordInput, Select, Textarea } from "@theyockaman/ui";
import { type Auth, type Host, hostsApi } from "../api";
import { messageOf } from "../lib/format";

const AUTH_OPTIONS: { value: Auth; label: string }[] = [
  { value: "app-key", label: "The app's own SSH key (recommended)" },
  { value: "key-file", label: "A key file on this computer" },
  { value: "agent", label: "My SSH agent" },
  { value: "password", label: "A password" },
];

export function HostForm({ host, open, onClose, onSaved }: { host?: Host; open: boolean; onClose: () => void; onSaved: (host: Host) => void }) {
  const [name, setName] = useState(host?.name ?? "");
  const [address, setAddress] = useState(host?.address ?? "");
  const [port, setPort] = useState<number>(host?.port ?? 22);
  const [username, setUsername] = useState(host?.username ?? "");
  const [auth, setAuth] = useState<Auth>(host?.auth ?? "app-key");
  const [keyPath, setKeyPath] = useState(host?.key_path ?? "");
  const [password, setPassword] = useState("");
  const [sudoPassword, setSudoPassword] = useState("");
  const [notes, setNotes] = useState(host?.notes ?? "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const fields = {
        name: name.trim(),
        address: address.trim(),
        port,
        username: username.trim(),
        auth,
        key_path: auth === "key-file" ? keyPath.trim() || null : null,
        notes,
      };
      const saved = host
        ? await hostsApi.update(host.id, {
            ...fields,
            ...(password ? { password } : {}),
            ...(sudoPassword ? { sudo_password: sudoPassword } : {}),
          })
        : await hostsApi.add({ ...fields, password: password || null, sudo_password: sudoPassword || null });
      onSaved(saved);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onClose={onClose}
      title={host ? `Edit ${host.name}` : "Add a host"}
      description="An Ubuntu or Debian machine the app reaches over SSH."
      size="md"
    >
      <form onSubmit={submit} className="stack" aria-label={host ? "Edit host" : "Add host"}>
        <div className="form-row">
          <Input label="Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="nas" required autoFocus />
          <Input label="Address" value={address} onChange={(e) => setAddress(e.target.value)} placeholder="192.168.1.20 or nas.local" required />
        </div>
        <div className="form-row">
          <Input label="User" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="pi" required />
          <NumberInput label="SSH port" value={port} min={1} max={65535} onChange={(value) => setPort(Number(value) || 22)} />
        </div>
        <Select label="Sign in with" value={auth} onChange={(e) => setAuth(e.target.value as Auth)} options={AUTH_OPTIONS} />
        {auth === "app-key" && !host && (
          <p className="muted small">After adding the host, use “Install the app's key” once with the account's password.</p>
        )}
        {auth === "key-file" && (
          <Input label="Key file" value={keyPath} onChange={(e) => setKeyPath(e.target.value)} placeholder="~/.ssh/id_ed25519" required />
        )}
        {auth === "password" && (
          <PasswordInput
            label="Password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            hint={host?.has_password ? "Blank keeps the saved one." : undefined}
            required={!host?.has_password}
          />
        )}
        <PasswordInput
          label="sudo password (optional)"
          autoComplete="new-password"
          value={sudoPassword}
          onChange={(e) => setSudoPassword(e.target.value)}
          hint={host?.has_sudo_password ? "Blank keeps the saved one." : "Only if sudo asks for one and it differs from the sign-in password."}
        />
        <Textarea label="Notes" value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} />
        {error && (
          <Alert variant="danger" role="alert">
            {error}
          </Alert>
        )}
        <div className="form-actions">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={busy} disabled={!name.trim() || !address.trim() || !username.trim()}>
            {host ? "Save" : "Add host"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}
