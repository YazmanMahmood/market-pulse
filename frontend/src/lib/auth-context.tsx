"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { auth, type User } from "@/lib/api";

interface AuthState {
  user: User | null;
  /** True until the initial session restore settles. */
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string, fullName?: string) => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    // The access token lives in memory only, so a reload starts with none.
    // The httpOnly refresh cookie is what restores the session.
    void auth.restore().then((restored) => {
      if (!cancelled) {
        setUser(restored);
        setLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const { user: signedIn } = await auth.login(email, password);
    setUser(signedIn);
  }, []);

  const signup = useCallback(async (email: string, password: string, fullName?: string) => {
    const { user: created } = await auth.signup(email, password, fullName);
    setUser(created);
  }, []);

  const logout = useCallback(async () => {
    await auth.logout();
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, loading, login, signup, logout }),
    [user, loading, login, signup, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside an AuthProvider");
  }
  return context;
}
