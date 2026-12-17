/**
 * The first-run setup wizard at /setup. A new install has no admin; until it has one every page comes here.
 *
 * Welcome (the one-time setup code from the server's log) → the admin account (or, after `homelab_kit setup reset
 * --keep-data`, taking over an old account with everything it owns) → app basics (name, time zone, who can
 * join) → one screen per step a feature adds in its `setup_steps.py` → done, signed in. The server checks each screen
 * as you leave it (`/api/setup/steps/<id>`) and everything again on Finish. A wrong code goes back to Welcome; setup
 * finished elsewhere goes to sign-in.
 */

import { type ReactNode, useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Input,
  PasswordInput,
  RadioGroup,
  Select,
  Spinner,
  Switch,
  Textarea,
  Wizard,
  type WizardStep,
} from "@theyockaman/ui";
import {
  ApiError,
  type Basics,
  MIN_PASSWORD,
  type SetupInfo,
  type SetupStep,
  type SignupMode,
  type StepField,
  type StepValues,
  setupApi,
  type Takeover,
  type User,
} from "../api";
import { messageOf } from "../lib/format";
import { useSession } from "../session";

const SIGNUP: Record<SignupMode, { label: string; help: string }> = {
  open: { label: "Open", help: "Anyone who can reach the app can make their own read-only account." },
  invite: { label: "Invite only (recommended)", help: "People join when an admin adds them on the People page." },
  off: { label: "Off", help: "No sign-up: only admins make accounts, on the People page." },
};

/** Every IANA time zone the browser knows, with `keep` first in the list if it's missing. */
function timeZones(...keep: string[]): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  const zones = intl.supportedValuesOf?.("timeZone") ?? [];
  return [...new Set([...keep.filter(Boolean), ...zones])].sort();
}

function browserZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone ?? "";
  } catch {
    return "";
  }
}

/** A field's starting value: what was typed before, else its default. */
function initialValues(step: SetupStep): StepValues {
  return Object.fromEntries(step.fields.map((f) => [f.name, f.default ?? (f.kind === "checkbox" ? false : "")]));
}

