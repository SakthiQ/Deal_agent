To: arvind@thegenacademy.com
Subject: Take-home: Multi-Agent Deal Review Pipeline

Hi Arvind,

My submission for the Multi-Agent Deal Review Pipeline:

- GitHub repo: <repo link>  (README has setup, sample inputs and outputs)
- One-page architecture diagram: <link or attached PDF>
- Loom walkthrough: <loom link>

Short version: seven agents (ingestion, extraction, verification, compliance, risk and summary, escalation, orchestrator), two bounded feedback loops, and a rule that failures degrade toward human review rather than a silent pass. It uses only synthetic data and one public SEC filing. The README lists what is measured and what is not done. Two live runs per sample: both synthetic deals match all 12 labelled rules each time; the real SEC filing matches 9 to 10 of 12 (4 of 12 on its first run, before fixes found on that same document). No rule was wrongly passed. Not done: OCR, and testing on filings the fixes were not developed on.

Thanks,
<name>
