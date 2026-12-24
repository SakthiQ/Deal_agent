import { createAuthClient } from "@neon/auth";

/** "verify": the account exists, but its email must be confirmed with the code Neon sent. */
export type Entry = "in" | "verify";

/** Signing in with Neon Auth. App loads this file only when the API says sign-in is set up. */
export interface Session {
  current: () => Promise<string | null>;
  signIn: (email: string, password: string) => Promise<Entry>;
  signUp: (email: string, password: string) => Promise<Entry>;
  /** Confirms the email. True when that also signed the person in. */
  confirm: (email: string, code: string) => Promise<boolean>;
  sendCode: (email: string) => Promise<void>;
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
      try {
        need(await auth.signIn.email({ email, password }), "That didn't work. Try again.");
        return "in";
      } catch (e) {
        // Neon's client throws its own name for Better Auth's EMAIL_NOT_VERIFIED.
        if ((e as { code?: string }).code === "email_not_confirmed") return "verify";
        throw e;
      }
    },
    signUp: async (email, password) => {
      kept = null;
      const name = email.split("@")[0] || email;
      const made = need(await auth.signUp.email({ email, password, name }), "That didn't work. Try again.");
      return made.token ? "in" : "verify"; // no token until the email is confirmed
    },
    confirm: async (email, code) => {
      kept = null;
      const { error } = await auth.emailOtp.verifyEmail({ email, otp: code });
      if (error) throw new Error(error.message || "That code didn't work. Try again.");
      return Boolean((await auth.getSession()).data?.user);
    },
    sendCode: async (email) => {
      const { error } = await auth.emailOtp.sendVerificationOtp({ email, type: "email-verification" });
      if (error) throw new Error(error.message || "The code was not sent. Try again.");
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
