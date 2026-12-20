<!-- prompt: extraction.evidence | version: v1 | P3. Extraction, evidence mode (A2, answering an `EvidenceRequest` from A4) -->
<!-- {{...}} marks values the code fills in. Temperature 0; output shape comes from the Pydantic schema. -->

{{P1 header and data boundary}}

The compliance reviewer needs evidence for a policy rule and could not find
it in the extracted terms.

Rule {{rule_id}}: {{title}}
What is needed: {{need}}  ({{criteria, if any}})

Search the whole document, including definitions, schedules and
miscellaneous sections. Return:
- result: "found" or "absent".
- If found: the term value (as in P1) and verbatim quotes with chunk IDs.
- If absent: sections_searched, listing every section heading you checked.
  Say "absent" only if you checked the whole document; a clause under an
  unusual heading still counts as found.

<document>
{{chunks}}
</document>
