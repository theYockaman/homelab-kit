/**
 * The first-run setup wizard against a fake API: the redirect while setup is needed, the code check, each screen,
 * skipping an optional step, the server's answers (wrong code, finished elsewhere), and sign-up when it's open.
 */

import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../src/main";
import { safeNext } from "../src/pages/SignInPage";

const CODE = "ABCD-EFGH-JKLM";
const ADMIN = { id: 1, username: "ada", role: "admin", active: true, created_at: "2026-01-01T00:00:00Z" };
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const empty = (status: number) => new Response(null, { status });

const INFO = {
  needed: true,
  min_password: 8,
  defaults: { app_name: "Homelab Kit", timezone: "America/Chicago", signup_mode: "invite" },
  signup_modes: ["open", "invite", "off"],
  steps: [
    {
      id: "notifications",
      title: "Notification links",
      description: "Email and push notifications link back to the app.",
      optional: true,
      component: null,
      extra: {},
      fields: [{ name: "public_url", label: "App address", kind: "url", required: true, help: "", placeholder: "", options: [], default: null, secret: false }],
    },
  ],
};

let setupNeeded = true;
let signup = "invite";
let finishStatus = 201;
let laterCodeWrong = false;
let oldAccounts: { id: number; username: string; role: string }[] = [];
let adminProblem: { ok: boolean; message: string; field: string | null } | null = null;
const posted: { path: string; body: Record<string, unknown> }[] = [];

function fakeApi(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const path = String(input).replace(/^\/api/, "").split("?")[0] ?? "";
  const method = init?.method ?? "GET";
  const body = init?.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {};
  if (method !== "GET") posted.push({ path, body });
  const headers = new Headers(init?.headers);
  if (method !== "GET" && headers.get("X-Requested-With") !== "homelab_kit") return Promise.resolve(json({ detail: "no header" }, 403));
  if (path === "/auth/me") return Promise.resolve(json({ detail: "Sign in first" }, 401));
  if (path === "/auth/status") {
    return Promise.resolve(json({ users: !setupNeeded, setup: setupNeeded, app_name: "Homelab Kit", signup, min_password: 8 }));
  }
  if (path === "/auth/signup") return Promise.resolve(json({ user: { ...ADMIN, id: 2, username: body.username, role: "staff" } }, 201));
  if (path === "/setup" && method === "GET") return Promise.resolve(json(setupNeeded ? INFO : { needed: false }));
  if (path === "/setup/code") {
    if (body.code !== CODE) return Promise.resolve(json({ detail: "That setup code is wrong" }, 403));
    return Promise.resolve(oldAccounts.length ? json({ takeover: oldAccounts }) : empty(204));
  }
  if (path.startsWith("/setup/steps/")) {
    if (laterCodeWrong) return Promise.resolve(json({ detail: "That setup code is wrong" }, 403));
    if (path.endsWith("/admin") && adminProblem) return Promise.resolve(json(adminProblem));
    return Promise.resolve(json({ ok: true, message: "", field: null }));
  }
  if (path === "/setup" && method === "POST") {
    if (finishStatus === 409) {
      setupNeeded = false; // someone else finished it
      return Promise.resolve(json({ detail: "Setup is already done: sign in instead" }, 409));
    }
    setupNeeded = false;
    return Promise.resolve(json({ user: { ...ADMIN, username: (body.admin as { username: string }).username } }, 201));
  }
  if (path === "/hosts") return Promise.resolve(json([]));
  return Promise.resolve(json({ detail: "Not found" }, 404));
}

