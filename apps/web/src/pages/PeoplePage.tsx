/** Admins add the people who can sign in (there is no public sign-up) and switch accounts off. */

import { type FormEvent, useState } from "react";
import { Alert, Avatar, Badge, Button, Card, EmptyState, ErrorState, Input, PageHeader, PasswordInput, Select, Skeleton, useToast } from "@theyockaman/ui";
import { MIN_PASSWORD, type Role, type User, usersApi } from "../api";
import { ago, messageOf } from "../lib/format";
import { useLoad } from "../lib/useLoad";
import { useSession } from "../session";

function AddPerson({ onAdded }: { onAdded: (user: User) => void }) {
  const toast = useToast();
  const min = useSession().status?.min_password ?? MIN_PASSWORD;
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>("staff");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const made = await usersApi.create(username.trim(), password, role);
      onAdded(made);
      setUsername("");
      setPassword("");
      toast.success(`Added ${made.username}`);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Card title="Add someone" subtitle="Share the username and password with them yourself.">
      <form onSubmit={submit} className="add-person">
        <Input label="Username" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="off" required />
        <PasswordInput label="Password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" minLength={min} title={`At least ${min} characters`} required />
        <Select
          label="Role"
          value={role}
          onChange={(e) => setRole(e.target.value as Role)}
          options={[
            { value: "staff", label: "Member" },
            { value: "admin", label: "Admin" },
          ]}
        />
        <Button type="submit" loading={busy} disabled={!username.trim() || !password}>
          Add
        </Button>
      </form>
      {error && <Alert variant="danger">{error}</Alert>}
    </Card>
  );
}

export function PeoplePage() {
  const { user } = useSession();
  const toast = useToast();
  const people = useLoad(() => (user?.role === "admin" ? usersApi.list() : Promise.resolve([])), [user]);

  if (user === undefined) return null;
  if (user?.role !== "admin") {
    return <EmptyState icon="lock" title="Admins only" description="Ask an admin if you need an account changed." />;
  }

  const toggle = async (person: User) => {
    try {
      const changed = await usersApi.update(person.id, { active: !person.active });
      people.set((people.data ?? []).map((p) => (p.id === changed.id ? changed : p)));
    } catch (e) {
      toast.error("Couldn't change that account", { description: messageOf(e) });
    }
  };

  return (
    <div className="people narrow-page stack-lg">
      <PageHeader title="People" description="Who can sign in. Members can look; admins can change servers." />
      <AddPerson onAdded={(made) => people.set([...(people.data ?? []), made])} />
      {people.error ? (
        <ErrorState title="Couldn't load people" description={messageOf(people.error)} onRetry={people.reload} />
      ) : !people.data ? (
        <Skeleton lines={4} />
      ) : (
        <ul className="people-list">
          {people.data.map((person) => (
            <li key={person.id}>
              <Avatar name={person.username} />
              <span className="people-name">
                {person.username}
                <span className="muted small"> · added {ago(person.created_at)}</span>
              </span>
              <Badge variant={person.role === "admin" ? "primary" : "neutral"}>{person.role === "admin" ? "Admin" : "Member"}</Badge>
              {!person.active && <Badge variant="warning">Off</Badge>}
              {person.id !== user.id && (
                <Button size="sm" variant="ghost" onClick={() => toggle(person)}>
                  {person.active ? "Switch off" : "Switch on"}
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
