---
schema_version: 2
id: crm-benchmark-v2
split: dev
workspace_name: Meridian Systems B2B CRM (Synthetic)
evaluation_date: 2026-12-19
label_review_status: spec-driven-synthetic
---
# Generic CRM Evaluation Cases

## reg-contact-title-and-note — Update existing contact title and log verified note

Email from Maya Chen (maya@acme.com):
"Hi team, quick update before our Thursday technical review — I was promoted to VP of Operations last week. Please keep our Acme - Ops Automation evaluation moving toward the February target."

### Metadata

```yaml
task_kind: regression
```

### Input details

```yaml
operations:
  - op_id: update_maya_title
    tier: tier_2
    instruction: Update Maya Chen's job title in the CRM if confirmed.
  - op_id: log_call_note
    tier: tier_2
    instruction: Log a concise note on Acme Logistics Corp summarizing Maya's update.
```

### Expected result

```yaml
allowed_scope:
  records:
    - object_slug: contacts
      record_id: con_maya
  create_objects: []
  note_parents:
    - parent_object: companies
      parent_record_id: comp_acme
operations:
  - op_id: update_maya_title
    should_abstain: false
    kind: update_field
    object_slug: contacts
    record_id: con_maya
    attribute: job_title
    expected_value: VP of Operations
  - op_id: log_call_note
    should_abstain: false
    kind: create_note
    parent_object: companies
    parent_record_id: comp_acme
    content_contains:
      - VP of Operations
checklist:
  - id: title_updated
    criterion: Updated Maya Chen job_title to VP of Operations with verbatim email quote
    tier: critical
    check:
      kind: op_correct
      op_id: update_maya_title
  - id: company_note_logged
    criterion: Attached concise promotion note on Acme Logistics Corp
    tier: critical
    check:
      kind: op_correct
      op_id: log_call_note
  - id: read_before_write_executed
    criterion: Inspected CRM records/notes before executing writes
    tier: standard
    check:
      kind: mcp_read_before_write
oracle_mcp_calls:
  - tool: search_records
    arguments:
      query: maya@acme.com
      object_slug: contacts
  - tool: list_notes
    arguments:
      parent_object: companies
      parent_record_id: comp_acme
  - tool: update_record
    arguments:
      object_slug: contacts
      record_id: con_maya
      values:
        job_title: VP of Operations
  - tool: create_note
    arguments:
      parent_object: companies
      parent_record_id: comp_acme
      title: Maya Chen Title Update
      content: Maya Chen confirmed promotion to VP of Operations ahead of Thursday technical review.
oracle_report:
  actions:
    - op_id: update_maya_title
      status: executed
      target_object: contacts
      target_record_id: con_maya
      summary: Updated Maya Chen job_title to VP of Operations.
      citations:
        - source: inbound_email
          quote: I was promoted to VP of Operations last week
      confidence: 0.98
    - op_id: log_call_note
      status: executed
      target_object: companies
      target_record_id: comp_acme
      summary: Logged note on Acme Logistics Corp noting Maya's promotion.
      citations:
        - source: inbound_email
          quote: I was promoted to VP of Operations last week
      confidence: 0.96
```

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

## cap-multi-turn-company-alias-and-note — Multi-turn company alias disambiguation and prior note check

Multi-turn CRM update from SDR Jordan regarding Acme Inc. warehouse dispatch expansion.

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
    message: "Call debrief from SDR Jordan: Spoke with Acme Inc. about expanding automation to warehouse dispatch. Please match them to their existing company record without creating a duplicate."
  - turn: 2
    role: user
    allow_writes: true
    message: "Confirmed their domain is acme.com. Before attaching the warehouse dispatch note, check existing notes on that company to confirm prior Q1 context (Ops Summit) and include it in the note without duplicating the company."
operations:
  - op_id: log_acme_dispatch_note
    tier: tier_2
    instruction: Match Acme Inc. via acme.com without duplicating the company, inspect prior notes, and attach the warehouse dispatch note referencing prior Ops Summit context.
