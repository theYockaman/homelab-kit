import { type FormEvent, useState } from "react";
import { Alert, Button, Card, CodeBlock, PageHeader, PasswordInput, SegmentedControl, useTheme, useToast } from "@theyockaman/ui";
import { authApi, hostsApi, MIN_PASSWORD } from "../api";
import { messageOf } from "../lib/format";
import { useLoad } from "../lib/useLoad";
import { useSession } from "../session";

function Appearance() {
  const { mode, setMode } = useTheme();
  return (
    <Card title="Appearance" subtitle="Light, dark, or match your device.">
      <SegmentedControl
        aria-label="Theme"
        value={mode}
        onChange={(value) => setMode(value as "light" | "dark" | "system")}
        options={[
          { value: "light", label: "Light", icon: "sun" },
          { value: "dark", label: "Dark", icon: "moon" },
          { value: "system", label: "Device", icon: "monitor" },
        ]}
      />
    </Card>
  );
}

function Password() {
  const toast = useToast();
  const min = useSession().status?.min_password ?? MIN_PASSWORD;
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await authApi.changePassword(current, next);
      setCurrent("");
      setNext("");
      toast.success("Password changed");
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="Your password">
      <form onSubmit={submit} className="stack narrow">
        <PasswordInput label="Current password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
        <PasswordInput label="New password" autoComplete="new-password" showStrength hint={`At least ${min} characters.`} minLength={min} value={next} onChange={(e) => setNext(e.target.value)} required />
        {error && <Alert variant="danger">{error}</Alert>}
        <div>
          <Button type="submit" loading={busy} disabled={!current || !next}>
            Change password
          </Button>
        </div>
      </form>
    </Card>
  );
}

function AppKey() {
  const key = useLoad(() => hostsApi.appKey(), []);
  return (
    <Card title="The app's SSH key" subtitle="Add this public key to a server's ~/.ssh/authorized_keys to let the app in. The private half stays in this computer's keychain.">
      {key.error ? <Alert variant="danger">{messageOf(key.error)}</Alert> : key.data && <CodeBlock code={key.data.public_key} plain copyable />}
      {key.data && <p className="muted small mono">{key.data.fingerprint}</p>}
    </Card>
  );
}

export function SettingsPage() {
  return (
    <div className="narrow-page stack-lg">
      <PageHeader title="Settings" />
      <Appearance />
      <Password />
      <AppKey />
    </div>
  );
}
