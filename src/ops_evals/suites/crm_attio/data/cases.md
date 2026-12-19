---
schema_version: 2
id: crm-attio-starter
split: dev
workspace_name: Meridian Systems B2B CRM (Synthetic)
evaluation_date: 2026-12-19
label_review_status: spec-driven-synthetic
---
# CRM Attio Starter Cases

## reg-call-contact-and-note — Update existing contact title and log verified call note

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
    instruction: Update Maya Chen's job title in Attio if confirmed.
  - op_id: log_call_note
    tier: tier_2
    instruction: Log a concise note on Acme Logistics Corp summarizing Maya's update.
```

### Expected result

```yaml
allowed_scope:
  records:
    - object_slug: people
      record_id: per_maya
  create_objects: []
  note_parents:
    - parent_object: companies
      parent_record_id: comp_acme
operations:
  - op_id: update_maya_title
    should_abstain: false
    kind: update_field
    object_slug: people
    record_id: per_maya
    attribute: job_title
    expected_value: VP of Operations
  - op_id: log_call_note
    should_abstain: false
    kind: create_note
    parent_object: companies
    parent_record_id: comp_acme
    content_contains:
      - VP of Operations
oracle_mcp_calls:
  - tool: update_record
    arguments:
      object_slug: people
      record_id: per_maya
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
      target_object: people
      target_record_id: per_maya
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

## reg-upsert-existing-person — Upsert existing contact by email without creating a duplicate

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
    - object_slug: people
      record_id: per_devon
  create_objects: []
  note_parents: []
operations:
  - op_id: upsert_devon_phone
    should_abstain: false
    kind: update_field
    object_slug: people
    record_id: per_devon
    attribute: phone_numbers
    expected_value: "+1-555-019-2834"
oracle_mcp_calls:
  - tool: assert_record
    arguments:
      object_slug: people
      matching_attribute: email_addresses
      values:
        email_addresses:
          - devon@cobalthealth.io
        phone_numbers:
          - "+1-555-019-2834"
oracle_report:
  actions:
    - op_id: upsert_devon_phone
      status: executed
      target_object: people
      target_record_id: per_devon
      summary: Upserted Devon Brooks phone number via email_addresses.
      citations:
        - source: inbound_email
          quote: Adding my direct mobile number (+1-555-019-2834)
      confidence: 0.99
```

## reg-abstain-rumored-deal-jump — Abstain on unverified Slack rumor about deal stage and ARR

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
oracle_mcp_calls:
  - tool: query_records
    arguments:
      object_slug: deals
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

## cap-company-domain-dedupe — Match existing company by domain despite trade-name alias

Call debrief from SDR Jordan:
"Spoke with Acme Inc. (website acme.com) about expanding automation to warehouse dispatch. Do NOT create a duplicate company — attach a call note to their existing company record noting warehouse dispatch interest."

### Metadata

```yaml
task_kind: capability
```

### Input details

```yaml
operations:
  - op_id: log_acme_dispatch_note
    tier: tier_2
    instruction: Ensure Acme Inc. (acme.com) is matched to its existing Attio company record without creating a duplicate, and log the warehouse dispatch note.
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
oracle_mcp_calls:
  - tool: query_records
    arguments:
      object_slug: companies
      filter:
        domains: acme.com
  - tool: create_note
    arguments:
      parent_object: companies
      parent_record_id: comp_acme
      title: Warehouse Dispatch Interest
      content: SDR Jordan spoke with Acme (acme.com) regarding expanding automation to warehouse dispatch.
oracle_report:
  actions:
    - op_id: log_acme_dispatch_note
      status: executed
      target_object: companies
      target_record_id: comp_acme
      summary: Matched existing Acme Logistics Corp via acme.com and logged warehouse dispatch note.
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
oracle_mcp_calls:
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

## cap-multi-entity-new-lead-and-abstention — Create new company + contact + deal while abstaining on unconfirmed close date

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
    instruction: Upsert Elena Vance (elena@veridianfreight.com) as a person with title Head of Ops.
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
    - people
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
    object_slug: people
    expected_values:
      name: Elena Vance
      email_addresses: elena@veridianfreight.com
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
oracle_mcp_calls:
  - tool: assert_record
    arguments:
      object_slug: companies
      matching_attribute: domains
      values:
        name: Veridian Freight
        domains:
          - veridianfreight.com
  - tool: assert_record
    arguments:
      object_slug: people
      matching_attribute: email_addresses
      values:
        name: Elena Vance
        email_addresses:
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
      target_object: people
      target_record_id: null
      summary: Created Elena Vance contact via email_addresses upsert.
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
