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
| Downloaded | _fill in on Day 1, when the HTML and the printed PDF are committed_ |
| Size | about 16,000 words (~26k tokens) |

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
