To: arvind@thegenacademy.com
Subject: Take-home: Multi-Agent Deal Review Pipeline

Hi Arvind,

My submission for the Multi-Agent Deal Review Pipeline:

- GitHub repo: <repo link>  (README has setup, sample inputs and outputs)
- One-page architecture diagram: <link or attached PDF>
- Loom walkthrough: <loom link>

Short version: seven agents (ingestion, extraction, verification, compliance, risk and summary, escalation, orchestrator), two bounded feedback loops, and a rule that failures degrade toward human review rather than a silent pass. It uses only synthetic data and one public SEC filing. The README lists what is measured and what is not done: the real SEC filing scored only 4 of 12 rules (free-tier quota, and it exposed a bug I then fixed); a full rerun after the fix, repeat runs and OCR are not done.

Thanks,
<name>
