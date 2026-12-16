/**
 * The whole app against a fake API: signing in, the host list, and starting a dry run.
 */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/main";
import { safeNext } from "../src/pages/SignInPage";
import { ago, kb, uptime, withoutBlanks } from "../src/lib/format";

const HOST = {
  id: 1,
  name: "nas",
  address: "192.168.1.20",
  port: 22,
  username: "pi",
  auth: "app-key",
  key_path: null,
  notes: "",
  created_at: "2026-12-01T00:00:00Z",
  has_password: false,
  has_sudo_password: false,
  trusted: true,
  fingerprint: "SHA256:abc",
  checked_at: new Date().toISOString(),
  check: { ok: true, os_name: "Ubuntu 24.04 LTS", arch: "amd64", uptime_seconds: 7200, load: 0.1, disk_used_pct: 40, supported: true },
};

const PYTHON = {
  id: "python",
  title: "Python",
  group: "System",
  summary: "Python 3 with pip and venv.",
  notes: "",
  ports: [],
  actions: [{ id: "install", title: "Install", params: { type: "object", properties: {} }, changes: true, can_delete_data: false }],
};

const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

let signedIn = false;
const posted: { path: string; body: unknown }[] = [];

function fakeApi(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const path = String(input).replace(/^\/api/, "").split("?")[0] ?? "";
  const method = init?.method ?? "GET";
  if (method !== "GET") posted.push({ path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
  if (path === "/auth/me") return Promise.resolve(signedIn ? json({ id: 1, username: "ada", role: "admin", active: true, created_at: "2026-01-01T00:00:00Z" }) : json({ detail: "Sign in first" }, 401));
  if (path === "/auth/status") return Promise.resolve(json({ users: true, setup: false, app_name: "Homelab Kit", signup: "invite", min_password: 12 }));
  if (path === "/auth/login") {
    signedIn = true;
    return Promise.resolve(json({ user: { id: 1, username: "ada", role: "admin", active: true, created_at: "2026-01-01T00:00:00Z" } }));
  }
  if (path === "/hosts") return Promise.resolve(json([HOST]));
  if (path === "/hosts/1") return Promise.resolve(json(HOST));
  if (path === "/tasks") return Promise.resolve(json([PYTHON]));
  if (path === "/runs" && method === "POST") return Promise.resolve(json({ id: 7, status: "queued" }, 201));
  if (path === "/runs") return Promise.resolve(json([]));
  if (path === "/runs/7") return Promise.resolve(json({ id: 7, host_id: 1, host_name: "nas", task_id: "python", action: "install", params: {}, dry_run: true, delete_data: false, status: "succeeded", summary: "1 to change", error: null, created_by: "ada", created_at: new Date().toISOString(), started_at: null, finished_at: null }));
  if (path === "/runs/7/log") return Promise.resolve(json([]));
  return Promise.resolve(json({ detail: "Not found" }, 404));
}

beforeEach(() => {
  signedIn = false;
  posted.length = 0;
  vi.stubGlobal("fetch", vi.fn(fakeApi));
  window.history.pushState({}, "", "/");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("the app", () => {
  it("sends you to sign in, then shows your hosts", async () => {
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    fireEvent.change(screen.getByLabelText(/Username/), { target: { value: "ada" } });
    fireEvent.change(screen.getByLabelText(/^Password/), { target: { value: "pw" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Ubuntu 24.04 LTS")).toBeTruthy();
    expect(screen.getByText("Online")).toBeTruthy();
  });

  it("starts a dry run by default", async () => {
    signedIn = true;
    window.history.pushState({}, "", "/hosts/1");
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Install" }));
    fireEvent.click(await screen.findByRole("button", { name: "Dry run" }));
    await waitFor(() => expect(posted.find((p) => p.path === "/runs")).toBeTruthy());
    const run = posted.find((p) => p.path === "/runs")?.body as Record<string, unknown>;
    expect(run).toMatchObject({ host_id: 1, task_id: "python", action: "install", dry_run: true, delete_data: false });
    expect(await screen.findByText(/Dry run finished/)).toBeTruthy();
  });
});

describe("helpers", () => {
  it("formats", () => {
    expect(uptime(90061)).toBe("1d 1h");
    expect(kb(2048)).toBe("2.0 MB");
    expect(ago(new Date().toISOString())).toBe("just now");
    expect(withoutBlanks({ a: "", b: "x", c: [{ d: "" }] })).toEqual({ b: "x", c: [{}] });
  });

  it("only follows links inside the app after signing in", () => {
    expect(safeNext("/hosts/1")).toBe("/hosts/1");
    expect(safeNext("//evil.example")).toBe("/");
    expect(safeNext("https://evil.example")).toBe("/");
    expect(safeNext(null)).toBe("/");
  });
});
