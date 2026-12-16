/**
 * Who is signed in. Every page needs a sign-in; admins can change things, members can look.
 */

import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { authApi, onSignedOut, type User } from "./api";

interface Session {
  /** Undefined while the first check runs; null when nobody is signed in. */
  user: User | null | undefined;
  isAdmin: boolean;
  signIn: (username: string, password: string) => Promise<User>;
  signOut: () => Promise<void>;
}

const SessionContext = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null | undefined>(undefined);

  useEffect(() => {
    authApi
      .me()
      .then(setUser)
      .catch(() => setUser(null));
    return onSignedOut(() => setUser(null));
  }, []);

  const signIn = useCallback(async (username: string, password: string) => {
    const signedIn = await authApi.login(username, password);
    setUser(signedIn);
    return signedIn;
  }, []);

  const signOut = useCallback(async () => {
    await authApi.logout().catch(() => undefined);
    setUser(null);
  }, []);

  const value = useMemo(() => ({ user, isAdmin: user?.role === "admin", signIn, signOut }), [user, signIn, signOut]);
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession needs a SessionProvider");
  return session;
}
