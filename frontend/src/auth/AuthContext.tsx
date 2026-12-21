import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "@/api/client";
import type { TokenResponse } from "@/api/types";
import { AuthContext } from "./context";

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [ready, setReady] = useState(false);
  const [authenticated, setAuthenticated] = useState(Boolean(api.accessToken));

  useEffect(() => {
    const off = api.onToken((t) => {
      setAuthenticated(Boolean(t));
    });
    // Restore the session from the httpOnly refresh cookie.
    void api.refresh().finally(() => {
      setReady(true);
    });
    return off;
  }, []);

  const login = useCallback(async (email: string, password: string) => {
    const res = await api.post<TokenResponse>("/auth/login", { email, password });
    api.setToken(res.access_token);
  }, []);

  const register = useCallback(async (email: string, password: string) => {
    const res = await api.post<TokenResponse>("/auth/register", { email, password });
    api.setToken(res.access_token);
  }, []);

  const logout = useCallback(async () => {
    try {
      await api.post("/auth/logout");
    } finally {
      api.setToken(null);
      qc.clear();
    }
  }, [qc]);

  const value = useMemo(
    () => ({ ready, authenticated, login, register, logout }),
    [ready, authenticated, login, register, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
