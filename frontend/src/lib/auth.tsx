import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

export type AuthMode = "anonymous" | "session_token" | "bearer_token";

export interface AuthState {
  mode: AuthMode;
  sessionToken: string;
  bearerToken: string;
  bearerSubject: string;
  bearerRole: string;
  bearerExpiresAt: string;
  operatorApiKey: string;
}

const AUTH_STORAGE_KEY = "rp.auth_session";

const DEFAULT_AUTH_STATE: AuthState = {
  mode: "anonymous",
  sessionToken: "",
  bearerToken: "",
  bearerSubject: "",
  bearerRole: "",
  bearerExpiresAt: "",
  operatorApiKey: "",
};

function readStoredAuthState(): AuthState {
  try {
    const raw = window.sessionStorage.getItem(AUTH_STORAGE_KEY);
    if (!raw) {
      return DEFAULT_AUTH_STATE;
    }
    const parsed = JSON.parse(raw) as Partial<AuthState>;
    return {
      mode:
        parsed.mode === "session_token" || parsed.mode === "bearer_token"
          ? parsed.mode
          : "anonymous",
      sessionToken: typeof parsed.sessionToken === "string" ? parsed.sessionToken : "",
      bearerToken: typeof parsed.bearerToken === "string" ? parsed.bearerToken : "",
      bearerSubject: typeof parsed.bearerSubject === "string" ? parsed.bearerSubject : "",
      bearerRole: typeof parsed.bearerRole === "string" ? parsed.bearerRole : "",
      bearerExpiresAt: typeof parsed.bearerExpiresAt === "string" ? parsed.bearerExpiresAt : "",
      operatorApiKey: typeof parsed.operatorApiKey === "string" ? parsed.operatorApiKey : "",
    };
  } catch {
    return DEFAULT_AUTH_STATE;
  }
}

export interface AuthContextValue {
  auth: AuthState;
  setSessionToken: (token: string) => void;
  setSignedBearerToken: (params: {
    token: string;
    subject: string;
    role: string;
    expiresAt: string;
  }) => void;
  setOperatorApiKey: (apiKey: string) => void;
  clearSessionAuth: () => void;
  getAuthHeaders: () => Record<string, string>;
  getDiagnosticsHeaders: () => Record<string, string>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [auth, setAuth] = useState<AuthState>(() => readStoredAuthState());

  const persist = useCallback((next: AuthState) => {
    setAuth(next);
    try {
      window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(next));
    } catch {
      // Ignore storage errors
    }
  }, []);

  const setSessionToken = useCallback(
    (token: string) => {
      const cleaned = token.trim();
      persist({
        ...auth,
        mode: cleaned ? "session_token" : "anonymous",
        sessionToken: cleaned,
      });
    },
    [auth, persist],
  );

  const setSignedBearerToken = useCallback(
    ({
      token,
      subject,
      role,
      expiresAt,
    }: {
      token: string;
      subject: string;
      role: string;
      expiresAt: string;
    }) => {
      persist({
        ...auth,
        mode: "bearer_token",
        bearerToken: token.trim(),
        bearerSubject: subject,
        bearerRole: role,
        bearerExpiresAt: expiresAt,
      });
    },
    [auth, persist],
  );

  const setOperatorApiKey = useCallback(
    (apiKey: string) => {
      persist({
        ...auth,
        operatorApiKey: apiKey.trim(),
      });
    },
    [auth, persist],
  );

  const clearSessionAuth = useCallback(() => {
    persist(DEFAULT_AUTH_STATE);
  }, [persist]);

  const getAuthHeaders = useCallback((): Record<string, string> => {
    if (auth.mode === "bearer_token" && auth.bearerToken) {
      return { Authorization: `Bearer ${auth.bearerToken}` };
    }
    if (auth.mode === "session_token" && auth.sessionToken) {
      return { "X-Session-Token": auth.sessionToken };
    }
    return {};
  }, [auth]);

  const getDiagnosticsHeaders = useCallback((): Record<string, string> => {
    if (auth.operatorApiKey) {
      return { "X-API-Key": auth.operatorApiKey };
    }
    if (auth.mode === "bearer_token" && auth.bearerToken && auth.bearerRole === "operator") {
      return { Authorization: `Bearer ${auth.bearerToken}` };
    }
    return {};
  }, [auth]);

  const value = useMemo<AuthContextValue>(
    () => ({
      auth,
      setSessionToken,
      setSignedBearerToken,
      setOperatorApiKey,
      clearSessionAuth,
      getAuthHeaders,
      getDiagnosticsHeaders,
    }),
    [
      auth,
      setSessionToken,
      setSignedBearerToken,
      setOperatorApiKey,
      clearSessionAuth,
      getAuthHeaders,
      getDiagnosticsHeaders,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider.");
  }
  return ctx;
}
