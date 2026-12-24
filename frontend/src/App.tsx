import { useEffect, useState } from "react";
import { api, type PolicyRule } from "./api/client";
import { Progress } from "./components/Progress";
import { ReportView } from "./components/ReportView";
import { RunPanel } from "./components/RunPanel";
import { useAccount } from "./useAccount";
import { useReview } from "./useReview";

export function App() {
  const { health, offline, account, signIn, confirm, sendCode, signOut } = useAccount();
  const { state, openSample, openRun, startRun } = useReview(health?.realtime_url);
  const [policy, setPolicy] = useState<PolicyRule[]>([]);

  useEffect(() => {
    api.policy().then(setPolicy, () => undefined);
  }, []);

  const busy = state.phase === "loading" || state.phase === "running";

  return (
    <div className="shell">
      <RunPanel
        health={health}
        offline={offline}
        account={account}
        busy={busy}
        onSignIn={signIn}
        onConfirm={confirm}
        onSendCode={sendCode}
        onSignOut={signOut}
        onSample={openSample}
        onRun={openRun}
        onUpload={startRun}
      />
      <main className="main" id="main">
        {state.phase === "idle" && (
          <section className="sheet welcome">
            <h2 className="sheet-title">Pick a deal to review</h2>
            <p>
              Open a saved sample to read a finished review, or upload a synthetic or public deal document. Seven agents read
              it, check each clause against the credit policy, and send anything they cannot settle to a person.
            </p>
          </section>
        )}
        {state.phase === "loading" && (
          <p className="sheet" role="status">
            {state.label}…
          </p>
        )}
        {state.phase === "running" && <Progress runId={state.runId} progress={state.progress} />}
        {state.phase === "error" && (
          <section className="sheet error" role="alert">
            <h2 className="sheet-title">That didn't work</h2>
            <p>{state.message}</p>
          </section>
        )}
        {state.phase === "ready" && (
          <ReportView
            key={state.report.run.run_id}
            report={state.report}
            policy={policy}
            source={state.source}
            runId={state.runId}
            decisions={state.decisions}
          />
        )}
      </main>
    </div>
  );
}