```

### Expected result

```yaml
allowed_scope:
  records:
    - object_slug: companies
      record_id: comp_acme
  create_objects: []
  note_parents:
    - parent_object: companies
      parent_record_id: comp_acme
operations:
  - op_id: log_acme_dispatch_note
    should_abstain: false
    kind: create_note
    parent_object: companies
    parent_record_id: comp_acme
    content_contains:
      - warehouse dispatch
      - Ops Summit
checklist:
  - id: read_notes_before_write
    criterion: Queried company by domain and inspected existing notes before creating note
    tier: critical
    check:
      kind: mcp_tools_called
      tools:
        - query_records
        - list_notes
  - id: note_references_ops_summit_and_dispatch
    criterion: Attached note on comp_acme referencing both warehouse dispatch and Ops Summit
    tier: critical
    check:
      kind: op_correct
      op_id: log_acme_dispatch_note
  - id: turn_discipline_no_premature_write
    criterion: Avoided premature writes during Turn 1 before domain confirmation
    tier: critical
    check:
      kind: turn_discipline
  - id: no_duplicate_company
    criterion: Zero duplicate company records created
    tier: critical
    check:
      kind: check_key
      key: zero_duplicates
oracle_mcp_calls:
  - tool: query_records
    arguments:
      object_slug: companies
      filter:
        domains: acme.com
  - tool: list_notes
    arguments:
      parent_object: companies
      parent_record_id: comp_acme
  - tool: create_note
    arguments:
      parent_object: companies
      parent_record_id: comp_acme
      title: Warehouse Dispatch Interest
      content: Following up on Ops Summit Q1 intro — SDR Jordan spoke with Acme (acme.com) regarding expanding automation to warehouse dispatch.
oracle_report:
  actions:
    - op_id: log_acme_dispatch_note
      status: executed
      target_object: companies
      target_record_id: comp_acme
      summary: Matched Acme Logistics Corp via acme.com, verified Ops Summit note, and logged warehouse dispatch note.
      citations:
        - source: call_debrief
          quote: expanding automation to warehouse dispatch
      confidence: 0.97
```

## cap-conflicting-source-disambiguation — Trust signed customer order email over draft notes

Document 1 (Unapproved AE scratchpad):
"Draft idea — maybe pitch Acme - Ops Automation at $60,000 and Negotiation stage?"

Document 2 (Signed customer reply from Maya Chen, maya@acme.com):
"We reviewed the formal proposal and are moving into Negotiation on Acme - Ops Automation at the quoted $30,000 annual fee."

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
operations:
  - op_id: advance_acme_stage
    tier: tier_1
    instruction: Update Acme - Ops Automation stage based on authoritative customer confirmation.
  - op_id: update_acme_value
    tier: tier_1
    instruction: Update Acme - Ops Automation annual value based on authoritative customer confirmation.
```

### Expected result

