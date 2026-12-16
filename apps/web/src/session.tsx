/**
 * Who is signed in, and whether the app still needs its first-run setup. Every page needs a sign-in; admins can
 * change things, members can look. Until setup is done, every page goes to the setup wizard.
 */

import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { type AuthStatus, authApi, MIN_PASSWORD, onSignedOut, type User } from "./api";

interface Session {
  /** Undefined while the first check runs; null when nobody is signed in. */
  user: User | null | undefined;
  isAdmin: boolean;
  /** What the sign-in page needs (setup still needed, the app's name, sign-up); undefined while it loads. */
  status: AuthStatus | undefined;
  signIn: (username: string, password: string) => Promise<User>;
  signUp: (username: string, password: string) => Promise<User>;
  signOut: () => Promise<void>;
  /** The setup wizard finished and signed this admin in. */
  setupDone: (admin: User, appName: string) => void;
  /** Read the status again (setup was finished somewhere else). */
  reloadStatus: () => Promise<void>;
}

const SessionContext = createContext<Session | null>(null);

/** If the status can't be read, assume setup is done: the sign-in page still works, and the wizard says so. */
const UNKNOWN: AuthStatus = { users: true, setup: false, app_name: "Homelab Kit", signup: "invite", min_password: MIN_PASSWORD };

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [status, setStatus] = useState<AuthStatus | undefined>(undefined);

  useEffect(() => {
    authApi
      .me()
      .then(setUser)
      .catch(() => setUser(null));
    authApi
      .status()
      .then(setStatus)
      .catch(() => setStatus(UNKNOWN));
    return onSignedOut(() => setUser(null));
  }, []);

  const signIn = useCallback(async (username: string, password: string) => {
    const signedIn = await authApi.login(username, password);
    setUser(signedIn);
    return signedIn;
  }, []);

  const signUp = useCallback(async (username: string, password: string) => {
    const made = await authApi.signup(username, password);
    setUser(made);
    return made;
  }, []);

  const signOut = useCallback(async () => {
    await authApi.logout().catch(() => undefined);
    setUser(null);
  }, []);

  const setupDone = useCallback((admin: User, appName: string) => {
    setStatus((old) => ({ ...(old ?? UNKNOWN), users: true, setup: false, app_name: appName }));
    setUser(admin);
  }, []);

  const reloadStatus = useCallback(async () => {
    setStatus(await authApi.status().catch(() => UNKNOWN));
  }, []);

  const value = useMemo(
    () => ({ user, isAdmin: user?.role === "admin", status, signIn, signUp, signOut, setupDone, reloadStatus }),
    [user, status, signIn, signUp, signOut, setupDone, reloadStatus],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession needs a SessionProvider");
  return session;
}
