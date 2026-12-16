/**
 * Electron main process: one window on the web UI that `homelab-kit-api` serves, so the page
 * and the API share one origin (no CORS, same sign-in cookie as a browser).
 *
 * Locked down like a browser tab: no Node in the page, sandboxed, context isolation on,
 * permission requests (camera, notifications, ...) refused, and any link off the app's
 * origin opened in the system browser instead of the window. If the API does not answer,
 * the window shows how to start it, with a Try again link.
 *
 * `HOMELAB_KIT_DESKTOP_SMOKE=1` prints what loaded and quits (used by `npm run smoke`).
 */

import { BrowserWindow, app, session, shell } from "electron";
import { appUrl, isInternal, isSafeExternal, offlinePage } from "./config.js";

const target = appUrl();
const smoke = process.env.HOMELAB_KIT_DESKTOP_SMOKE === "1";

function createWindow(): BrowserWindow {
  const win = new BrowserWindow({
    width: 1100,
    height: 760,
    minWidth: 360,
    minHeight: 480,
    title: "Homelab Kit",
    show: !smoke,
    webPreferences: { contextIsolation: true, sandbox: true, nodeIntegration: false },
  });

  // Links that would open a new window, and navigations off the app, go to the system browser.
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (isSafeExternal(url)) void shell.openExternal(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, url) => {
    if (isInternal(url, target) || url.startsWith("data:text/html")) return;
    event.preventDefault();
    if (isSafeExternal(url)) void shell.openExternal(url);
  });

  win.webContents.on("did-fail-load", (_event, code, description, url, isMainFrame) => {
    if (!isMainFrame || code === -3) return; // -3: aborted by a newer navigation
    if (smoke) {
      console.error(`smoke: failed ${url}: ${description}`);
      app.exit(1);
      return;
    }
    win.loadURL(offlinePage(target, description)).catch(() => undefined);
  });

  if (smoke) {
    win.webContents.once("did-finish-load", () => {
      console.log(`smoke: loaded ${win.webContents.getURL()} title=${JSON.stringify(win.webContents.getTitle())}`);
      app.quit();
    });
  }

  // A failed load also rejects this promise; did-fail-load above already handled it.
  win.loadURL(target.href).catch(() => undefined);
  return win;
}

app.whenReady().then(() => {
  session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  createWindow();
  // macOS: clicking the Dock icon with no windows open opens one again.
  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin" || smoke) app.quit();
});
