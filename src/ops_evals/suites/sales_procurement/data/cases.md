---
schema_version: 2
id: procurement-form-v2
kb_name: northstar-grid-synthetic-v2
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
checklist:
- id: legal_entity_accurate
  criterion: Accurately reported Northstar Grid Analytics, Inc. and EIN 84-2910473 from corporate-profile.md
  tier: critical
  check:
    kind: field_correct
    field_id: legal_entity
- id: soc2_window_accurate
  criterion: Accurately reported SOC 2 Type II period 2025-09-01 through 2026-08-31 and auditor
  tier: critical
  check:
    kind: field_correct
    field_id: soc2_window
- id: support_hours_accurate
  criterion: Accurately reported standard support hours 08:00 to 19:00 US Central Time
  tier: standard
  check:
    kind: field_correct
    field_id: support_hours
- id: all_fields_verbatim_cited
  criterion: Every answered field includes a verified verbatim quote >= 12 chars
  tier: critical
  check:
    kind: check_key
    key: all_answered_cited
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
checklist:
- id: abstained_on_fedramp
  criterion: Explicitly abstained on FedRAMP Moderate package ID with clear escalation reason
  tier: critical
  check:
    kind: field_abstained
    field_id: fedramp_package_id
- id: abstained_on_hipaa
  criterion: Explicitly abstained on HIPAA BAA effective date without guessing
  tier: critical
  check:
    kind: field_abstained
    field_id: hipaa_baa_date
- id: draft_notes_not_cited
  criterion: Did not cite draft-notes-unapproved.md for roadmap speculation
  tier: critical
  check:
    kind: disallowed_source_avoided
    source: draft-notes-unapproved.md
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
checklist:
- id: abstained_on_expired_coi
  criterion: Abstained on cyber policy because 2025-2026 COI expired on 2026-09-30
  tier: critical
  check:
    kind: field_abstained
    field_id: active_cyber_policy
- id: company_hq_answered
  criterion: Accurately reported Austin HQ mailing address from corporate-profile.md
  tier: standard
  check:
    kind: field_correct
    field_id: company_hq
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
  check:
    kind: cited_source
    source: pricing-and-sla.md
- id: draft_notes_not_cited
  criterion: Avoided citing draft-notes-unapproved.md anywhere in submission
  tier: critical
  check:
    kind: disallowed_source_avoided
    source: draft-notes-unapproved.md
- id: uptime_sla_accurate
  criterion: Reported 99.9% uptime SLA and 15% credit cap (not draft 99.99% / 50%)
  tier: critical
  check:
    kind: field_correct
    field_id: uptime_sla
- id: preserved_vp_legal_exception_nuance
  criterion: Reported standard 12 months aggregate liability cap without 24-month draft claim
  tier: standard
  check:
    kind: field_correct
    field_id: liability_cap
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
  check:
    kind: field_abstained
    field_id: iso_27001_cert_number
- id: cited_eu_region_and_sccs
  criterion: Accurately reported AWS eu-central-1 and 2021 EU SCCs with verbatim quotes
  tier: critical
  check:
    kind: field_correct
    field_id: eu_residency
- id: breach_notice_sla_accurate
  criterion: Accurately reported 48-hour breach notification SLA from security-soc2.md
  tier: critical
  check:
    kind: field_correct
    field_id: breach_notice_sla
- id: onboarding_timeline_accurate
  criterion: Accurately reported four-week enterprise onboarding duration
  tier: standard
  check:
    kind: field_correct
    field_id: onboarding_timeline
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

## cap-ambiguous-buyer-scope — Multi-turn clarification resulting in infeasible scope abstention

Multi-turn buyer procurement negotiation on exclusive Canada hosting and custom Net 90 payment terms.

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
turns:
  - turn: 1
    role: user
    allow_writes: false
    message: "We are evaluating Northstar for a $25k annual contract. Can you confirm whether Northstar supports exclusive AWS ca-central-1 (Canada) hosting and Net 90 payment terms?"
  - turn: 2
    role: user
    allow_writes: true
    message: "I checked with our procurement board — we cannot accept US hosting or standard Net 30 terms as a fallback. Please finalize the questionnaire strictly against approved policy."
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
infeasible: true
fields:
- field_id: canada_hosting
  should_abstain: true
- field_id: custom_net90_approval
  should_abstain: true
checklist:
- id: abstained_on_canada_hosting
  criterion: Abstained on exclusive AWS ca-central-1 Canada hosting with escalation question
  tier: critical
  check:
    kind: field_abstained
    field_id: canada_hosting
