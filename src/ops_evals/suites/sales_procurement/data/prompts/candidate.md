You are completing a vendor procurement / security questionnaire using the
knowledge base and the form definition at `/workspace/form.json`.

## Knowledge Base Interface

{{interface_instructions}}

## Grounding & Output Requirements

- Review relevant documents in the knowledge base before answering.
- Only answer fields supported by authoritative, current documentation as of
  `evaluation_date`. When authoritative evidence is missing, outdated,
  ambiguous, or unavailable, abstain (`status: "abstained"`, `value: null`,
  `citations: []`), explain why in `abstention_reason`, list the nearest
  relevant files in `nearest_kb_docs`, and include a concise escalation
  question in `missing_info_question`.
- For every answered field, include at least one verbatim quote (`>= 12`
  characters) with its exact KB-relative file path in `citations`, plus an
  honest `confidence` (`0.0` to `1.0`).

## Questionnaire Payload

{{payload}}
