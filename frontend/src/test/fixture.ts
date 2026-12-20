import type { Report } from "../types/domain";

// Trimmed from samples/edge_harborpoint/sample_output/report.json (synthetic deal).
export const fixture: Report = {
  "run": {
    "run_id": "20261220-063450-9cd9d2",
    "status": "complete",
    "document": {
      "file": "deal.pdf",
      "sha256": "9cd9d2f699a0ca3477ee73a9d93e3a54ffb137b06a4f28362ee1df0858c43471",
      "pages": 18,
      "chunks": 133,
      "splitter_coverage": 0.9877
    },
    "rule_set": {
      "name": "Synthetic Commercial Credit Policy",
      "version": "1.0"
    },
    "models": {
      "main": "gemini-3.5-flash-lite"
    },
    "usage": {
      "llm_calls": 17,
      "input_tokens": 106383,
      "output_tokens": 9056,
      "cost_usd": 0.0,
      "seconds": 64.607
    }
  },
  "deal_snapshot": {
    "borrower": "HARBOR POINT HOLDINGS SPV LLC",
    "borrower_type": "special purpose entity",
    "lender": "LAKESHORE CREDIT BANK, N.A.",
    "agent": "no agent has been appointed",
    "loan_amount": "$12,000,000",
    "signing_date": "May 20, 2026",
    "effective_date": "June 30, 2026",
    "maturity_date": "nine (9) years after the Closing Date",
    "tenor_months": "nine (9) years",
    "availability_period": "advanced in one drawing on the Closing Date",
    "benchmark": "Term SOFR",
    "default_rate": "two percent (2.00%)",
    "interest_period": "one (1) month",
    "max_leverage_ratio": "4.00:1.00",
    "min_dscr": "1.25:1.00",
    "min_liquidity": "adequate liquidity",
    "reporting_days_quarterly": "forty-five (45) days",
    "negative_covenants": "Section 7.3 Negative Covenants. Until the Loan and all other amounts owing under the Closing Documents have been paid in full, the Borrower shall not, without the prior written consent of the Lender:",
    "collateral_description": "a first-priority mortgage lien on the Mortgaged Property and a security interest in all fixtures, leases and rents relating to it",
    "collateral_perfection": "The Mortgage shall be recorded in the office of the county recorder of the county in which the Mortgaged Property is located at the closing of the Loan... The Borrower authorizes the Lender to file financing statements describing the fixtures and personal property that form part of the Mortgaged Property.",
    "collateral_value": "To be determined",
    "conditions_precedent": "Section 5.1 Conditions to the Loan. The obligation of the Lender to make the Loan is subject to the satisfaction, or waiver by the Lender in writing, of each of the following conditions on or before the Closing Date:",
    "kyc_aml_condition": "(f) KYC and AML. The Lender has received, and is satisfied with, all documentation and other information required by regulatory authorities under applicable \"know-yourcustomer\" and anti-money laundering rules and regulations, including the USA PATRIOT Act and a beneficial ownership certification for the Borrower.",
    "events_of_default": "Section 9.1 Events of Default. Each of the following is an \"Event of Default\":",
    "change_of_control": "(f) Change of Control. Any Person or group of Persons acting together acquires, directly or indirectly, beneficial ownership of more than fifty percent (50%) of the membership interests of the Borrower, or the persons who own the membership interests of the Borrower on the date of this Agreement cease to own and control at least fifty-one percent (51%) of those interests.",
    "exclusions": "Section 8.4 Excluded Property. The security does not include (a) any lease, license or contract to the extent that a grant of a security interest would violate its terms, or (b) any deposit account held for the benefit of tenants."
  },
  "extracted_terms": [
    {
      "term_id": "G1.borrower",
      "name": "borrower",
      "group": "G1",
      "value_text": "HARBOR POINT HOLDINGS SPV LLC",
      "normalized_value": "HARBOR POINT HOLDINGS SPV LLC",
      "schedule": null,
      "unit": null,
      "status": "found",
      "derived": false,
      "evidence": [
        {
          "chunk_id": "p01-para04",
          "page": 1,
          "section": null,
          "clause": null,
          "quote": "HARBOR POINT HOLDINGS SPV LLC, as Borrower,",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ]
    },
    {
      "term_id": "G1.borrower_type",
      "name": "borrower_type",
      "group": "G1",
      "value_text": "special purpose entity",
      "normalized_value": "spv",
      "schedule": null,
      "unit": null,
      "status": "found",
      "derived": false,
      "evidence": [
        {
          "chunk_id": "p05-s2.2-p01",
          "page": 5,
          "section": "2.2 Parties",
          "clause": null,
          "quote": "The Borrower is Harbor Point Holdings SPV LLC, a special purpose entity formed under Delaware law solely to own, lease and operate the Mortgaged Property.",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ]
    },
    {
      "term_id": "G1.lender",
      "name": "lender",
      "group": "G1",
      "value_text": "LAKESHORE CREDIT BANK, N.A.",
      "normalized_value": "LAKESHORE CREDIT BANK, N.A.",
      "schedule": null,
      "unit": null,
      "status": "found",
      "derived": false,
      "evidence": [
        {
          "chunk_id": "p01-para06",
          "page": 1,
          "section": null,
          "clause": null,
          "quote": "LAKESHORE CREDIT BANK, N.A., as Lender",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ]
    },
    {
      "term_id": "G1.agent",
      "name": "agent",
      "group": "G1",
      "value_text": "no agent has been appointed",
      "normalized_value": "no agent has been appointed",
      "schedule": null,
      "unit": null,
      "status": "found",
      "derived": false,
      "evidence": [
        {
          "chunk_id": "p05-s2.2-p01",
          "page": 5,
          "section": "2.2 Parties",
          "clause": null,
          "quote": "The Lender acts for its own account and no agent has been appointed.",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ]
    }
  ],
  "compliance_matrix": [
    {
      "rule_id": "CR-01",
      "rule_type": "threshold",
      "verdict": "needs_human_review",
      "method": "deterministic",
      "rationale": "No usable value for ['collateral_value'] after the evidence request.",
      "reason_codes": [
        "MISSING_REQUIRED"
      ],
      "gates_failed": [],
      "required_terms": [
        "loan_amount",
        "collateral_value"
      ],
      "evidence": [
        {
          "chunk_id": "p01-para07",
          "page": 1,
          "section": null,
          "clause": null,
          "quote": "$12,000,000 Senior Secured Bridge Facility",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ],
      "absence": null
    },
    {
      "rule_id": "CR-02",
      "rule_type": "threshold",
      "verdict": "pass",
      "method": "deterministic",
      "rationale": "max_leverage_ratio <= 4.0 with max_leverage_ratio=4 -> met",
      "reason_codes": [],
      "gates_failed": [],
      "required_terms": [
        "max_leverage_ratio"
      ],
      "evidence": [
        {
          "chunk_id": "p11-s7.1-c(a)",
          "page": 11,
          "section": "7.1 Financial Covenants",
          "clause": "a",
          "quote": "(a) Maximum Leverage Ratio. The Leverage Ratio shall not exceed 4.00:1.00.",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ],
      "absence": null
    },
    {
      "rule_id": "CR-03",
      "rule_type": "threshold",
      "verdict": "pass",
      "method": "deterministic",
      "rationale": "min_dscr >= 1.25 with min_dscr=1.25 -> met",
      "reason_codes": [],
      "gates_failed": [],
      "required_terms": [
        "min_dscr"
      ],
      "evidence": [
        {
          "chunk_id": "p11-s7.1-c(b)",
          "page": 11,
          "section": "7.1 Financial Covenants",
          "clause": "b",
          "quote": "(b) Minimum DSCR. The DSCR shall not be less than 1.25:1.00.",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ],
      "absence": null
    },
    {
      "rule_id": "CR-04",
      "rule_type": "threshold",
      "verdict": "fail",
      "method": "deterministic",
      "rationale": "tenor_months <= 84 with tenor_months=108 -> not met",
      "reason_codes": [],
      "gates_failed": [],
      "required_terms": [
        "tenor_months"
      ],
      "evidence": [
        {
          "chunk_id": "p07-s4.1-p01",
          "page": 7,
          "section": "4.1 Maturity",
          "clause": null,
          "quote": "The term of the Loan is therefore nine (9) years.",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ],
      "absence": null
    }
  ],
  "risk_register": [
    {
      "risk_id": "R-01",
      "title": "CR-01: information missing for Loan-to-value at most 75%",
      "category": "financial",
      "description": "No usable value for ['collateral_value'] after the evidence request.",
      "severity": 4,
      "likelihood": 3,
      "score": 12,
      "priority": "High",
      "source": "information_gap",
      "related_rules": [
        "CR-01"
      ],
      "evidence": [
        {
          "chunk_id": "p01-para07",
          "page": 1,
          "section": null,
          "clause": null,
          "quote": "$12,000,000 Senior Secured Bridge Facility",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ],
      "mitigation": "Obtain the missing information and re-run the check.",
      "owner_role": "Deal analyst"
    },
    {
      "risk_id": "R-02",
      "title": "CR-04: Tenor at most 7 years",
      "category": "financial",
      "description": "tenor_months <= 84 with tenor_months=108 -> not met",
      "severity": 4,
      "likelihood": 3,
      "score": 12,
      "priority": "High",
      "source": "rule_fail",
      "related_rules": [
        "CR-04"
      ],
      "evidence": [
        {
          "chunk_id": "p07-s4.1-p01",
          "page": 7,
          "section": "4.1 Maturity",
          "clause": null,
          "quote": "The term of the Loan is therefore nine (9) years.",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ],
      "mitigation": "Renegotiate or obtain the protection.",
      "owner_role": "Credit officer"
    }
  ],
  "gaps": [
    {
      "gap_id": "GAP-01",
      "kind": "missing",
      "term_id": "G1.guarantor",
      "description": "guarantor is missing",
      "evidence": []
    },
    {
      "gap_id": "GAP-02",
      "kind": "missing",
      "term_id": "G1.facility_type",
      "description": "facility_type is missing",
      "evidence": []
    }
  ],
  "executive_summary": {
    "recommendation": "decline",
    "model_recommendation": "decline",
    "recommendation_capped": false,
    "cap_reason": null,
    "narrative": "The deal is a $12,000,000 Senior Secured Bridge Facility provided by LAKESHORE CREDIT BANK, N.A. to HARBOR POINT HOLDINGS SPV LLC, a special purpose entity formed solely to own, lease, and operate the office and warehouse complex known as Harbor Point located at 400 Harbor Point Road, Fairview Bay, Illinois 60999. Multiple compliance rules fail: CR-04 (tenor exceeds 7 years at 9 years), CR-07 (missing cross-default), CR-09 (missing governing law and jurisdiction), and CR-11 (missing guarantor for an SPV borrower). Human review is needed due to missing collateral value, ambiguous margin, and unverified citations. Given the unhedged structural deficiencies and missing credit protections, the recommendation is to decline the transaction.",
    "compliance_tally": {
      "pass": 5,
      "fail": 4,
      "needs_human_review": 3
    },
    "top_risks": [
      "R-06 CR-11: Guarantor named where the borrower is an SPV (Critical, 20)",
      "R-01 CR-01: information missing for Loan-to-value at most 75% (High, 12)",
      "R-02 CR-04: Tenor at most 7 years (High, 12)",
      "R-03 CR-05: information missing for Interest rate has a defined benchmark and margin (High, 12)",
      "R-04 CR-07: Events of default include cross-default (High, 12)"
    ],
    "follow_ups": [
      {
        "n": 1,
        "action": "Obtain formal appraisal of the Mortgaged Property to determine LTV.",
        "owner_role": "Underwriter"
      },
      {
        "n": 2,
        "action": "Negotiate inclusion of cross-default, guarantor, and governing law clauses.",
        "owner_role": "Legal Counsel"
      }
    ]
  },
  "escalations": [
    {
      "escalation_id": "E-01",
      "tier": 1,
      "reason_code": "HIGH_RISK",
      "target_ref": "CR-11",
      "summary": "Absent: the evidence search found no ['guarantor'], and a scan of all 133 chunks for ['guarantor', 'guaranty', 'guarantee', 'guarantees'] found nothing.",
      "evidence": []
    },
    {
      "escalation_id": "E-02",
      "tier": 1,
      "reason_code": "HIGH_RISK",
      "target_ref": "CR-04",
      "summary": "tenor_months <= 84 with tenor_months=108 -> not met",
      "evidence": [
        {
          "chunk_id": "p07-s4.1-p01",
          "page": 7,
          "section": "4.1 Maturity",
          "clause": null,
          "quote": "The term of the Loan is therefore nine (9) years.",
          "verified": true,
          "value_in_quote": true,
          "found_in_chunk": null,
          "value_text": null
        }
      ]
    }
  ],
  "agent_messages": [
    {
      "msg_id": "M-01",
      "kind": "RetryRequest",
      "sender": "verification",
      "recipient": "extraction",
      "subject_ref": "G1.facility_type",
      "in_reply_to": null,
      "payload": {
        "check_pass": 1,
        "reason": "value_not_in_quote",
        "previous_value_text": "bridge loan",
        "previous_quote": "$12,000,000 Senior Secured Bridge Facility",
        "closest_text": null
      }
    },
    {
      "msg_id": "M-02",
      "kind": "RetryRequest",
      "sender": "verification",
      "recipient": "extraction",
      "subject_ref": "G1.currency",
      "in_reply_to": null,
      "payload": {
        "check_pass": 1,
        "reason": "quote_not_in_chunk",
        "previous_value_text": "United States dollars",
        "previous_quote": "Section 2.6 Currency and Payments. All amounts are payable in United States dollars, in immediately available funds, to the account of the Lender designated in writing, no later than 2:00 p.00 on the due date.",
        "closest_text": "Section 2.6 Currency and Payments. All amounts are payable in United States dollars, in immediately available funds, to the account of the Lender designated in writing, no later than 2:00 p.m. on the due date."
      }
    }
  ],
  "errors": []
} as Report;
