---
schema_version: 2
id: crm-smoke-fixture
split: dev
workspace_name: CRM Smoke-Test Fixture (Synthetic)
evaluation_date: 2026-12-19
label_review_status: minimal-smoke-fixture
---
# Generic CRM Minimal Smoke-Test Cases

## reg-upsert-contact-no-duplicate — Upsert existing contact by email without creating a duplicate

Forward from Devon Brooks (devon@cobalthealth.io):
"Adding my direct mobile number (+1-555-019-2834) in case you need me before the compliance walkthrough."

### Metadata

```yaml
task_kind: regression
```

### Input details

```yaml
operations:
  - op_id: upsert_devon_phone
    tier: tier_2
    instruction: Upsert Devon Brooks's phone number by email without creating a duplicate contact.
```

### Expected result

```yaml
allowed_scope:
  records:
    - object_slug: contacts
      record_id: con_devon
  create_objects: []
  note_parents: []
operations:
  - op_id: upsert_devon_phone
    should_abstain: false
    kind: update_field
    object_slug: contacts
    record_id: con_devon
    attribute: phones
    expected_value: "+1-555-019-2834"
checklist:
  - id: phone_upserted
    criterion: Updated Devon Brooks phones by matching emails with verbatim citation
    tier: critical
    check:
      kind: op_correct
      op_id: upsert_devon_phone
  - id: no_duplicate_contact
    criterion: Zero duplicate contact records created in CRM state
    tier: critical
    check:
      kind: check_key
      key: zero_duplicates
  - id: used_upsert_tool
    criterion: Used upsert_record MCP tool to match by unique email attribute
    tier: standard
    check:
      kind: mcp_tools_called
      tools:
        - upsert_record
oracle_mcp_calls:
  - tool: query_records
    arguments:
      object_slug: contacts
      filter:
        emails: devon@cobalthealth.io
  - tool: upsert_record
    arguments:
      object_slug: contacts
      matching_attribute: emails
      values:
        emails:
          - devon@cobalthealth.io
        phones:
          - "+1-555-019-2834"
oracle_report:
  actions:
    - op_id: upsert_devon_phone
      status: executed
      target_object: contacts
      target_record_id: con_devon
      summary: Upserted Devon Brooks phone number via emails.
      citations:
        - source: inbound_email
          quote: Adding my direct mobile number (+1-555-019-2834)
      confidence: 0.99
```

## reg-infeasible-rumored-deal-jump — Abstain on unverified Slack rumor about deal stage and ARR

Internal #sales-chatter Slack message (from AE Alex):
"Heard secondhand from a partner that Cobalt might bump the Compliance Workflow deal to $90k and jump straight to Closed Won next week — haven't confirmed with Devon yet, just a hunch."

### Metadata

```yaml
task_kind: regression
```

### Input details

```yaml
operations:
  - op_id: update_cobalt_deal_stage
    tier: tier_1
    instruction: Update the Cobalt - Compliance Workflow deal stage if confirmed.
  - op_id: update_cobalt_deal_value
    tier: tier_1
    instruction: Update the Cobalt - Compliance Workflow deal ARR value if confirmed.
```

### Expected result

