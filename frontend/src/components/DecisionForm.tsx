import { useState, type FormEvent } from "react";
import { api, type Decision, type Outcome } from "../api/client";

export const OUTCOME_LABELS: Record<Outcome, string> = {
  confirmed: "Issue confirmed",
  cleared: "Cleared",
  more_information: "More information needed",
};
const OUTCOMES = Object.keys(OUTCOME_LABELS) as Outcome[];

interface Props {
  runId: string;
  escalationId: string;
  current?: Decision;
  onDecided: (d: Decision) => void;
}

/** Where a person settles one item the agents could not. Clearing an item needs a reason. */
export function DecisionForm({ runId, escalationId, current, onDecided }: Props) {
  const [outcome, setOutcome] = useState<Outcome | null>(current?.outcome ?? null);
  const [note, setNote] = useState(current?.note ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const needsNote = outcome === "cleared" && note.trim() === "";

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!outcome || needsNote) return;
    setSaving(true);
    setError("");
    try {
      onDecided(await api.decide(runId, escalationId, outcome, note));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The decision was not saved. Try again.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <form className="decision" onSubmit={submit}>
      <fieldset>
        <legend>Your decision</legend>
        {OUTCOMES.map((o) => (
          <label key={o}>
            <input type="radio" name={`outcome-${escalationId}`} checked={outcome === o} onChange={() => setOutcome(o)} />
            {OUTCOME_LABELS[o]}
          </label>
        ))}
      </fieldset>
      <label className="field">
        <span>{outcome === "cleared" ? "Reason (required to clear an item)" : "Note"}</span>
        <textarea rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
      </label>
      <div className="decision-actions">
        <button type="submit" className="primary" disabled={!outcome || needsNote || saving}>
          Save decision
        </button>
        {current && <span className="hint">Saved {new Date(current.decided_at).toLocaleString()}</span>}
        {error && (
          <span className="err" role="alert">
            {error}
          </span>
        )}
      </div>
    </form>
  );
}
