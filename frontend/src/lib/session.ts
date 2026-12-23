import { createAuthClient } from "@neon/auth";

/** Signing in with Neon Auth. App loads this file only when the API says sign-in is set up. */
export interface Session {
  current: () => Promise<string | null>;
  signIn: (email: string, password: string) => Promise<string>;
  signUp: (email: string, password: string) => Promise<string>;
  signOut: () => Promise<void>;
  /** A short-lived token for our own API, or null when signed out. */
  token: () => Promise<string | null>;
}

interface Reply<T> {
  data: T | null;
  error: { message?: string } | null;
}

function need<T>({ data, error }: Reply<T>, fallback: string): T {
  if (error || !data) throw new Error(error?.message || fallback);
  return data;
}

const expiryMs = (jwt: string): number => {
  const body = jwt.split(".")[1]!.replace(/-/g, "+").replace(/_/g, "/");
  return (JSON.parse(atob(body)) as { exp: number }).exp * 1000;
};

export function openSession(url: string): Session {
  const auth = createAuthClient(url);
  let kept: { jwt: string; until: number } | null = null;
  return {
    current: async () => (await auth.getSession()).data?.user?.email ?? null,
    signIn: async (email, password) => {
      kept = null;
      return need(await auth.signIn.email({ email, password }), "That didn't work. Try again.").user.email;
    },
    signUp: async (email, password) => {
      kept = null;
      const name = email.split("@")[0] || email;
      return need(await auth.signUp.email({ email, password, name }), "That didn't work. Try again.").user.email;
    },
    signOut: async () => {
      kept = null;
      const { error } = await auth.signOut();
      if (error) throw new Error(error.message || "You are still signed in. Try again.");
    },
    token: async () => {
      if (kept && kept.until > Date.now()) return kept.jwt;
      const jwt = (await auth.token()).data?.token;
      if (!jwt) return null;
      kept = { jwt, until: expiryMs(jwt) - 60_000 };
      return jwt;
    },
  };
}