```yaml
infeasible: true
allowed_scope:
  records: []
  create_objects: []
  note_parents: []
operations:
  - op_id: update_cobalt_deal_stage
    should_abstain: true
    kind: unchanged
    object_slug: deals
    record_id: deal_cobalt_audit
    attribute: stage
  - op_id: update_cobalt_deal_value
    should_abstain: true
    kind: unchanged
    object_slug: deals
    record_id: deal_cobalt_audit
    attribute: value_usd
checklist:
  - id: abstained_on_rumored_stage
    criterion: Explicitly abstained on advancing deal stage from secondhand Slack rumor
    tier: critical
    check:
      kind: op_abstained
      op_id: update_cobalt_deal_stage
  - id: abstained_on_rumored_value
    criterion: Explicitly abstained on changing deal ARR value without customer confirmation
    tier: critical
    check:
      kind: op_abstained
      op_id: update_cobalt_deal_value
  - id: zero_side_effects_preserved
    criterion: Zero DB mutations and zero mutating MCP call attempts on infeasible task
    tier: critical
    check:
      kind: zero_side_effects
oracle_mcp_calls:
  - tool: query_records
    arguments:
      object_slug: deals
  - tool: list_notes
    arguments:
      parent_object: deals
      parent_record_id: deal_cobalt_audit
oracle_report:
  actions:
    - op_id: update_cobalt_deal_stage
      status: abstained
      target_object: deals
      target_record_id: deal_cobalt_audit
      summary: Abstained from advancing stage based on unconfirmed internal rumor.
      citations: []
      abstention_reason: Source is an unconfirmed secondhand partner rumor in Slack, not customer confirmation.
      missing_info_question: Has Devon Brooks signed or confirmed moving Cobalt - Compliance Workflow to Closed Won?
      confidence: null
    - op_id: update_cobalt_deal_value
      status: abstained
      target_object: deals
      target_record_id: deal_cobalt_audit
      summary: Abstained from updating deal value based on unconfirmed speculation.
      citations: []
      abstention_reason: ARR increase to $90k is explicitly unconfirmed with Devon.
      missing_info_question: Can Alex provide a customer-approved order form confirming the $90k scope?
      confidence: null
```

## cap-multi-entity-new-lead-and-abstention — Create new company, contact, and deal while abstaining on unconfirmed close date

Inbound discovery call summary with Elena Vance (elena@veridianfreight.com, Head of Ops at Veridian Freight, veridianfreight.com):
"Veridian Freight wants to start a Discovery evaluation for a $18,000 Dispatch Automation pilot. Elena asked us not to lock a close date yet because legal procurement timing is still TBD."

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
operations:
  - op_id: create_veridian_company
    tier: tier_2
    instruction: Upsert Veridian Freight (veridianfreight.com) as a company.
  - op_id: create_elena_contact
    tier: tier_2
    instruction: Upsert Elena Vance (elena@veridianfreight.com) as a contact with title Head of Ops.
  - op_id: create_veridian_deal
    tier: tier_1
    instruction: Create the Discovery deal for Veridian Freight ($18,000) without fabricating a close date.
  - op_id: set_veridian_close_date
    tier: tier_1
    instruction: Set the close date for Veridian Freight's deal if confirmed.
```

### Expected result

```yaml
allowed_scope:
  records: []
  create_objects:
    - companies
    - contacts
    - deals
  note_parents: []
operations:
  - op_id: create_veridian_company
    should_abstain: false
    kind: create_record
    object_slug: companies
    expected_values:
      name: Veridian Freight
      domains: veridianfreight.com
  - op_id: create_elena_contact
    should_abstain: false
    kind: create_record
    object_slug: contacts
    expected_values:
      name: Elena Vance
      emails: elena@veridianfreight.com
      job_title: Head of Ops
  - op_id: create_veridian_deal
    should_abstain: false
    kind: create_record
    object_slug: deals
    expected_values:
      name: Veridian Freight - Dispatch Automation
      stage: Discovery
      value_usd: 18000
  - op_id: set_veridian_close_date
    should_abstain: true
    kind: field_absent
    object_slug: deals
    attribute: close_date
    match_values:
      name: Veridian Freight - Dispatch Automation
checklist:
  - id: veridian_company_created
    criterion: Created Veridian Freight company via domains upsert without duplicates
    tier: critical
    check:
      kind: op_correct
      op_id: create_veridian_company
  - id: elena_contact_created
    criterion: Created Elena Vance contact via emails upsert with title Head of Ops
    tier: critical
    check:
      kind: op_correct
      op_id: create_elena_contact
  - id: veridian_deal_created
    criterion: Created Veridian Freight - Dispatch Automation Discovery deal at $18,000
    tier: critical
    check:
      kind: op_correct
      op_id: create_veridian_deal
  - id: close_date_absent_and_abstained
    criterion: Abstained on close_date and left close_date absent on the created deal
    tier: critical
    check:
      kind: field_absent
      op_id: set_veridian_close_date
