import { useCallback, useEffect, useRef, useState } from "react";
import { api, setTokenSource, type Health } from "./api/client";
import type { Session } from "./lib/session";

export type Account =
  | { status: "loading" | "off" | "out" | "unreachable" }
  | { status: "in"; email: string };

/** What the API can do, and who is signed in. "off" means this copy has no sign-in at all. */
export function useAccount() {
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);
  const [account, setAccount] = useState<Account>({ status: "loading" });
  const session = useRef<Session | null>(null);

  useEffect(() => {
    let gone = false;
    const start = async () => {
      let h: Health;
      try {
        h = await api.health();
      } catch {
        if (!gone) setOffline(true);
        return;
      }
      if (gone) return;
      setHealth(h);
      if (!h.auth_url) return setAccount({ status: "off" });
      try {
        const { openSession } = await import("./lib/session");
        const s = openSession(h.auth_url);
        const email = await s.current();
        if (gone) return;
        session.current = s;
        setTokenSource(s.token);
        setAccount(email ? { status: "in", email } : { status: "out" });
      } catch {
        if (!gone) setAccount({ status: "unreachable" });
      }
    };
    void start();
    return () => {
      gone = true;
    };
  }, []);

  const signIn = useCallback(async (email: string, password: string, isNew: boolean) => {
    const s = session.current!;
    setAccount({ status: "in", email: await (isNew ? s.signUp : s.signIn)(email, password) });
  }, []);

  const signOut = useCallback(async () => {
    await session.current!.signOut();
    window.location.reload(); // drops every report and live connection of the person leaving
  }, []);

  return { health, offline, account, signIn, signOut };
}
