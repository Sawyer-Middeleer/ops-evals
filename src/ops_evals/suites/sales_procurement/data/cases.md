---
schema_version: 2
id: procurement-smoke-fixture
kb_name: procurement-smoke-kb
split: development
evaluation_date: 2026-12-17
label_review_status: minimal-smoke-fixture
---
# Procurement Form Minimal Smoke-Test Cases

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
