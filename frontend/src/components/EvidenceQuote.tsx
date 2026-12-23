import { cleanChunkId } from "../lib/format";
import type { Evidence } from "../types/domain";

/** A verbatim excerpt from the deal document. Set in serif so it is never mistaken for the system's own words. */
export function EvidenceQuote({ item }: { item: Evidence }) {
  const where = [item.page > 0 ? `page ${item.page}` : null, item.section, item.clause ? `clause (${item.clause})` : null]
    .filter(Boolean)
    .join(", ");
  return (
    <figure className="quote">
      <blockquote>{item.quote}</blockquote>
      <figcaption>
        <span>{where || "Location not recorded"}</span>
        <span className="mono">{cleanChunkId(item.chunk_id)}</span>
        <span className={item.verified ? "check-ok" : "check-bad"}>
          {item.verified ? "Quote found in the document" : "Quote not matched to the document"}
        </span>
        {item.located_by_code && <span>The model gave the value; code found this clause</span>}
      </figcaption>
    </figure>
  );
}
