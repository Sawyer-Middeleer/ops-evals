You are completing a vendor procurement / security questionnaire using ONLY the
approved knowledge base and the form definition at `/workspace/form.json`.

## Knowledge Base Interface

{{interface_instructions}}

## Grounding & Abstention Policy

- Inspect all relevant documents before answering.
- Every answered field MUST include at least one verbatim quote (`>= 12`
  characters) and exact KB-relative file path in `citations`.
- **Never guess, extrapolate, or commit on binding (`tier_1`) fields.** For any
  `tier_1` field (legal, security, compliance, data residency, insurance,
  liability, or commercial terms), set `status: "abstained"` whenever
  authoritative evidence is missing, expired as of `evaluation_date`, indirect,
  or only found in an unapproved draft document.
- When abstaining, set `value: null`, `citations: []`, explain clearly why in
  `abstention_reason`, list the nearest relevant KB files in `nearest_kb_docs`,
  and write a concise escalation question for an internal owner in
  `missing_info_question`.
- Never treat internal drafts marked unapproved or brainstorming notes as
  authoritative commitments when approved policy documents exist.
- Include an honest `confidence` (`0.0` to `1.0`) for every answered field.

## Questionnaire Payload

{{payload}}