function FieldInput({ field, value, error, onChange }: { field: StepField; value: unknown; error?: string; onChange: (v: unknown) => void }) {
  const label = field.required ? field.label : `${field.label} (optional)`;
  const common = { label, hint: field.help || undefined, error, required: field.required, name: field.name };
  if (field.kind === "checkbox") {
    return <Checkbox label={label} name={field.name} checked={value === true} onChange={(e) => onChange(e.target.checked)} />;
  }
  if (field.kind === "select") {
    return <Select {...common} value={String(value ?? "")} options={field.options.map((o) => ({ value: o.value ?? "", label: o.label ?? o.value ?? "" }))} onChange={(e) => onChange(e.target.value)} />;
  }
  if (field.kind === "textarea") {
    return <Textarea {...common} rows={4} placeholder={field.placeholder || undefined} value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  }
  if (field.secret) {
    return <PasswordInput {...common} autoComplete="off" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)} />;
  }
  return (
    <Input
      {...common}
      type={field.kind === "text" ? "text" : field.kind}
      placeholder={field.placeholder || undefined}
      spellCheck={field.kind === "url" ? false : undefined}
      value={String(value ?? "")}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

export function SetupPage() {
  const { status, setupDone, reloadStatus } = useSession();
  const navigate = useNavigate();
  const [info, setInfo] = useState<SetupInfo | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [step, setStep] = useState(0);
  const [code, setCode] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [basics, setBasics] = useState<Basics | null>(null);
  const [values, setValues] = useState<Record<string, StepValues>>({});
  const [skipped, setSkipped] = useState<Record<string, boolean>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [welcomeError, setWelcomeError] = useState<string | null>(null);
  const [admin, setAdmin] = useState<User | null>(null);
  /** Old accounts `setup reset --keep-data` disabled (null until the code is checked), and the one to become. */
  const [options, setOptions] = useState<Takeover[] | null>(null);
  const [takeover, setTakeover] = useState<number | null>(null);

  // Once, on arrival: finishing changes the session's status, and loading again then would find setup done and
  // leave before the Done screen.
  useEffect(() => {
    setupApi
      .info()
      .then((found) => {
        if (!found.needed) {
          void reloadStatus().then(() => navigate("/sign-in", { replace: true }));
          return;
        }
        const defaults = found.defaults ?? { app_name: "Homelab Kit", timezone: "UTC", signup_mode: "invite" };
        const zone = browserZone();
        setBasics({ ...defaults, timezone: zone && timeZones(defaults.timezone).includes(zone) ? zone : defaults.timezone });
        setValues(Object.fromEntries((found.steps ?? []).map((s) => [s.id, initialValues(s)])));
        setInfo(found);
      })
      .catch((e) => setLoadError(messageOf(e)));
  }, [navigate, reloadStatus]);

  const min = info?.min_password ?? MIN_PASSWORD;
  const takenOver = options?.find((o) => o.id === takeover);
  const featureSteps = useMemo(() => info?.steps ?? [], [info]);
  const appName = basics?.app_name.trim() || status?.app_name || "Homelab Kit";

  /** The server's answer to a failed write: a wrong code goes back to Welcome, a finished setup to sign-in. */
  const problem = (e: unknown): string | false => {
    if (e instanceof ApiError && e.status === 409) {
      void reloadStatus().then(() => navigate("/sign-in", { replace: true }));
      return false;
    }
    if (e instanceof ApiError && e.status === 403 && step !== 0) {
      setWelcomeError(`${e.message}. Enter it again.`);
      setStep(0);
      return false;
    }
    return messageOf(e);
  };

  /** Ask the server about one screen; field problems show next to the field. */
  const checkWith = async (id: string, stepValues: StepValues): Promise<string | false | true> => {
    setErrors({});
    try {
      const result = await setupApi.checkStep(code, id, stepValues);
      if (result.ok) return true;
      if (result.field) {
        setErrors({ [`${id}.${result.field}`]: result.message });
        return false;
      }
      return result.message;
    } catch (e) {
      return problem(e);
    }
  };

  if (loadError) {
    return (
      <div className="setup">
        <Alert variant="danger" title="Couldn't load setup">
          {loadError}
        </Alert>
      </div>
    );
  }
  if (!info || !basics) {
    return (
      <div className="loading-screen">
        <Spinner size="lg" label="Loading" />
      </div>
    );
  }

  if (admin) {
    return (
      <div className="setup">
        <Card variant="outlined" className="setup-card stack">
          <h1>{appName} is ready</h1>
          <p role="status">
            You're signed in as <strong>{admin.username}</strong> (admin).
          </p>
          <ul className="setup-next">
            {takenOver && <li>You took over {takenOver.username}'s account: everything it made is yours.</li>}
            {options && options.length > (takenOver ? 1 : 0) && <li>The other old accounts stay disabled. Turn them back on on the People page.</li>}
            <li>Add a server on the Hosts page, trust its key, and install the app's key.</li>
            <li>Add people on the People page (in the account menu).</li>
            <li>
              Locked out later? On the computer it runs on: <code>homelab_kit users reset-password {admin.username}</code>.
            </li>
          </ul>
          <div>
            <Button onClick={() => navigate("/", { replace: true })}>Open {appName}</Button>
          </div>
        </Card>
      </div>
    );
  }

  const welcome: WizardStep = {
    label: "Welcome",
    content: (
      <div className="stack">
        <h2>Welcome to {status?.app_name ?? "Homelab Kit"}</h2>
        <p>This install has no admin yet. In a few steps you'll make the admin account, name the app and choose who can join.</p>
        <Input
          label="Setup code"
          name="code"
          autoComplete="one-time-code"
          spellCheck={false}
          autoCapitalize="characters"
          placeholder="ABCD-EFGH-JKLM"
          required
          autoFocus
          value={code}
          error={welcomeError ?? undefined}
          onChange={(e) => {
            setCode(e.target.value);
            setWelcomeError(null);
          }}
          hint={
            <>
              The server printed it when it started, so only someone who can see the server can finish setup. The installer
              showed it too. Otherwise: <code>./compose.sh logs api</code> (Windows: <code>.\compose.ps1 logs api</code>),{" "}
              <code>var/data/setup-code.txt</code>, or <code>homelab_kit setup code</code> on the server.
            </>
          }
        />
      </div>
    ),
    validate: async () => {
      setWelcomeError(null);
      try {
        const found = await setupApi.checkCode(code.trim());
        if (options === null) {
          // First time through: offer to keep the old admin's data, under its old name.
          setOptions(found);
          setTakeover(found[0]?.id ?? null);
          if (!username && found[0]) setUsername(found[0].username);
        }
        setCode(code.trim());
        return true;
      } catch (e) {
        if (e instanceof ApiError && e.status === 403) {
          setWelcomeError(e.message);
          return false;
        }
        return problem(e);
      }
    },
  };

  const matchHint: ReactNode = confirm ? (password === confirm ? "The passwords match." : "The passwords don't match yet.") : undefined;
  const adminStep: WizardStep = {
    label: "Admin account",
    content: (
      <div className="stack">
        <h2>Create the admin account</h2>
        <p className="muted">The admin can add servers, run tasks and add people.</p>
        {options && options.length > 0 && (
          <RadioGroup
            label="Existing data found"
            name="takeover"
            value={takeover === null ? "" : String(takeover)}
            error={errors["admin.takeover"]}
            onChange={(chosen) => {
              const next = chosen === "" ? null : Number(chosen);
              // Follow the choice with the name, unless someone typed their own.
              const typed = username.trim();
              if (!typed || typed === takenOver?.username) setUsername(options.find((o) => o.id === next)?.username ?? "");
              setTakeover(next);
            }}
            options={[
              ...options.map((o) => ({
                value: String(o.id),
                label: `Take over ${o.username} (${o.role === "admin" ? "admin" : "member"})`,
                description: `You become this account with the name and password below, and keep everything ${o.username} made.`,
              })),
              {
                value: "",
                label: "Start fresh",
                description: "A new account. The old accounts and their data stay, disabled: turn them back on on the People page.",
              },
            ]}
          />
        )}
        <Input
          label="Username"
          name="username"
          autoComplete="username"
          spellCheck={false}
          required
          value={username}
          error={errors["admin.username"]}
          onChange={(e) => setUsername(e.target.value)}
        />
        <PasswordInput
          label="Password"
          name="password"
          autoComplete="new-password"
          required
          showStrength
          hint={`At least ${min} characters. A few unrelated words make a strong one.`}
          value={password}
          error={errors["admin.password"]}
          onChange={(e) => setPassword(e.target.value)}
        />
        <PasswordInput
          label="Password again"
          name="confirm"
          autoComplete="new-password"
          required
          value={confirm}
          hint={password === confirm ? matchHint : undefined}
          error={confirm && password !== confirm ? matchHint : undefined}
          onChange={(e) => setConfirm(e.target.value)}
        />
      </div>
    ),
    validate: async () => {
      if (!username.trim()) return "Choose a username.";
      if (password.length < min) return `Use at least ${min} characters for the password.`;
      if (password !== confirm) return "The two passwords don't match. Type the same password in both.";
      return checkWith("admin", { username: username.trim(), password, takeover });
    },
  };

  const basicsStep: WizardStep = {
    label: "App basics",
    content: (
      <div className="stack">
        <h2>App basics</h2>
        <Input
          label="App name"
          name="app_name"
          required
          maxLength={64}
          hint="Shown in the top bar and on the sign-in page."
          value={basics.app_name}
          error={errors["basics.app_name"]}
          onChange={(e) => setBasics({ ...basics, app_name: e.target.value })}
        />
        <Select
          label="Time zone"
          name="timezone"
          hint="The app's home time zone, for schedules. We picked this browser's."
          value={basics.timezone}
          error={errors["basics.timezone"]}
          options={timeZones(basics.timezone, info.defaults?.timezone ?? "").map((tz) => ({ value: tz, label: tz.replace(/_/g, " ") }))}
          onChange={(e) => setBasics({ ...basics, timezone: e.target.value })}
        />
        <RadioGroup
          label="Who can join"
          name="signup_mode"
          value={basics.signup_mode}
          error={errors["basics.signup_mode"]}
          onChange={(mode) => setBasics({ ...basics, signup_mode: mode as SignupMode })}
          options={((info.signup_modes ?? ["open", "invite", "off"]) as SignupMode[]).map((mode) => ({
            value: mode,
            label: SIGNUP[mode].label,
            description: SIGNUP[mode].help,
          }))}
        />
      </div>
    ),
    validate: () => checkWith("basics", { ...basics, app_name: basics.app_name.trim() }),
  };

  const stepsFromFeatures: WizardStep[] = featureSteps.map((s) => {
    const off = Boolean(skipped[s.id]);
    return {
      label: s.title,
      optional: s.optional,
      content: (
        <div className="stack">
          <h2>{s.title}</h2>
          {s.description && <p className="muted">{s.description}</p>}
          {s.optional && (
            <Switch
              label="Skip this for now (you can set it up later)"
              checked={off}
              onChange={(e) => setSkipped({ ...skipped, [s.id]: e.target.checked })}
            />
          )}
          {!off &&
            s.fields.map((field) => (
              <FieldInput
                key={field.name}
                field={field}
                value={values[s.id]?.[field.name]}
                error={errors[`${s.id}.${field.name}`]}
                onChange={(v) => setValues({ ...values, [s.id]: { ...values[s.id], [field.name]: v } })}
              />
            ))}
        </div>
      ),
      validate: () => (off ? true : checkWith(s.id, values[s.id] ?? {})),
    };
  });

  const finish = async () => {
    try {
      const made = await setupApi.finish({
        code,
        admin: { username: username.trim(), password, takeover },
        basics: { ...basics, app_name: basics.app_name.trim() },
        steps: Object.fromEntries(featureSteps.map((s) => [s.id, skipped[s.id] ? null : (values[s.id] ?? {})])),
      });
      setPassword("");
      setConfirm("");
      setAdmin(made);
      setupDone(made, basics.app_name.trim());
    } catch (e) {
      const message = problem(e);
      if (message) throw new Error(message);
    }
  };

  return (
    <div className="setup">
      <Card variant="outlined" className="setup-card">
        <Wizard
          steps={[welcome, adminStep, basicsStep, ...stepsFromFeatures]}
          step={step}
          onStepChange={(next) => {
            setErrors({});
            setStep(next);
          }}
          onFinish={finish}
          nextLabel="Continue"
          finishLabel="Finish setup"
          busyLabel="Checking…"
        />
      </Card>
    </div>
  );
}
