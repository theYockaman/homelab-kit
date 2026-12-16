/** Typed clients for every API feature the UI uses. Types come from the API's OpenAPI schema (`npm run types`). */

import { query, request } from "./http";
import type { components } from "./schema";

export * from "./http";

type S = components["schemas"];
export type User = S["User"];
export type Role = User["role"];
export type Host = S["Host"];
export type HostIn = S["HostIn"];
export type HostChange = S["HostChange"];
export type Auth = Host["auth"];
export type ConfigEntry = S["ConfigEntry"];
export type KeyScan = S["KeyScan"];
export type Facts = S["Facts"];
export type TaskInfo = S["TaskInfo"];
export type Action = S["Action"];
export type TaskState = S["TaskState"];
export type TaskStatus = S["TaskStatus"];
export type HostStatus = S["HostStatus"];
export type Run = S["Run"];
export type RunIn = S["RunIn"];
export type LogLine = S["LogLine"];
export type PingResult = S["PingResult"];
export type DnsResult = S["DnsResult"];
export type PortResult = S["PortResult"];
export type SpeedResult = S["SpeedResult"];
export type AuthStatus = S["Status"];
export type SignupMode = AuthStatus["signup"];
export type SetupInfo = S["SetupInfo"];
export type SetupStep = S["Step"];
export type StepField = S["Field"];
export type StepResult = S["StepResult"];
export type Basics = S["Basics"];
/** An account `homelab_kit setup reset --keep-data` disabled, which the new admin can take over with all it owns. */
export type Takeover = S["Takeover"];
/** The password minimum when the API can't be asked; the server's own rule (`[auth] min_password_length`) wins. */
export const MIN_PASSWORD = 8;
/** One step's values, by field name. */
export type StepValues = Record<string, unknown>;

/** What the last check found: `{ok: false, error}` or `{ok: true, os_name, ...facts}`. */
export interface Check {
  ok: boolean;
  error?: string;
  os_name?: string;
  arch?: string;
  hostname?: string;
  uptime_seconds?: number | null;
  disk_used_pct?: number | null;
  mem_total_kb?: number | null;
  mem_available_kb?: number | null;
  load?: number | null;
  supported?: boolean;
  [key: string]: unknown;
}

export function checkOf(host: Host): Check | null {
  return (host.check as Check | null) ?? null;
}

export const authApi = {
  /** Before anyone signs in: whether setup is still needed, the app's name, and whether sign-up is open. */
  status: () => request<AuthStatus>("/auth/status"),
  /** Who is signed in; throws ApiError 401 when nobody is. */
  me: () => request<User>("/auth/me"),
  login: async (username: string, password: string) =>
    (await request<{ user: User }>("/auth/login", { method: "POST", body: { username, password, bearer: false } })).user,
  /** Make your own account and sign in, when setup opened sign-up to everyone. */
  signup: async (username: string, password: string) =>
    (await request<{ user: User }>("/auth/signup", { method: "POST", body: { username, password, bearer: false } })).user,
  logout: () => request<void>("/auth/logout", { method: "POST" }),
  changePassword: (current: string, next: string) => request<void>("/auth/password", { method: "POST", body: { current, new: next } }),
};

export const usersApi = {
  list: () => request<User[]>("/users"),
  create: (username: string, password: string, role: Role) => request<User>("/users", { method: "POST", body: { username, password, role } }),
  update: (id: number, change: { role?: Role; active?: boolean }) => request<User>(`/users/${id}`, { method: "PATCH", body: change }),
};

export const hostsApi = {
  list: (signal?: AbortSignal) => request<Host[]>("/hosts", { signal }),
  get: (id: number, signal?: AbortSignal) => request<Host>(`/hosts/${id}`, { signal }),
  add: (host: HostIn) => request<Host>("/hosts", { method: "POST", body: host }),
  update: (id: number, change: HostChange) => request<Host>(`/hosts/${id}`, { method: "PATCH", body: change }),
  remove: (id: number) => request<void>(`/hosts/${id}`, { method: "DELETE" }),
  appKey: () => request<{ public_key: string; fingerprint: string }>("/hosts/app-key"),
  localConfig: () => request<ConfigEntry[]>("/hosts/ssh-config"),
  import: (text: string, names: string[] | null, username: string) =>
    request<Host[]>("/hosts/import", { method: "POST", body: { text, names, username } }),
  scan: (id: number) => request<KeyScan>(`/hosts/${id}/scan`, { method: "POST" }),
  trust: (id: number, fingerprint: string) => request<Host>(`/hosts/${id}/trust`, { method: "POST", body: { fingerprint } }),
  check: (id: number) => request<Host>(`/hosts/${id}/check`, { method: "POST" }),
  installKey: (id: number, password: string, keepForSudo: boolean) =>
    request<Host>(`/hosts/${id}/install-key`, { method: "POST", body: { password, keep_for_sudo: keepForSudo } }),
};

export const tasksApi = {
  list: (signal?: AbortSignal) => request<TaskInfo[]>("/tasks", { signal }),
  status: (hostId: number, signal?: AbortSignal) => request<HostStatus>(`/tasks/status/${hostId}`, { signal }),
};

export const runsApi = {
  start: (run: RunIn) => request<Run>("/runs", { method: "POST", body: run }),
  list: (filters: { host_id?: number; task_id?: string; limit?: number } = {}, signal?: AbortSignal) =>
    request<Run[]>(`/runs${query(filters)}`, { signal }),
  get: (id: number, signal?: AbortSignal) => request<Run>(`/runs/${id}`, { signal }),
  log: (id: number, after: number, signal?: AbortSignal) => request<LogLine[]>(`/runs/${id}/log${query({ after })}`, { signal }),
  cancel: (id: number) => request<{ cancelled: boolean; status: string }>(`/runs/${id}/cancel`, { method: "POST" }),
};

export const networkApi = {
  where: () => request<{ os: string; release: string; docker: boolean; hostname: string; python: string }>("/network/where"),
  ping: (target: string, count: number) => request<PingResult>("/network/ping", { method: "POST", body: { target, count } }),
  dns: (name: string, type: string, server: string | null) =>
    request<DnsResult>("/network/dns", { method: "POST", body: { name, type, server: server || null } }),
  ports: (target: string, ports: string) => request<PortResult>("/network/ports", { method: "POST", body: { target, ports } }),
  speed: (download_mb: number, upload_mb: number) =>
    request<SpeedResult>("/network/speedtest", { method: "POST", body: { download_mb, upload_mb } }),
};

/**
 * The first-run setup wizard (`/api/setup`). Every write carries the one-time setup code from the server's log; a
 * wrong one is 403, and once setup is done every write is 409 and `info` says only `{needed: false}`.
 */
export const setupApi = {
  info: () => request<SetupInfo>("/setup"),
  /** The old accounts the new admin can take over (empty on a new install) when the code is right. */
  checkCode: async (code: string) =>
    (await request<{ takeover?: Takeover[] }>("/setup/code", { method: "POST", body: { code } }))?.takeover ?? [],
  checkStep: (code: string, step: string, values: StepValues) =>
    request<StepResult>(`/setup/steps/${encodeURIComponent(step)}`, { method: "POST", body: { code, values } }),
  /** Make the admin, store the basics and the steps, lock the wizard, and sign the admin in. */
  finish: async (body: { code: string; admin: { username: string; password: string; takeover?: number | null }; basics: Basics; steps: Record<string, StepValues | null> }) =>
    (await request<{ user: User }>("/setup", { method: "POST", body })).user,
};
