# Public agreement: source record

Used only to test how the pipeline handles real drafting it was not written for.
It is a public filing on SEC EDGAR; no confidential information is involved.

| Field | Value |
|---|---|
| Document | Term Loan Agreement (SOFR) between H Halston IP, LLC (borrower) and Israel Discount Bank of New York (lender), dated October 19, 2023 |
| Filed by | Xcel Brands, Inc., as Exhibit 10.9 to its annual report on Form 10-K |
| Filing date | 2024-04-19 |
| Accession number | 0001558370-24-005326 |
| Source URL | https://www.sec.gov/Archives/edgar/data/1083220/000155837024005326/xelb-20231231xex10d9.htm |
| Downloaded | 2026-12-20, by the project owner from the URL above (sec.gov refuses automated downloads without a declared contact). `halston_term_loan.htm` is the SEC submission file (302 KB); `deal.pdf` is the page printed to PDF from a browser (34 pages, 460 clauses after splitting, 99.5% splitter coverage) |
| Size | about 16,700 words (~26k tokens) |

## How it is converted
The exhibit is HTML. Save the original HTML here, print it to PDF from a browser,
and commit both. Page numbers in the gold labels refer to the PDF.

## Labelling (Day 1)
Gold labels are matched at page level (`match_level: "page"`), not chunk level,
because the chunk IDs depend on how well the splitter handles this document.
Label these 15 terms by reading the agreement:
borrower, lender, facility_type, loan_amount, maturity_date, benchmark, margin,
max_leverage_ratio (expected: missing), min coverage (FCCR), reporting_days_quarterly,
collateral_description, guarantor, cross_default, change_of_control, governing_law.

Two labels need a written judgment call: whether the borrower counts as an `spv`,
and whether CR-11 is pass, fail or review.

## Backup
Loan Agreement between ImmuCell Corporation and Maine Community Bank, dated August 7, 2025,
Exhibit 10.1 to an 8-K filed 2025-08-12:
https://www.sec.gov/Archives/edgar/data/811641/000121390025074983/ea025289001ex10-1_immucell.htm

## Gold labels (written before the first model run)

`expected.json` labels 16 terms, all 12 rules and the recommendation, at clause level. Judgment calls:

- **borrower_type = spv.** H Halston IP, LLC is a Delaware LLC that holds the Halston trademarks (assigned to it by an affiliate) and licenses them. The agreement never says "special purpose", but the policy's note counts a holding vehicle, so it is labelled `spv`. Arguable.
- **CR-11 = needs_human_review (ABSENCE_UNCONFIRMED).** No guarantor is named, but "Guarantor (if any)" and a Guarantee definition appear throughout, so a keyword scan cannot confirm absence. The pipeline's rule is to send that to a person, not to fail it.
- **CR-03 = fail.** The only coverage covenants are a Fixed Charge Coverage Ratio of 1.10x (annual) and a Guaranteed Minimum Royalty Ratio (1.15x to 1.25x). Labelling FCCR as the "DSCR covenant" makes 1.10x looser than the policy's 1.25x. Arguable.
- **CR-02 and CR-01 = needs_human_review (missing).** No leverage covenant and no collateral valuation appear, and both rules are high severity, so the expected recommendation is `insufficient_information`.
- **CR-08 = fail.** Quarterly financial statements are due within 90 days (a separate royalty report is due in 60).

## First run (2026-12-20, web app, `gemini-3.5-flash-lite`, free tier)

Status `partial`: the evidence round hit the free tier's quota (HTTP 429). The run used 464,702 input tokens in about 3 minutes (about 26k tokens per call, because every call carries the whole agreement), so results are not a clean measure of the pipeline.

- Rules matching gold: **4 / 12**. Recommendation `insufficient_information`: matches gold.
- Term recall **29%** (17 of 34 terms missing, including borrower, lender, margin), no wrong values.
- **One wrong fail, which is the worrying result:** CR-07 (cross-default) failed even though the agreement has one (Section 7.1(f)) and extraction found it correctly. Cause found afterwards: the judge was shown clauses containing the policy's keywords (such as "other indebtedness") instead of the clause extraction cited, because the cited clause is worded differently. Fixed afterwards (the cited clause now stays and the keyword clauses are added after it). Replaying CR-07 alone on the saved terms gives `pass`.
- Everything else that missed went to a person (the safe direction).

## Current version (2026-12-23, two runs)

Rules matching gold: **10 / 12 and 9 / 12**. Terms found: 93% both times. Recommendation right both times. No rule wrongly passed. `sample_output/` is the first of the two. The remaining misses are listed in the main README.

The fixes in between were found by studying the first run on this document, so this is no longer an unseen test. One definition was changed because of it: `min_dscr` now accepts a fixed charge coverage ratio when there is no DSCR covenant.
