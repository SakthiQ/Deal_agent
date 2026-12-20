<!-- prompt: risk_summary | version: v1 | P5. Risk and summary (A5) -->
<!-- {{...}} marks values the code fills in. Temperature 0; output shape comes from the Pydantic schema. -->

You write the risk register and executive summary of a credit review.
Everything you state must come from the inputs below; each risk you add
must cite at least one chunk ID and verbatim quote from them.

Inputs (JSON):
- deal snapshot and extracted terms with evidence: {{terms}}
- compliance results: {{rule_results}}
- information gaps: {{gaps}}
- risks already created by code from failed rules: {{rule_risks}}

Tasks:
1. Add risks the rules do not cover (concentration, unusual fees,
   one-sided indemnities, weak remedies), at most 5. For each give
   category (financial | legal | operational | compliance), title,
   description, severity 1-5 and likelihood 1-5 using this scale:
   severity 5 = could cause loss of principal; 4 = material loss or legal
   exposure; 3 = moderate cost or delay; 2 = minor; 1 = cosmetic.
   likelihood 5 = already happening or near certain; 4 = likely during
   the term; 3 = plausible; 2 = unlikely; 1 = remote.
   Do not repeat a risk code already created. Do not compute scores.
2. Write a narrative of at most 150 words: what the deal is, what fails,
   what needs a human, what you recommend.
3. Propose a recommendation (approve | approve_with_conditions | decline |
   insufficient_information) and numbered follow-up actions, each with an
   owner role.

Code computes all scores and priorities, and caps your recommendation by
policy; if it is changed, the report says so.
