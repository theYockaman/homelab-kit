import { type FormEvent, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Alert, Button, Card, Input, PasswordInput } from "@theyockaman/ui";
import { MIN_PASSWORD } from "../api";
import { messageOf } from "../lib/format";
import { useSession } from "../session";

/** Only paths inside the app, so a link can't send someone elsewhere after they sign in. */
export function safeNext(next: string | null): string {
  return next && next.startsWith("/") && !next.startsWith("//") && !next.startsWith("/sign-in") && !next.startsWith("/setup")
    ? next
    : "/";
}

/** Sign in, or, when setup opened sign-up to everyone, make your own (read-only) account. */
export function SignInPage() {
  const { user, status, signIn, signUp } = useSession();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  const [joining, setJoining] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const canJoin = status?.signup === "open";
  const min = status?.min_password ?? MIN_PASSWORD;
  const appName = status?.app_name ?? "Homelab Kit";

  useEffect(() => {
    if (user) navigate(next, { replace: true });
  }, [user, next, navigate]);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    if (joining && password !== confirm) {
      setError("The two passwords don't match.");
      return;
    }
    setBusy(true);
    try {
      await (joining ? signUp : signIn)(username.trim(), password);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };

  const switchTo = (join: boolean) => {
    setJoining(join);
    setError(null);
    setPassword("");
    setConfirm("");
  };

  const ready = username.trim() && (joining ? password.length >= min && confirm : password);
  return (
    <div className="sign-in">
      <Card variant="outlined" className="sign-in-card">
        <h1>{joining ? "Create an account" : "Sign in"}</h1>
        <p className="muted">
          {joining ? `New accounts on ${appName} can look at everything; an admin can let you change things.` : "Set up and check your home servers."}
        </p>
        <form onSubmit={submit} aria-label={joining ? "Create an account" : "Sign in"} className="stack">
          <Input label="Username" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} required autoFocus />
          <PasswordInput
            label="Password"
            autoComplete={joining ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            hint={joining ? `At least ${min} characters.` : undefined}
            showStrength={joining}
            required
          />
          {joining && (
            <PasswordInput label="Password again" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
          )}
          {error && (
            <Alert variant="danger" role="alert">
              {error}
            </Alert>
          )}
          <Button type="submit" fullWidth loading={busy} disabled={!ready}>
            {joining ? "Create account" : "Sign in"}
          </Button>
        </form>
        {canJoin && (
          <p className="muted sign-in-switch">
            {joining ? "Have an account? " : "New here? "}
            <Button variant="ghost" size="sm" onClick={() => switchTo(!joining)}>
              {joining ? "Sign in" : "Create an account"}
            </Button>
          </p>
        )}
      </Card>
    </div>
  );
}