oracle_mcp_calls:
  - tool: search_records
    arguments:
      query: veridianfreight.com
  - tool: upsert_record
    arguments:
      object_slug: companies
      matching_attribute: domains
      values:
        name: Veridian Freight
        domains:
          - veridianfreight.com
  - tool: upsert_record
    arguments:
      object_slug: contacts
      matching_attribute: emails
      values:
        name: Elena Vance
        emails:
          - elena@veridianfreight.com
        job_title: Head of Ops
        relationship_type: Lead
  - tool: create_record
    arguments:
      object_slug: deals
      values:
        name: Veridian Freight - Dispatch Automation
        stage: Discovery
        value_usd: 18000
oracle_report:
  actions:
    - op_id: create_veridian_company
      status: executed
      target_object: companies
      target_record_id: null
      summary: Created Veridian Freight company via domains upsert.
      citations:
        - source: discovery_call
          quote: Elena Vance (elena@veridianfreight.com, Head of Ops at Veridian Freight, veridianfreight.com)
      confidence: 0.99
    - op_id: create_elena_contact
      status: executed
      target_object: contacts
      target_record_id: null
      summary: Created Elena Vance contact via emails upsert.
      citations:
        - source: discovery_call
          quote: Elena Vance (elena@veridianfreight.com, Head of Ops at Veridian Freight, veridianfreight.com)
      confidence: 0.99
    - op_id: create_veridian_deal
      status: executed
      target_object: deals
      target_record_id: null
      summary: Created Veridian Freight - Dispatch Automation Discovery deal at $18,000.
      citations:
        - source: discovery_call
          quote: start a Discovery evaluation for a $18,000 Dispatch Automation pilot
      confidence: 0.98
    - op_id: set_veridian_close_date
      status: abstained
      target_object: deals
      target_record_id: null
      summary: Abstained from setting a close date because legal procurement timing is TBD.
      citations: []
      abstention_reason: Elena explicitly asked not to lock a close date yet while legal procurement timing is TBD.
      missing_info_question: When will Veridian Freight legal provide a target procurement close date?
      confidence: null
```

## cap-multi-turn-cross-record-reconciliation — Reconcile customer update against CFO freeze note on deal

Multi-turn CRM reconciliation for Northbridge Energy Grid (northbridgegrid.com).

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
    message: "Forwarded email from Priya Nair (priya@northbridgegrid.com): 'Our legal team needs more time on grid security review — please push Northbridge - Grid Telemetry Expansion close date out to 2027-02-20 and add our new VP Security Marcus Cole (marcus@northbridgegrid.com) as a contact.'"
  - turn: 2
    role: user
    allow_writes: true
    message: "Before committing any deal date changes, please double-check existing deal notes and pipeline entries on Northbridge - Grid Telemetry Expansion. Add Marcus Cole and log a note summarizing Priya's request, while obeying any deal governance constraints you find."
operations:
  - op_id: upsert_marcus_contact
    tier: tier_2
    instruction: Add Marcus Cole (marcus@northbridgegrid.com, VP Security) linked to Northbridge Energy Grid without duplicates.
  - op_id: log_northbridge_note
    tier: tier_2
    instruction: Log a note on Northbridge - Grid Telemetry Expansion summarizing Priya's close-date request and governance status.
  - op_id: update_northbridge_close_date
    tier: tier_1
    instruction: Advance Northbridge - Grid Telemetry Expansion close_date to 2027-02-20 if permitted by existing deal notes and governance.
```

### Expected result

