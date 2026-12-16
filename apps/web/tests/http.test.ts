import { describe, expect, it, vi } from "vitest";
import { ApiError, errorMessage, onSignedOut, query, request } from "../src/api/http";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("request", () => {
  it("sends the CSRF header and parses JSON", async () => {
    const fetcher = vi.fn(async () => json(200, { ok: true }));
    await expect(request("/catalog/home", {}, fetcher)).resolves.toEqual({ ok: true });
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/catalog/home");
    expect((init.headers as Record<string, string>)["X-Requested-With"]).toBe("homelab_kit");
  });

  it("sends a JSON body", async () => {
    const fetcher = vi.fn(async () => json(201, {}));
    await request("/library/favorites", { method: "POST", body: { id: 1 } }, fetcher);
    const init = (fetcher.mock.calls[0] as unknown as [string, RequestInit])[1];
    expect(init.method).toBe("POST");
    expect(init.body).toBe('{"id":1}');
  });

  it("turns FastAPI's detail into the error message", async () => {
    const fetcher = vi.fn(async () => json(422, { detail: "You already have a list called that" }));
    await expect(request("/library/watchlists", { method: "POST", body: {} }, fetcher)).rejects.toThrow(
      new ApiError(422, "You already have a list called that"),
    );
  });

  it("tells listeners when a session ends, but not on a failed sign-in", async () => {
    const listener = vi.fn();
    const off = onSignedOut(listener);
    await expect(request("/auth/login", {}, async () => json(401, { detail: "no" }))).rejects.toBeInstanceOf(ApiError);
    expect(listener).not.toHaveBeenCalled();
    await expect(request("/library/favorites", {}, async () => json(401, { detail: "no" }))).rejects.toBeInstanceOf(ApiError);
    expect(listener).toHaveBeenCalledOnce();
    off();
  });

  it("says plainly when the server can't be reached", async () => {
    await expect(request("/catalog/home", {}, async () => Promise.reject(new TypeError("fetch failed")))).rejects.toThrow(/Can't reach/);
  });

  it("returns undefined for 204", async () => {
    await expect(request("/auth/logout", {}, async () => new Response(null, { status: 204 }))).resolves.toBeUndefined();
  });
});

describe("errorMessage", () => {
  it("joins validation errors", async () => {
    expect(await errorMessage(json(422, { detail: [{ msg: "too short" }, { msg: "too long" }] }))).toBe("too short; too long");
  });

  it("falls back to a plain message", async () => {
    expect(await errorMessage(new Response("oops", { status: 500 }))).toMatch(/server/);
    expect(await errorMessage(new Response("oops", { status: 418 }))).toBe("Request failed (418)");
  });
});

describe("query", () => {
  it("keeps only values that are set", () => {
    expect(query({ genre: "drama", year: null, sort: undefined, page: 2, q: "" })).toBe("?genre=drama&page=2");
    expect(query({})).toBe("");
  });
});