beforeEach(() => {
  setupNeeded = true;
  signup = "invite";
  finishStatus = 201;
  laterCodeWrong = false;
  adminProblem = null;
  oldAccounts = [];
  posted.length = 0;
  vi.stubGlobal("fetch", vi.fn(fakeApi));
  window.history.pushState({}, "", "/");
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const type = (label: RegExp, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const next = () => fireEvent.click(screen.getByRole("button", { name: /Continue|Finish setup/ }));

async function throughWelcome() {
  render(<App />);
  expect(await screen.findByRole("heading", { name: "Welcome to Homelab Kit" })).toBeTruthy();
  type(/Setup code/, CODE);
  next();
  expect(await screen.findByRole("heading", { name: "Create the admin account" })).toBeTruthy();
}

async function throughAdmin() {
  type(/Username/, "ada");
  type(/^Password(?! again)/, "correct horse battery");
  type(/Password again/, "correct horse battery");
  next();
  expect(await screen.findByRole("heading", { name: "App basics" })).toBeTruthy();
}

describe("the setup wizard", () => {
  it("is where every page goes while setup is needed", async () => {
    window.history.pushState({}, "", "/hosts/1");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Welcome to Homelab Kit" })).toBeTruthy();
    expect(window.location.pathname).toBe("/setup");
  });

  it("stays on Welcome when the code is wrong", async () => {
    render(<App />);
    await screen.findByRole("heading", { name: "Welcome to Homelab Kit" });
    type(/Setup code/, "WRONG-CODE-HERE");
    next();
    expect(await screen.findByText(/That setup code is wrong/)).toBeTruthy();
    expect(screen.queryByRole("heading", { name: "Create the admin account" })).toBeNull();
  });

  it("makes the admin with the basics, sends a skipped step as null, and signs in", async () => {
    await throughWelcome();
    await throughAdmin();
    type(/App name/, "  Our Lab  ");
    next();
    expect(await screen.findByRole("heading", { name: "Notification links" })).toBeTruthy();
    fireEvent.click(screen.getByLabelText(/Skip this for now/));
    next();
    expect(await screen.findByRole("heading", { name: "Our Lab is ready" })).toBeTruthy();
    await new Promise((settle) => setTimeout(settle, 50)); // the new name and status must not move it on by itself
    expect(screen.getByRole("heading", { name: "Our Lab is ready" })).toBeTruthy();
    expect(window.location.pathname).toBe("/setup");
    const finish = posted.find((p) => p.path === "/setup")?.body;
    expect(finish).toMatchObject({
      code: CODE,
      admin: { username: "ada", password: "correct horse battery" },
      basics: { app_name: "Our Lab", signup_mode: "invite" },
      steps: { notifications: null },
    });
    fireEvent.click(screen.getByRole("button", { name: "Open Our Lab" }));
    await waitFor(() => expect(window.location.pathname).toBe("/"));
  });

  it("won't go on until the passwords match and are long enough", async () => {
    await throughWelcome();
    type(/Username/, "ada");
    type(/^Password(?! again)/, "short");
    type(/Password again/, "short");
    next();
    expect(await screen.findByText(/Use at least 8 characters/)).toBeTruthy();
    type(/^Password(?! again)/, "correct horse battery");
    type(/Password again/, "correct horse batteries");
    next();
    expect(await screen.findByText(/don't match/)).toBeTruthy();
    expect(posted.some((p) => p.path === "/setup/steps/admin")).toBe(false);
  });

  it("shows the server's problem next to the field", async () => {
    adminProblem = { ok: false, message: "That username is taken", field: "username" };
    await throughWelcome();
    type(/Username/, "ada");
    type(/^Password(?! again)/, "correct horse battery");
    type(/Password again/, "correct horse battery");
    next();
    expect(await screen.findByText("That username is taken")).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Create the admin account" })).toBeTruthy();
  });

  it("goes back to Welcome when the code stops working", async () => {
    await throughWelcome();
    laterCodeWrong = true;
    type(/Username/, "ada");
    type(/^Password(?! again)/, "correct horse battery");
    type(/Password again/, "correct horse battery");
    next();
    expect(await screen.findByRole("heading", { name: "Welcome to Homelab Kit" })).toBeTruthy();
    expect(screen.getByText(/Enter it again/)).toBeTruthy();
  });

  it("goes to sign-in when setup was finished somewhere else", async () => {
    finishStatus = 409;
    await throughWelcome();
    await throughAdmin();
    next();
    await screen.findByRole("heading", { name: "Notification links" });
    fireEvent.click(screen.getByLabelText(/Skip this for now/));
    next();
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
  });

  it("sends a finished install from /setup to sign-in", async () => {
    setupNeeded = false;
    window.history.pushState({}, "", "/setup");
    render(<App />);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
  });
});

describe("taking over after `setup reset --keep-data`", () => {
  it("offers the old admin, fills in its name, and sends its id", async () => {
    oldAccounts = [{ id: 7, username: "ada", role: "admin" }];
    await throughWelcome();
    expect(screen.getByText("Existing data found")).toBeTruthy();
    expect((screen.getByLabelText(/Take over ada/) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText(/Username/) as HTMLInputElement).value).toBe("ada");
    type(/^Password(?! again)/, "correct horse battery");
    type(/Password again/, "correct horse battery");
    next();
    await screen.findByRole("heading", { name: "App basics" });
    expect(posted.find((p) => p.path === "/setup/steps/admin")?.body).toMatchObject({ values: { username: "ada", takeover: 7 } });
    next();
    await screen.findByRole("heading", { name: "Notification links" });
    fireEvent.click(screen.getByLabelText(/Skip this for now/));
    next();
    expect(await screen.findByText(/You took over ada's account/)).toBeTruthy();
    expect(posted.find((p) => p.path === "/setup")?.body).toMatchObject({ admin: { username: "ada", takeover: 7 } });
  });

  it("can start fresh instead, and then the name is yours to choose", async () => {
    oldAccounts = [{ id: 7, username: "ada", role: "admin" }];
    await throughWelcome();
    fireEvent.click(screen.getByLabelText(/Start fresh/));
    expect((screen.getByLabelText(/Username/) as HTMLInputElement).value).toBe("");
    await throughAdmin();
    expect(posted.find((p) => p.path === "/setup/steps/admin")?.body).toMatchObject({ values: { takeover: null } });
  });

  it("asks nothing about old data on a new install", async () => {
    await throughWelcome();
    expect(screen.queryByText("Existing data found")).toBeNull();
  });
});

describe("sign-up", () => {
  it("is offered only when setup opened it", async () => {
    setupNeeded = false;
    window.history.pushState({}, "", "/sign-in");
    render(<App />);
    await screen.findByRole("heading", { name: "Sign in" });
    expect(screen.queryByRole("button", { name: "Create an account" })).toBeNull();
  });

  it("makes your own account when it's open", async () => {
    setupNeeded = false;
    signup = "open";
    window.history.pushState({}, "", "/sign-in");
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Create an account" }));
    type(/Username/, "bea");
    type(/^Password(?! again)/, "another long password");
    type(/Password again/, "another long password");
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(posted.find((p) => p.path === "/auth/signup")?.body).toMatchObject({ username: "bea" }));
  });

  it("never returns to the wizard after signing in", () => {
    expect(safeNext("/setup")).toBe("/");
  });
});
