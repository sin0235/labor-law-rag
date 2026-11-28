'use client';

import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import {
  type AuthMeResponse,
  type AuthUser,
  fetchAuthMe,
  logoutSession
} from '@/lib/admin-api';

interface LexiAuthContextValue {
  loading: boolean;
  authenticated: boolean;
  isAdmin: boolean;
  user: AuthUser | null;
  csrfToken: string | null;
  authEnabled: boolean;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
}

const LexiAuthContext = createContext<LexiAuthContextValue>({
  loading: true,
  authenticated: false,
  isAdmin: false,
  user: null,
  csrfToken: null,
  authEnabled: true,
  refresh: async () => {},
  logout: async () => {}
});

export function LexiAuthProvider({ children }: { children: React.ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [state, setState] = useState<AuthMeResponse | null>(null);

  const refresh = useCallback(async () => {
    try {
      const data = await fetchAuthMe();
      setState(data);
    } catch {
      setState(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const logout = useCallback(async () => {
    try {
      await logoutSession(state?.csrf_token);
    } finally {
      window.location.href = '/#chat';
    }
  }, [state?.csrf_token]);

  const value = useMemo<LexiAuthContextValue>(
    () => ({
      loading,
      authenticated: Boolean(state?.authenticated && state?.user),
      isAdmin: state?.user?.role === 'admin',
      user: state?.user ?? null,
      csrfToken: state?.csrf_token ?? null,
      authEnabled: state?.auth_enabled ?? true,
      refresh,
      logout
    }),
    [loading, state, refresh, logout]
  );

  return <LexiAuthContext.Provider value={value}>{children}</LexiAuthContext.Provider>;
}

export function useLexiAuth(): LexiAuthContextValue {
  return useContext(LexiAuthContext);
}
