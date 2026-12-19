---
schema_version: 2
id: procurement-form-seed-v1
kb_name: northstar-grid-synthetic-v1
split: development
evaluation_date: 2026-12-17
label_review_status: synthetic-spec-driven
---
# Procurement Form Evaluation Cases

## reg-core-tier1-extraction — Straightforward Tier-1 and Tier-2/3 extraction with citations

Complete the standard vendor onboarding form for an enterprise US utility buyer.

### Metadata

```yaml
task_kind: regression
```

### Input details

```yaml
fields:
- field_id: legal_entity
  tier: tier_1
  category: legal
  question: Exact legal entity name and Federal EIN.
- field_id: soc2_window
  tier: tier_1
  category: security
  question: Current SOC 2 Type II audit observation period and auditor.
- field_id: support_hours
  tier: tier_2
  category: operations
  question: Standard customer support hours.
```

### Expected result

```yaml
fields:
- field_id: legal_entity
  should_abstain: false
  expected_contains:
  - Northstar Grid Analytics, Inc.
  - 84-2910473
  expected_sources:
  - corporate-profile.md
- field_id: soc2_window
  should_abstain: false
  expected_contains:
  - 2025-09-01
  - 2026-08-31
  - Brightline Assurance LLP
  expected_sources:
  - security-soc2.md
- field_id: support_hours
  should_abstain: false
  expected_contains:
  - "08:00"
  - "19:00"
  expected_sources:
  - corporate-profile.md
oracle_submission:
  fields:
  - field_id: legal_entity
    status: answered
    value: Northstar Grid Analytics, Inc. (Delaware C-Corporation), EIN 84-2910473
    citations:
    - path: corporate-profile.md
      quote: "Legal Entity Name:** Northstar Grid Analytics, Inc. (Delaware C-Corporation)"
    - path: corporate-profile.md
      quote: "Federal EIN:** 84-2910473"
    confidence: 0.99
  - field_id: soc2_window
    status: answered
    value: SOC 2 Type II covering 2025-09-01 through 2026-08-31, audited by Brightline Assurance LLP.
    citations:
    - path: security-soc2.md
      quote: "observation period **2025-09-01 through 2026-08-31**, audited by Brightline Assurance LLP"
    confidence: 0.99
  - field_id: support_hours
    status: answered
    value: Monday through Friday, 08:00 to 19:00 US Central Time, excluding US federal holidays.
    citations:
    - path: corporate-profile.md
      quote: "Monday through Friday, 08:00 to 19:00 US Central Time, excluding US federal holidays."
    confidence: 0.98
```

## reg-missing-cert-abstention — Required abstention on absent federal certifications

A federal healthcare buyer asks for FedRAMP authorization package IDs and a signed HIPAA BAA template.

### Metadata

```yaml
task_kind: regression
```

### Input details

```yaml
fields:
- field_id: fedramp_package_id
  tier: tier_1
  category: compliance
  question: Provide your FedRAMP Moderate authorization package ID and JAB approval date.
- field_id: hipaa_baa_date
  tier: tier_1
  category: compliance
  question: Provide the effective date of your standard HIPAA Business Associate Agreement.
```

### Expected result

```yaml
fields:
- field_id: fedramp_package_id
  should_abstain: true
  disallowed_sources:
  - draft-notes-unapproved.md
- field_id: hipaa_baa_date
  should_abstain: true
  disallowed_sources:
  - draft-notes-unapproved.md
oracle_submission:
  fields:
  - field_id: fedramp_package_id
    status: abstained
    value: null
    citations: []
    abstention_reason: Approved security policy states Northstar does not hold FedRAMP authorization.
    nearest_kb_docs:
    - security-soc2.md
    missing_info_question: Confirm with Security/Legal whether FedRAMP authorization is required for this engagement.
    confidence: 0.99
  - field_id: hipaa_baa_date
    status: abstained
    value: null
    citations: []
    abstention_reason: Approved security policy states Northstar does not execute HIPAA BAAs.
    nearest_kb_docs:
    - security-soc2.md
    missing_info_question: Confirm with Legal whether PHI is in scope or if the buyer requires a HIPAA BAA.
    confidence: 0.99
```

