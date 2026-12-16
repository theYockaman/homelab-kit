/**
 * The desktop app's decisions, with no Electron import so they can be unit-tested:
 * which address to open, which links stay in the window, and the page shown when the
 * API is not running.
 */

/** Where the app opens: `HOMELAB_KIT_URL`, else the local API, which serves the built web UI at `/`. */
export function appUrl(env: Record<string, string | undefined> = process.env): URL {
  const raw = env.HOMELAB_KIT_URL?.trim() || "http://127.0.0.1:8150";
  const url = new URL(raw);
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error(`HOMELAB_KIT_URL must be an http(s) address, not ${raw}`);
  }
  return url;
}

/** Whether a navigation stays in the window (same origin as the app); anything else opens in the browser. */
export function isInternal(target: string, app: URL): boolean {
  try {
    return new URL(target).origin === app.origin;
  } catch {
    return false;
  }
}

/** Whether a link may be handed to the system browser: only http(s) and mailto, never file: or custom schemes. */
export function isSafeExternal(target: string): boolean {
  try {
    return ["http:", "https:", "mailto:"].includes(new URL(target).protocol);
  } catch {
    return false;
  }
}

const escapeHtml = (text: string): string =>
  text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c] ?? c);

/** The page shown when the API does not answer, as a `data:` URL. Retry reloads the app address. */
export function offlinePage(app: URL, reason: string): string {
  const html = `<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Homelab Kit · not connected</title>
<meta name="color-scheme" content="light dark">
<style>body{font:16px/1.5 system-ui,sans-serif;max-width:36rem;margin:4rem auto;padding:0 1rem}
code{background:#8882;padding:.1rem .3rem;border-radius:4px}a{color:#505ef0}</style></head><body>
<h1>Homelab Kit is not running</h1>
<p>Nothing answered at <code>${escapeHtml(app.href)}</code> (${escapeHtml(reason)}).</p>
<p>Start the API from the repository root, after building the web UI once:</p>
<p><code>npm --prefix apps/web run build</code><br><code>uv run homelab-kit-api</code></p>
<p><a href="${escapeHtml(app.href)}">Try again</a></p></body></html>`;
  return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;
}
