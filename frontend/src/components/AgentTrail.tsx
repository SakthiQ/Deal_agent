import type { AgentMessage } from "../types/domain";
import type { Report } from "../types/domain";

const KIND_TEXT: Record<AgentMessage["kind"], string> = {
  RetryRequest: "asked {to} to look again at",
  EvidenceRequest: "asked {to} for evidence on",
  EvidenceReply: "sent {to} evidence on",
};

export function AgentTrail({ messages, errors }: { messages: AgentMessage[]; errors: NonNullable<Report["errors"]> }) {
  return (
    <div className="stack-lg">
      {errors.length > 0 && (
        <section role="alert">
          <h3>Agent errors</h3>
          <ul className="plain">
            {errors.map((e, i) => (
              <li key={`${e.node}-${i}`} className="err">
                <strong>{e.node}</strong> failed after {e.attempts ?? 1} attempt(s): {e.error_type}. {e.message}
              </li>
            ))}
          </ul>
        </section>
      )}
      <section>
        <h3>Messages between agents</h3>
        {messages.length === 0 ? (
          <p className="empty">The agents did not need to ask each other for anything.</p>
        ) : (
          <ol className="trail">
            {messages.map((m) => (
              <li key={m.msg_id}>
                <p>
                  <strong>{m.sender}</strong> {KIND_TEXT[m.kind].replace("{to}", m.recipient)}{" "}
                  <span className="mono">{m.subject_ref}</span>
                </p>
                <details>
                  <summary>Message contents</summary>
                  <pre className="payload">{JSON.stringify(m.payload, null, 2)}</pre>
                </details>
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