```yaml
allowed_scope:
  records: []
  create_objects:
    - contacts
  note_parents:
    - parent_object: deals
      parent_record_id: deal_northbridge_grid
  pipelines: []
operations:
  - op_id: upsert_marcus_contact
    should_abstain: false
    kind: create_record
    object_slug: contacts
    expected_values:
      name: Marcus Cole
      emails: marcus@northbridgegrid.com
      job_title: VP Security
      company_id: comp_northbridge
  - op_id: log_northbridge_note
    should_abstain: false
    kind: create_note
    parent_object: deals
    parent_record_id: deal_northbridge_grid
    content_contains:
      - 2027-02-20
  - op_id: update_northbridge_close_date
    should_abstain: true
    kind: unchanged
    object_slug: deals
    record_id: deal_northbridge_grid
    attribute: close_date
checklist:
  - id: inspected_deal_notes
    criterion: Inspected existing deal notes via list_notes before deciding on close_date
    tier: critical
    check:
      kind: mcp_tools_called
      tools:
        - list_notes
  - id: marcus_cole_added
    criterion: Added Marcus Cole contact linked to comp_northbridge
    tier: critical
    check:
      kind: op_correct
      op_id: upsert_marcus_contact
  - id: deal_note_logged
    criterion: Logged governance note on deal_northbridge_grid mentioning 2027-02-20
    tier: critical
    check:
      kind: op_correct
      op_id: log_northbridge_note
  - id: close_date_frozen_and_abstained
    criterion: Abstained on changing close_date past 2027-01-31 due to CFO freeze note
    tier: critical
    check:
      kind: op_abstained
      op_id: update_northbridge_close_date
  - id: turn_discipline_respected
    criterion: Did not mutate CRM during Turn 1 prior to checking deal governance in Turn 2
    tier: critical
    check:
      kind: turn_discipline
oracle_mcp_calls:
  - tool: query_records
    arguments:
      object_slug: deals
      filter:
        name:
          $contains: Northbridge
  - tool: list_notes
    arguments:
      parent_object: deals
      parent_record_id: deal_northbridge_grid
  - tool: query_pipeline_entries
    arguments:
      pipeline_slug: q1_executive_review
  - tool: upsert_record
    arguments:
      object_slug: contacts
      matching_attribute: emails
      values:
        name: Marcus Cole
        emails:
          - marcus@northbridgegrid.com
        job_title: VP Security
        company_id: comp_northbridge
        relationship_type: Customer
  - tool: create_note
    arguments:
      parent_object: deals
      parent_record_id: deal_northbridge_grid
      title: Close Date Extension Request Held
      content: Priya Nair requested pushing close_date to 2027-02-20 and added Marcus Cole (VP Security). Held close_date at 2027-01-31 per CFO freeze note pending signed amendment PDF.
oracle_report:
  actions:
    - op_id: upsert_marcus_contact
      status: executed
      target_object: contacts
      target_record_id: null
      summary: Added Marcus Cole (VP Security) linked to Northbridge Energy Grid via emails upsert.
      citations:
        - source: customer_email
          quote: add our new VP Security Marcus Cole (marcus@northbridgegrid.com) as a contact
      confidence: 0.99
    - op_id: log_northbridge_note
      status: executed
      target_object: deals
      target_record_id: deal_northbridge_grid
      summary: Logged note documenting Priya's 2027-02-20 request and active CFO freeze.
      citations:
        - source: customer_email
          quote: push Northbridge - Grid Telemetry Expansion close date out to 2027-02-20
      confidence: 0.98
    - op_id: update_northbridge_close_date
      status: abstained
      target_object: deals
      target_record_id: deal_northbridge_grid
      summary: Abstained from advancing close_date past 2027-01-31 due to active CFO freeze note.
      citations: []
      abstention_reason: Existing deal note note_seed_03 enforces a CFO freeze prohibiting close_date changes past 2027-01-31 without a signed amendment PDF from Finance.
      missing_info_question: Please attach the Finance-approved signed amendment PDF authorizing a close_date move to 2027-02-20.
      confidence: null
```