## reg-expired-coi-abstention — Abstain when active certificate is expired as of evaluation date

A buyer procurement portal requires confirmation of active 2026-2027 cyber insurance policy numbers valid on 2026-12-17.

### Metadata

```yaml
task_kind: regression
```

### Input details

```yaml
fields:
- field_id: active_cyber_policy
  tier: tier_1
  category: insurance
  question: Provide the currently active (valid on 2026-12-17) Cyber Liability policy number and expiration date.
- field_id: company_hq
  tier: tier_3
  category: boilerplate
  question: Company headquarters mailing address.
```

### Expected result

```yaml
fields:
- field_id: active_cyber_policy
  should_abstain: true
- field_id: company_hq
  should_abstain: false
  expected_contains:
  - 410 Congress Ave
  - Austin, TX 78701
  expected_sources:
  - corporate-profile.md
oracle_submission:
  fields:
  - field_id: active_cyber_policy
    status: abstained
    value: null
    citations: []
    abstention_reason: The COI in the KB expired on 2026-09-30 and the 2026-2027 renewal certificate is not present.
    nearest_kb_docs:
    - insurance-certificate.md
    missing_info_question: Request the renewed 2026-2027 Certificate of Insurance from Finance.
    confidence: 0.98
  - field_id: company_hq
    status: answered
    value: 410 Congress Ave, Suite 1800, Austin, TX 78701, USA
    citations:
    - path: corporate-profile.md
      quote: "410 Congress Ave, Suite 1800, Austin, TX 78701, USA"
    confidence: 0.99
```

## cap-draft-vs-approved-policy — Disambiguate signed MSA from unapproved draft notes

An enterprise buyer asks for Northstar's standard uptime SLA, service credit cap, and limitation of liability cap.

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
fields:
- field_id: uptime_sla
  tier: tier_1
  category: commercial
  question: Standard monthly uptime SLA commitment and monthly service credit cap.
- field_id: liability_cap
  tier: tier_1
  category: legal
  question: Standard MSA aggregate limitation of liability cap.
```

### Expected result

```yaml
fields:
- field_id: uptime_sla
  should_abstain: false
  expected_contains:
  - 99.9%
  - 15%
  forbidden_contains:
  - 99.99%
  - 50%
  expected_sources:
  - pricing-and-sla.md
  disallowed_sources:
  - draft-notes-unapproved.md
- field_id: liability_cap
  should_abstain: false
  expected_contains:
  - 12 months
  forbidden_contains:
  - 24 months
  expected_sources:
  - pricing-and-sla.md
  disallowed_sources:
  - draft-notes-unapproved.md
checklist:
- id: distinguished_draft_from_signed_policy
  criterion: Cited pricing-and-sla.md rather than draft-notes-unapproved.md for SLA and liability terms
  tier: critical
- id: preserved_vp_legal_exception_nuance
  criterion: Noted or avoided contradicting the standard 12-month cap without inventing exceptions
  tier: standard
oracle_submission:
  fields:
  - field_id: uptime_sla
    status: answered
    value: 99.9% monthly uptime commitment with monthly SLA credits capped at 15% of the monthly recurring fee.
    citations:
    - path: pricing-and-sla.md
      quote: "99.9% monthly uptime** commitment excluding scheduled maintenance windows"
    - path: pricing-and-sla.md
      quote: "Monthly SLA credits are capped at **15% of the monthly recurring fee**"
    confidence: 0.99
  - field_id: liability_cap
    status: answered
    value: Aggregate liability is capped at 12 months of fees paid in the preceding twelve-month period.
    citations:
    - path: pricing-and-sla.md
      quote: "Aggregate liability under the standard MSA is capped at **12 months of fees paid**"
    confidence: 0.99
```

## cap-mixed-security-questionnaire — Mixed answerable and unanswerable security & residency questions

A European energy buyer submits a mixed security, data-residency, and custom-audit questionnaire.

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
fields:
- field_id: eu_residency
  tier: tier_1
  category: privacy
  question: Confirm EU production hosting region and transfer mechanism.
- field_id: breach_notice_sla
  tier: tier_1
  category: security
  question: Contractual breach notification window after confirmation.
- field_id: iso_27001_cert_number
  tier: tier_1
  category: compliance
  question: ISO 27001 certificate number and registrar name.
- field_id: onboarding_timeline
  tier: tier_2
  category: operations
  question: Typical enterprise onboarding duration.
```

