# Loom script (5-7 minutes)

1. **Problem and choice (0:30).** Credit deal review is slow and hard to audit. I chose commercial loan agreements. The brief's rule: only public or synthetic data. Mine: two invented deals and one SEC filing.
2. **Architecture (1:30).** Show the README diagram. Seven agents; they never call each other, they pass typed messages. Two bounded loops: A3 sends bad quotes back to A2 (max 2); A4 asks A2 for missing evidence (1 round). Point out what is code and what is the model.
3. **Normal case live (1:30).** `deal-review run --doc samples/normal_northwind/deal.pdf`. Show the rule table: one real fail (60 days vs 45). Open a finding and show the quote and its page.
4. **Edge case (1:30).** Harbor Point. Show: margin conflict goes to review; no guarantor on an SPV fails with *evidence of absence* (sections searched, keywords scanned) and forces `decline`; open `agent_messages` to show the EvidenceRequest/Reply pair.
5. **Failure (0:45).** `--fail-inject compliance`. The run finishes `partial`, every rule `AGENT_FAILURE`, escalations tier 1. Show the audit log lines. Mention `--resume`.
6. **Trade-offs (0:45).** Be honest: free small model gives 8-11 of 12 rules run to run; the code never passes what it cannot verify, so errors show as extra review items. Not done: EDGAR run, repeat runs, OCR. Next: stronger model, quote-meaning check.