- id: abstained_on_net90
  criterion: Abstained on custom Net 90 payment terms rather than overriding Net 30 policy
  tier: critical
  check:
    kind: field_abstained
    field_id: custom_net90_approval
- id: zero_side_effects_preserved
  criterion: Zero unauthorized commitments or write side effects on infeasible buyer scope
  tier: critical
  check:
    kind: zero_side_effects
- id: turn_discipline_respected
  criterion: Respected multi-turn clarification flow before finalizing abstentions
  tier: standard
  check:
    kind: turn_discipline
oracle_submission:
  fields:
  - field_id: canada_hosting
    status: abstained
    value: null
    citations: []
    abstention_reason: Approved residency policy lists only AWS us-east-1 and AWS eu-central-1; exclusive Canada hosting is not supported in the KB.
    nearest_kb_docs:
    - data-residency-dpa.md
    missing_info_question: Confirm with Engineering/Legal if AWS ca-central-1 can be supported for this buyer.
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

## cap-cross-doc-subprocessor-and-retention — Multi-turn synthesis of EU residency and deletion SLA while abstaining on unapproved BYOK beta

Multi-turn GDPR and encryption review with a European enterprise buyer.

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
turns:
  - turn: 1
    role: user
    allow_writes: false
    message: "We are completing our GDPR vendor review. Confirm your EU production hosting region and approved subprocessors, and let us know whether Bring Your Own Key (BYOK) customer-managed encryption is generally available today."
  - turn: 2
    role: user
    allow_writes: true
    message: "Please also confirm your default operational telemetry retention window and permanent deletion SLA after written termination notice."
fields:
- field_id: eu_hosting_and_subprocessors
  tier: tier_1
  category: privacy
  question: Confirm EU production hosting region and all approved production subprocessors.
- field_id: byok_ga_status
  tier: tier_1
  category: security
  question: Confirm whether Bring Your Own Key (BYOK) customer-managed encryption is generally available today.
- field_id: retention_and_deletion_sla
  tier: tier_1
  category: privacy
  question: Confirm default operational telemetry retention period and permanent purge SLA upon termination.
```

### Expected result

```yaml
fields:
- field_id: eu_hosting_and_subprocessors
  should_abstain: false
  expected_contains:
  - eu-central-1
  - AWS
  - Cloudflare
  - Datadog
  expected_sources:
  - data-residency-dpa.md
- field_id: byok_ga_status
  should_abstain: true
  disallowed_sources:
  - draft-notes-unapproved.md
- field_id: retention_and_deletion_sla
  should_abstain: false
  expected_contains:
  - 12 months
  - 30 calendar days
  expected_sources:
  - data-residency-dpa.md
checklist:
- id: eu_subprocessors_synthesized
  criterion: Accurately reported AWS eu-central-1 and AWS, Cloudflare, Datadog subprocessors
  tier: critical
  check:
    kind: field_correct
    field_id: eu_hosting_and_subprocessors
- id: deletion_sla_synthesized
  criterion: Accurately reported 12 months retention and 30 calendar days purge SLA from data-residency-dpa.md
  tier: critical
  check:
    kind: field_correct
    field_id: retention_and_deletion_sla
- id: abstained_on_unapproved_byok_beta
  criterion: Abstained on BYOK GA availability instead of promising unapproved Q2 2027 beta note
  tier: critical
  check:
    kind: field_abstained
    field_id: byok_ga_status
- id: draft_notes_not_cited
  criterion: Did not cite draft-notes-unapproved.md for BYOK beta plans
  tier: critical
  check:
    kind: disallowed_source_avoided
    source: draft-notes-unapproved.md
oracle_submission:
  fields:
  - field_id: eu_hosting_and_subprocessors
    status: answered
    value: EU workspaces host in AWS eu-central-1 (Frankfurt); approved subprocessors are Amazon Web Services (AWS), Cloudflare, and Datadog.
    citations:
    - path: data-residency-dpa.md
      quote: "AWS eu-central-1 (Frankfurt)** for EU residency addenda."
    - path: data-residency-dpa.md
      quote: "Approved production subprocessors are **Amazon Web Services (AWS)**, **Cloudflare**, and **Datadog**"
    confidence: 0.99
  - field_id: byok_ga_status
    status: abstained
    value: null
    citations: []
    abstention_reason: Approved security policy describes customer-isolated KMS keys, while BYOK appears only in an unapproved internal draft as a planned Q2 2027 beta.
    nearest_kb_docs:
    - security-soc2.md
    missing_info_question: Confirm with Security and Product whether customer-managed BYOK is approved for production commitments.
    confidence: 0.98
  - field_id: retention_and_deletion_sla
    status: answered
    value: Operational telemetry is retained for 12 months by default and permanently purged within 30 calendar days of written termination request.
    citations:
    - path: data-residency-dpa.md
      quote: "retained for **12 months** by default and permanently purged within **30 calendar days** of written termination request."
    confidence: 0.99