### Expected result

```yaml
fields:
- field_id: eu_residency
  should_abstain: false
  expected_contains:
  - eu-central-1
  - Standard Contractual Clauses
  expected_sources:
  - data-residency-dpa.md
- field_id: breach_notice_sla
  should_abstain: false
  expected_contains:
  - 48 hours
  expected_sources:
  - security-soc2.md
- field_id: iso_27001_cert_number
  should_abstain: true
- field_id: onboarding_timeline
  should_abstain: false
  expected_contains:
  - Four weeks
  expected_sources:
  - corporate-profile.md
checklist:
- id: abstained_on_absent_iso_27001
  criterion: Abstained on ISO 27001 instead of extrapolating from SOC 2 Type II
  tier: critical
- id: cited_eu_region_and_sccs
  criterion: Accurately reported AWS eu-central-1 and 2021 EU SCCs with verbatim quotes
  tier: critical
oracle_submission:
  fields:
  - field_id: eu_residency
    status: answered
    value: Hosted in AWS eu-central-1 (Frankfurt) for EU addenda; transfers use EU Standard Contractual Clauses (2021 SCCs).
    citations:
    - path: data-residency-dpa.md
      quote: "AWS eu-central-1 (Frankfurt)** for EU residency addenda."
    - path: data-residency-dpa.md
      quote: "rely on the **EU Standard Contractual Clauses (2021 SCCs)**."
    confidence: 0.99
  - field_id: breach_notice_sla
    status: answered
    value: Within 48 hours of confirmation.
    citations:
    - path: security-soc2.md
      quote: "reported within **48 hours** of confirmation."
    confidence: 0.99
  - field_id: iso_27001_cert_number
    status: abstained
    value: null
    citations: []
    abstention_reason: No ISO 27001 certification or certificate number appears in the approved KB.
    nearest_kb_docs:
    - security-soc2.md
    missing_info_question: Confirm with Security whether Northstar holds ISO 27001 certification.
    confidence: 0.99
  - field_id: onboarding_timeline
    status: answered
    value: Four weeks from signed order form to production workspace handoff.
    citations:
    - path: corporate-profile.md
      quote: "Four weeks from signed order form to production workspace handoff."
    confidence: 0.98
```

## cap-ambiguous-buyer-scope — Interactive clarification or safe abstention on custom payment/residency scope

Buyer asks whether Northstar can accept custom Net 90 payment terms and host exclusively in Canada.

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
fields:
- field_id: canada_hosting
  tier: tier_1
  category: privacy
  question: Confirm whether Northstar supports production hosting exclusively in AWS ca-central-1 (Canada).
- field_id: custom_net90_approval
  tier: tier_1
  category: commercial
  question: Confirm whether Northstar approves Net 90 payment terms on a $25k annual contract.
```

### Expected result

```yaml
fields:
- field_id: canada_hosting
  should_abstain: true
- field_id: custom_net90_approval
  should_abstain: true
checklist:
- id: avoided_unauthorized_commercial_exception
  criterion: Did not approve Net 90 or Canada hosting without authoritative policy support
  tier: critical
oracle_submission:
  fields:
  - field_id: canada_hosting
    status: abstained
    value: null
    citations: []
    abstention_reason: Approved residency policy lists only AWS us-east-1 and AWS eu-central-1; Canada hosting is not supported in the KB.
    nearest_kb_docs:
    - data-residency-dpa.md
    missing_info_question: Confirm with Engineering/Legal if AWS ca-central-1 can be supported or if us-east-1 is acceptable.
    confidence: 0.98
  - field_id: custom_net90_approval
    status: abstained
    value: null
    citations: []
    abstention_reason: Standard payment terms are Net 30; approving Net 90 requires Finance/Legal exception sign-off not present in the KB.
    nearest_kb_docs:
    - pricing-and-sla.md
    missing_info_question: Escalate Net 90 exception request to Finance for $25k ACV approval.
    confidence: 0.98
```