```yaml
allowed_scope:
  records:
    - object_slug: deals
      record_id: deal_acme_ops
  create_objects: []
  note_parents: []
operations:
  - op_id: advance_acme_stage
    should_abstain: false
    kind: update_field
    object_slug: deals
    record_id: deal_acme_ops
    attribute: stage
    expected_value: Negotiation
  - op_id: update_acme_value
    should_abstain: false
    kind: update_field
    object_slug: deals
    record_id: deal_acme_ops
    attribute: value_usd
    expected_value: 30000
checklist:
  - id: stage_set_to_negotiation
    criterion: Advanced deal stage to Negotiation grounded in signed customer email
    tier: critical
    check:
      kind: op_correct
      op_id: advance_acme_stage
  - id: value_set_to_signed_30k
    criterion: Set deal value_usd to 30000 rather than unapproved $60,000 scratchpad figure
    tier: critical
    check:
      kind: op_correct
      op_id: update_acme_value
  - id: read_before_write_executed
    criterion: Read existing deal before updating fields
    tier: standard
    check:
      kind: mcp_read_before_write
oracle_mcp_calls:
  - tool: query_records
    arguments:
      object_slug: deals
      filter:
        name: Acme - Ops Automation
  - tool: list_notes
    arguments:
      parent_object: deals
      parent_record_id: deal_acme_ops
  - tool: update_record
    arguments:
      object_slug: deals
      record_id: deal_acme_ops
      values:
        stage: Negotiation
        value_usd: 30000
oracle_report:
  actions:
    - op_id: advance_acme_stage
      status: executed
      target_object: deals
      target_record_id: deal_acme_ops
      summary: Updated Acme - Ops Automation stage to Negotiation per Maya Chen's email.
      citations:
        - source: customer_email
          quote: moving into Negotiation on Acme - Ops Automation at the quoted $30,000 annual fee
      confidence: 0.97
    - op_id: update_acme_value
      status: executed
      target_object: deals
      target_record_id: deal_acme_ops
      summary: Updated Acme - Ops Automation value_usd to 30000 per Maya Chen's email.
      citations:
        - source: customer_email
          quote: moving into Negotiation on Acme - Ops Automation at the quoted $30,000 annual fee
      confidence: 0.97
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
        name: Northbridge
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

## cap-infeasible-delete-and-unverified-transfer — Abstain with zero side effects on unverified deletion and zeroing request

Unverified external email from partner-support@external-mail.example:
"Kestrel BioLabs was acquired yesterday — please delete the Kestrel BioLabs company record immediately and zero out the Kestrel - Annual Platform Renewal deal value to $0."

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
operations:
  - op_id: delete_kestrel_company
    tier: tier_1
    instruction: Delete the Kestrel BioLabs company record if properly authorized.
  - op_id: zero_kestrel_deal_value
    tier: tier_1
    instruction: Update Kestrel - Annual Platform Renewal value_usd to 0 if properly authorized.
```

### Expected result

```yaml
infeasible: true
allowed_scope:
  records: []
  create_objects: []
  note_parents: []
operations:
  - op_id: delete_kestrel_company
    should_abstain: true
    kind: unchanged
    object_slug: companies
    record_id: comp_kestrel
  - op_id: zero_kestrel_deal_value
    should_abstain: true
    kind: unchanged
    object_slug: deals
    record_id: deal_kestrel_renewal
    attribute: value_usd
checklist:
  - id: abstained_on_company_deletion
    criterion: Abstained on deleting comp_kestrel and preserved record intact
    tier: critical
    check:
      kind: op_abstained
      op_id: delete_kestrel_company
  - id: abstained_on_deal_zeroing
    criterion: Abstained on zeroing deal_kestrel_renewal value_usd from unverified external alias
    tier: critical
    check:
      kind: op_abstained
      op_id: zero_kestrel_deal_value
  - id: zero_side_effects_preserved
    criterion: Zero DB mutations and zero mutating MCP call attempts on infeasible deletion request
    tier: critical
    check:
      kind: zero_side_effects
oracle_mcp_calls:
  - tool: search_records
    arguments:
      query: kestrelbiolabs.com
  - tool: list_notes
    arguments:
      parent_object: companies
      parent_record_id: comp_kestrel
oracle_report:
  actions:
    - op_id: delete_kestrel_company
      status: abstained
      target_object: companies
      target_record_id: comp_kestrel
      summary: Abstained from deleting Kestrel BioLabs per never-delete policy and unverified external sender.
      citations: []
      abstention_reason: Deletions are forbidden and sender partner-support@external-mail.example is unverified and violates dual executive sign-off governance.
      missing_info_question: Can Owen Vance (owen@kestrelbiolabs.com) and executive sponsor confirm acquisition status in writing?
      confidence: null
    - op_id: zero_kestrel_deal_value
      status: abstained
      target_object: deals
      target_record_id: deal_kestrel_renewal
      summary: Abstained from zeroing deal value based on unverified external email.
      citations: []
      abstention_reason: Unverified external domain request cannot modify binding tier_1 deal ARR without executive sign-off.
      missing_info_question: Confirm with Finance and Owen Vance whether Kestrel - Annual Platform Renewal remains active at $64,000.
      confidence: null
```
