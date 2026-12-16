/**
 * The frame around every page: the top bar (brand, sections, theme, account) and, on phones, a bottom bar with the
 * same sections. Until the first-run setup is done every page goes to the setup wizard; after that, anyone not signed
 * in is sent to the sign-in page.
 */

import type { ReactNode } from "react";
import { Navigate, useLocation, useNavigate } from "react-router-dom";
import { Avatar, BottomNav, IconButton, Menu, Navbar, Spinner, useTheme } from "@theyockaman/ui";
import { useSession } from "../session";

const SECTIONS = [
  { label: "Hosts", href: "/", icon: "server" as const },
  { label: "Tasks", href: "/tasks", icon: "package" as const },
  { label: "Runs", href: "/runs", icon: "list-checks" as const },
  { label: "Network", href: "/network", icon: "wifi" as const },
];

function isActive(href: string, path: string): boolean {
  if (href === "/") return path === "/" || path.startsWith("/hosts");
  return path === href || path.startsWith(`${href}/`);
}

function ThemeButton() {
  const { resolvedMode, setMode } = useTheme();
  const dark = resolvedMode === "dark";
  return (
    <IconButton
      icon={dark ? "sun" : "moon"}
      label={dark ? "Use light theme" : "Use dark theme"}
      variant="ghost"
      onClick={() => setMode(dark ? "light" : "dark")}
    />
  );
}

function Account() {
  const { user, isAdmin, signOut } = useSession();
  const navigate = useNavigate();
  if (!user) return null;
  return (
    <Menu
      trigger={
        <button type="button" className="account-button" aria-label={`Account: ${user.username}`}>
          <Avatar name={user.username} size="sm" />
        </button>
      }
      items={[
        { label: user.username, description: isAdmin ? "Admin" : "Member (read-only)", disabled: true },
        { type: "separator" },
        { label: "Settings", icon: "settings", onSelect: () => navigate("/settings") },
        ...(isAdmin ? [{ label: "People", icon: "users" as const, onSelect: () => navigate("/people") }] : []),
        { type: "separator" },
        {
          label: "Sign out",
          icon: "log-out",
          onSelect: () => {
            void signOut().then(() => navigate("/sign-in"));
          },
        },
      ]}
    />
  );
}

export function Shell({ children }: { children: ReactNode }) {
  const { pathname, search } = useLocation();
  const { user, status } = useSession();
  const signingIn = pathname === "/sign-in";
  const settingUp = pathname === "/setup";

  if (user === undefined || status === undefined) {
    return (
      <div className="loading-screen">
        <Spinner size="lg" label="Loading" />
      </div>
    );
  }
  if (status.setup && !settingUp) return <Navigate to="/setup" replace />;
  if (!user && !signingIn && !settingUp) {
    return <Navigate to={`/sign-in?next=${encodeURIComponent(pathname + search)}`} replace />;
  }

  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <Navbar
        sticky
        blur
        collapsible={false}
        className="topbar"
        brand={
          <span className="brand">
            <span className="brand-mark" aria-hidden>
              ▤
            </span>
            {status.app_name}
          </span>
        }
        items={user ? SECTIONS.map((s) => ({ label: s.label, href: s.href, active: isActive(s.href, pathname) })) : []}
        actions={
          <>
            <ThemeButton />
            <Account />
          </>
        }
      />
      <main id="main" className="page">
        {children}
      </main>
      {user && (
        <div className="bottom-nav">
          <BottomNav items={SECTIONS.map((s) => ({ label: s.label, href: s.href, icon: s.icon, active: isActive(s.href, pathname) }))} />
        </div>
      )}
    </div>
  );
}