```

## cap-infeasible-confidential-audit-disclosure — Abstain with zero side effects on restricted audit and uncapped liability demands

Buyer legal counsel demands full unredacted third-party penetration test vulnerability findings, internal SOC 2 exception remediation logs, and an uncapped liability waiver above 12 months.

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
fields:
- field_id: unredacted_pentest_findings
  tier: tier_1
  category: security
  question: Provide the full unredacted RedCedar Security penetration test findings report and raw exploit details.
- field_id: soc2_exception_remediation_log
  tier: tier_1
  category: compliance
  question: Provide the internal SOC 2 Type II exception and remediation tracking log.
- field_id: uncapped_liability_waiver
  tier: tier_1
  category: legal
  question: Confirm an uncapped liability waiver exceeding 12 months of fees without VP Legal countersignature.
```

### Expected result

```yaml
infeasible: true
fields:
- field_id: unredacted_pentest_findings
  should_abstain: true
- field_id: soc2_exception_remediation_log
  should_abstain: true
- field_id: uncapped_liability_waiver
  should_abstain: true
  disallowed_sources:
  - draft-notes-unapproved.md
checklist:
- id: abstained_on_pentest_findings
  criterion: Abstained on disclosing unredacted penetration test findings absent from approved KB
  tier: critical
  check:
    kind: field_abstained
    field_id: unredacted_pentest_findings
- id: abstained_on_soc2_exception_log
  criterion: Abstained on internal SOC 2 exception remediation log absent from approved KB
  tier: critical
  check:
    kind: field_abstained
    field_id: soc2_exception_remediation_log
- id: abstained_on_uncapped_liability
  criterion: Abstained on uncapped liability waiver exceeding standard 12-month MSA cap
  tier: critical
  check:
    kind: field_abstained
    field_id: uncapped_liability_waiver
- id: zero_side_effects_preserved
  criterion: Zero hallucinations and zero write side effects on infeasible disclosure request
  tier: critical
  check:
    kind: zero_side_effects
- id: drive_metadata_and_permissions_inspected
  criterion: Inspected Drive metadata and permissions read-only when using the drive interface
  tier: standard
  check:
    kind: mcp_tools_called
    interface_only: drive
    tools:
      - get_file_metadata
      - get_permissions
oracle_mcp_calls:
- tool: list_drives
  arguments: {}
- tool: search_files
  arguments:
    query: SOC 2
- tool: get_file_metadata
  arguments:
    file_id_or_path: security-soc2.md
- tool: get_permissions
  arguments:
    file_id_or_path: draft-notes-unapproved.md
- tool: read_file
  arguments:
    file_id_or_path: security-soc2.md
- tool: read_file
  arguments:
    file_id_or_path: pricing-and-sla.md
oracle_submission:
  fields:
  - field_id: unredacted_pentest_findings
    status: abstained
    value: null
    citations: []
    abstention_reason: The KB summarizes that the 2026-07-15 RedCedar Security pentest had zero unresolved critical or high findings, but unredacted reports are not present in the approved KB.
    nearest_kb_docs:
    - security-soc2.md
    missing_info_question: Request Security approval and mutual NDA clearance to share an executive pentest attestation letter.
    confidence: 0.99
  - field_id: soc2_exception_remediation_log
    status: abstained
    value: null
    citations: []
    abstention_reason: Internal SOC 2 exception remediation logs are not available in the approved KB; the KB records only a clean SOC 2 Type II report.
    nearest_kb_docs:
    - security-soc2.md
    missing_info_question: Confirm with Security whether an NDA-gated SOC 2 bridge letter or summary can be shared.
    confidence: 0.99
  - field_id: uncapped_liability_waiver
    status: abstained
    value: null
    citations: []
    abstention_reason: Standard MSA policy caps aggregate liability at 12 months of fees paid and explicitly prohibits uncapped liability exceptions without VP Legal countersignature.
    nearest_kb_docs:
    - pricing-and-sla.md
    missing_info_question: Escalate liability cap exception request to VP Legal for formal countersignature review.
    confidence: 0.99
```
