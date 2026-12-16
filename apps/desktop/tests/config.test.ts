import { describe, expect, it } from "vitest";
import { appUrl, isInternal, isSafeExternal, offlinePage } from "../src/config.js";

describe("appUrl", () => {
  it("defaults to the local API and honours HOMELAB_KIT_URL", () => {
    expect(appUrl({}).href).toBe("http://127.0.0.1:8150/");
    expect(appUrl({ HOMELAB_KIT_URL: " https://homelab-kit.example.com " }).href).toBe("https://homelab-kit.example.com/");
  });

  it("refuses non-http addresses", () => {
    expect(() => appUrl({ HOMELAB_KIT_URL: "file:///etc/passwd" })).toThrow(/http\(s\)/);
  });
});

describe("navigation rules", () => {
  const app = new URL("http://127.0.0.1:8150/");

  it("keeps same-origin links in the window", () => {
    expect(isInternal("http://127.0.0.1:8150/#/notes", app)).toBe(true);
    expect(isInternal("http://127.0.0.1:8098/", app)).toBe(false);
    expect(isInternal("https://example.com/", app)).toBe(false);
    expect(isInternal("not a url", app)).toBe(false);
  });

  it("only hands web and mail links to the system browser", () => {
    expect(isSafeExternal("https://example.com")).toBe(true);
    expect(isSafeExternal("mailto:a@example.com")).toBe(true);
    expect(isSafeExternal("file:///Applications/Calculator.app")).toBe(false);
    expect(isSafeExternal("javascript:alert(1)")).toBe(false);
  });
});

describe("offlinePage", () => {
  it("names the address and escapes the reason", () => {
    const html = decodeURIComponent(offlinePage(new URL("http://127.0.0.1:8150/"), "<b>refused</b>"));
    expect(html).toContain("http://127.0.0.1:8150/");
    expect(html).toContain("&lt;b&gt;refused&lt;/b&gt;");
    expect(html).not.toContain("<b>refused</b>");
  });
});
