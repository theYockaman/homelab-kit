import { type FormEvent, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Alert, Button, Card, Input, PasswordInput } from "@theyockaman/ui";
import { authApi } from "../api";
import { messageOf } from "../lib/format";
import { useSession } from "../session";

/** Only paths inside the app, so a link can't send someone elsewhere after they sign in. */
export function safeNext(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/sign-in") ? next : "/";
}

export function SignInPage() {
  const { user, signIn } = useSession();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [noUsers, setNoUsers] = useState(false);

  useEffect(() => {
    authApi
      .status()
      .then((s) => setNoUsers(!s.users))
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (user) navigate(next, { replace: true });
  }, [user, next, navigate]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(username.trim(), password);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="sign-in">
      <Card variant="outlined" className="sign-in-card">
        <h1>Sign in</h1>
        <p className="muted">Set up and check your home servers.</p>
        {noUsers && (
          <Alert variant="info" title="No accounts yet">
            Make the first admin where the app runs: <code>homelab_kit users create-admin &lt;name&gt;</code> (in Docker:{" "}
            <code>./compose.sh exec api homelab_kit users create-admin &lt;name&gt;</code>), then sign in here.
          </Alert>
        )}
        <form onSubmit={submit} aria-label="Sign in" className="stack">
          <Input label="Username" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
          <PasswordInput label="Password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          {error && (
            <Alert variant="danger" role="alert">
              {error}
            </Alert>
          )}
          <Button type="submit" fullWidth loading={busy} disabled={!username.trim() || !password}>
            Sign in
          </Button>
        </form>
      </Card>
    </div>
  );
}
