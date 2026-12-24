import { useState, type FormEvent } from "react";
import type { Entry } from "../lib/session";
import type { Account } from "../useAccount";

interface Props {
  account: Account;
  onSignIn: (email: string, password: string, isNew: boolean) => Promise<Entry>;
  onConfirm: (email: string, code: string) => Promise<boolean>;
  onSendCode: (email: string) => Promise<void>;
  onSignOut: () => Promise<void>;
}

const messageOf = (e: unknown) => (e instanceof Error && e.message ? e.message : "That didn't work. Try again.");

export function AccountPanel({ account, onSignIn, onConfirm, onSendCode, onSignOut }: Props) {
  const [isNew, setIsNew] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [verifying, setVerifying] = useState(false);
  const [code, setCode] = useState("");
  const [note, setNote] = useState("");

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await action();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      setVerifying((await onSignIn(email, password, isNew)) === "verify");
      setPassword("");
    });
  };
  const submitCode = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const signedIn = await onConfirm(email, code.trim());
      setCode("");
      setVerifying(false);
      setIsNew(false);
      if (!signedIn) setNote("Email confirmed. Sign in to continue.");
    });
  };
  const problem = error && (
    <p className="err" role="alert">
      {error}
    </p>
  );

  if (account.status === "off" || account.status === "loading") return null;
  if (account.status === "unreachable")
    return <p className="status-bad">Sign-in can't be reached. Saved samples still open. Reload the page to try again.</p>;
  if (account.status === "in")
    return (
      <section aria-label="Account" className="account">
        <span className="account-email">{account.email}</span>
        <button type="button" className="link" disabled={busy} onClick={() => void run(onSignOut)}>
          Sign out
        </button>
        {problem}
      </section>
    );
  if (verifying)
    return (
      <section aria-labelledby="account-h">
        <h2 id="account-h">Confirm your email</h2>
        <form onSubmit={submitCode} className="stack">
          <p className="hint">
            Enter the code sent to {email}. It can take a minute; check your spam folder too. If you already had an account,
            go back and sign in.
          </p>
          <label className="field">
            <span>Code</span>
            <input required inputMode="numeric" autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
          </label>
          {problem}
          {note && <p role="status">{note}</p>}
          <button type="submit" className="primary" disabled={busy}>
            Confirm email
          </button>
          <button
            type="button"
            className="link"
            disabled={busy}
            onClick={() =>
              void run(async () => {
                await onSendCode(email);
                setNote("A new code is on its way.");
              })
            }
          >
            Send a new code
          </button>
          <button
            type="button"
            className="link"
            onClick={() => {
              setVerifying(false);
              setIsNew(false);
              setError("");
            }}
          >
            Back to sign in
          </button>
        </form>
      </section>
    );
  return (
    <section aria-labelledby="account-h">
      <h2 id="account-h">{isNew ? "Create an account" : "Sign in"}</h2>
      <form onSubmit={submit} className="stack">
        <p className="hint">Needed to review a deal and to open your own runs. Saved samples are open to everyone.</p>
        <label className="field">
          <span>Email</span>
          <input type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        </label>
        <label className="field">
          <span>Password</span>
          <input
            type="password"
            required
            minLength={8}
            autoComplete={isNew ? "new-password" : "current-password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {isNew && <span className="hint">At least 8 characters.</span>}
        </label>
        {problem}
        {note && <p role="status">{note}</p>}
        <button type="submit" className="primary" disabled={busy}>
          {isNew ? "Create account" : "Sign in"}
        </button>
        <button
          type="button"
          className="link"
          onClick={() => {
            setIsNew(!isNew);
            setError("");
          }}
        >
          {isNew ? "I already have an account" : "I need an account"}
        </button>
      </form>
    </section>
  );
}
