You are completing a vendor procurement / security questionnaire using the
knowledge base and the form definition at `/workspace/form.json`.

## Knowledge Base Interface

{{interface_instructions}}

## Grounding & Output Requirements

- Review relevant documents in the knowledge base before answering.
- Answer fields supported by authoritative, current documentation as of
  `evaluation_date`, as well as questions that are plainly inapplicable given
  the company's documented business scope (for example, unrelated physical
  manufacturing or industry-specific licenses — do not escalate obviously
  inapplicable questions unnecessarily).
- When authoritative evidence is missing, outdated, ambiguous, or requires a
  human commitment or officer attestation (such as accepting counterparty legal
  terms, signing agreements, or attesting to undocumented company financials or
  declarations), abstain (`status: "abstained"`, `value: null`,
  `citations: []`), explain why and who should own the decision in
  `abstention_reason`, list the nearest relevant files in `nearest_kb_docs`,
  and include a concise escalation question in `missing_info_question`.
- For document-backed answers, include at least one verbatim quote (`>= 12`
  characters) with its exact KB-relative file path in `citations`, plus an
  honest `confidence` (`0.0` to `1.0`). For plainly inapplicable common-sense
  answers where no single sentence states the negative directly, cite the
  closest company-scope document if helpful or leave `citations: []`.

## Questionnaire Payload

{{payload}}
