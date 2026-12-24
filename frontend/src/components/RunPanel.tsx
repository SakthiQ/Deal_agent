import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, type Health, type RunInfo, type SampleInfo } from "../api/client";
import { NODES, NODE_LABELS } from "../lib/format";
import type { Entry } from "../lib/session";
import type { Account } from "../useAccount";
import { AccountPanel } from "./AccountPanel";

interface Props {
  health: Health | null;
  offline: boolean;
  account: Account;
  onSignIn: (email: string, password: string, isNew: boolean) => Promise<Entry>;
  onConfirm: (email: string, code: string) => Promise<boolean>;
  onSendCode: (email: string) => Promise<void>;
  onSignOut: () => Promise<void>;
  busy: boolean;
  onSample: (name: string) => void;
  onRun: (runId: string) => void;
  onUpload: (file: File, failInject: string, rules: File | null) => void;
}

const SAMPLE_TITLES: Record<string, string> = {
  normal_northwind: "Northwind term loan",
  edge_harborpoint: "Harbor Point bridge loan",
  public_edgar: "Halston term loan (SEC filing)",
};

export function RunPanel({ health, offline, account, busy, onSignIn, onConfirm, onSendCode, onSignOut, onSample, onRun, onUpload }: Props) {
  const [samples, setSamples] = useState<SampleInfo[]>([]);
  const [runs, setRuns] = useState<RunInfo[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [rules, setRules] = useState<File | null>(null);
  const [failInject, setFailInject] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.samples().then(setSamples, () => undefined);
  }, []);
  const mayRun = account.status === "off" || account.status === "in";
  useEffect(() => {
    if (mayRun && !busy) api.listRuns().then(setRuns, () => undefined);
  }, [mayRun, busy]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (file) onUpload(file, failInject, rules);
  };

  return (
    <aside className="rail" aria-label="Choose a deal">
      <h1 className="brand">Deal review desk</h1>
      <p className="status" role="status">
        {offline ? (
          <span className="status-bad">API offline</span>
        ) : health?.accepts_uploads === false ? (
          "Saved reports only"
        ) : health ? (
          <>
            Model: <strong>{health.model}</strong> ({health.provider})
          </>
        ) : (
          "Connecting to the API…"
        )}
      </p>
      <AccountPanel
        account={account}
        onSignIn={onSignIn}
        onConfirm={onConfirm}
        onSendCode={onSendCode}
        onSignOut={onSignOut}
      />

      <section aria-labelledby="samples-h">
        <h2 id="samples-h">Saved samples</h2>
        <ul className="plain">
          {samples.map((s) => (
            <li key={s.name}>
              <button type="button" className="rail-item" disabled={busy || !s.has_report} onClick={() => onSample(s.name)}>
                {SAMPLE_TITLES[s.name] ?? s.name}
                <span className="hint">{s.has_report ? "Open the saved report" : "No saved report"}</span>
              </button>
            </li>
          ))}
        </ul>
      </section>

      <section aria-labelledby="upload-h">
        <h2 id="upload-h">Review a new deal</h2>
        {health?.accepts_uploads === false ? (
          <p>This site shows saved reports only. To review your own deal, run the project on your computer.</p>
        ) : health && !mayRun ? (
          <p className="hint">Sign in to upload a deal.</p>
        ) : (
          <form onSubmit={submit} className="stack">
            <label className="field">
              <span>Deal document (PDF, Word or Markdown)</span>
              <input
                ref={fileInput}
                type="file"
                accept=".pdf,.docx,.md"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            </label>
            <label className="field">
              <span>Rule set (YAML)</span>
              <input type="file" accept=".yaml,.yml" onChange={(e) => setRules(e.target.files?.[0] ?? null)} />
              <span className="hint">Leave empty to use the built-in 12-rule credit policy.</span>
            </label>
            <label className="field">
              <span>Break one agent on purpose</span>
              <select value={failInject} onChange={(e) => setFailInject(e.target.value)}>
                <option value="">None</option>
                {NODES.map((n) => (
                  <option key={n} value={n}>
                    {NODE_LABELS[n]}
                  </option>
                ))}
              </select>
            </label>
            <button type="submit" className="primary" disabled={!file || busy}>
              Start review
            </button>
            <p className="hint">Use synthetic or public documents only. A run makes about 20 free-tier model calls.</p>
          </form>
        )}
      </section>

      {runs.length > 0 && (
        <section aria-labelledby="runs-h">
          <h2 id="runs-h">Recent runs</h2>
          <ul className="plain">
            {runs.slice(0, 6).map(({ run_id: id, state }) => (
              <li key={id}>
                <button type="button" className="rail-item mono" disabled={busy} onClick={() => onRun(id)}>
                  {id}
                  {state === "running" && <span className="hint">Still running</span>}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </aside>
  );
}
