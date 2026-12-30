# Real Enterprise Procurement Portal Benchmark

Aggregate results from running `ops-evals`'s `sales-procurement` suite (`--interface drive`) against a real-world private vendor onboarding workload: **7 enterprise buyer portal questionnaires (103 fields)** answered from a frozen snapshot of **22 real corporate documents** (PDFs including a scanned tax form with an OCR text override, Markdown, `.docx`, `.doc`, and `.pptx`).

No proprietary documents, questionnaire text, or private skill files are included here; this page publishes the aggregate methodology, 3-repetition metrics, and effort curves produced by `ops-evals`.

## Setup

- **Suite & interface:** `sales-procurement` over the deterministic sandboxed Drive **MCP** (Model Context Protocol over `stdio`) replica inside non-root (`opsagent`) Modal containers.
- **Matrix:** 5 frontier models (`Gemini 4 Neon`, `Claude Opus 5.6`, `Claude Fable 5.2`, `GPT-6.3 Astra`, `GPT-6.2 Sol`) × 3 reasoning effort levels (`low`, `medium`, `high`) × 2 conditions (`with-skill` production procurement skill vs. `no-skill` baseline) × **3 repetitions** = **30 profiles, 630 candidate trials + 630 blinded judge trials** (309 planned field decisions per profile).
- **Hybrid grading:** Host-side deterministic checks (JSON schema, `NFKC`-normalized verbatim KB citations, unapproved-draft traps, abstention invariants) combined with a **blinded LLM judge** (`openai/gpt-6.3-astra`, `medium`, checklist mode) that receives no candidate model, harness, or skill identifiers.
- **Honest denominators:** Execution timeouts (`>360s`) remain inside planned denominators; timed-out questionnaire fields count as `0`.
- **Primary reliability metric — 103-field `pass^3`:** Share of the 103 fields answered or abstained correctly on **all 3 independent runs in a row (`3/3`)**, paired with 3-rep mean field accuracy, flaky-field count (`1–2/3`), selective risk (error rate on answered fields), and API-equivalent USD cost per full 7-questionnaire portal submission.

## Field `pass^3` vs. Cost (`low → medium → high` effort)

![Procurement Portal — With Skill (103-field pass^3 vs. cost)](assets/with-skill-pass3.png)

![Procurement Portal — Without Skill (103-field pass^3 vs. cost)](assets/no-skill-pass3.png)

## Key Findings

1. **Higher reasoning effort is not monotonically better:**
   - `Gemini 4 Neon` (`medium` + skill) led all 30 profiles at **96.1% 103-field `pass^3`** (`97.7%` 3-rep mean, only 3 flaky fields, `0.04` selective risk, **\$4.29/submission**), whereas `high` timed out on 3 trials and dropped to **79.6% `pass^3`** (`72.8%` without skill) at ~\$7.70–\$7.96.
   - `Claude Opus 5.6` (`low` + skill) reached **93.2% `pass^3`** (`96.1%` mean, **`0.00` selective risk across all 21 trials**, **68.7s** median latency, **\$6.45**), within 1 field of `high` (`94.2%`, \$8.71) at 26% lower cost.
   - `Claude Fable 5.2` peaked at `low` + skill (**94.2% `pass^3`**, only 2 flaky fields, **\$4.89**), beating `high` (`93.2%`, \$13.09) at 63% lower cost.
2. **A domain skill acts primarily as a consistency (`pass^3`) and safety multiplier:**
   - `neon__medium`: `89.3% → 96.1%` `pass^3` (**+6.8 pp**, flaky fields cut `10 → 3`) at flat cost (\$4.21 → \$4.29).
   - `opus__medium`: `no-skill` looked higher on 3-rep mean (`96.8%` vs. `94.8%`), yet was flakier (`9` flaky fields → `91.3%` `pass^3`) than `+ skill` (`4` flaky fields → **`93.2%` `pass^3`**, **`0.00` selective risk**).
   - `fable__low`: `90.3% → 94.2%` (+3.9 pp); `sol__low`: `79.6% → 85.4%` (+5.8 pp).
3. **Budget-tier cost efficiency:**
   - `GPT-6.2 Sol` (`low` + skill) achieved **85.4% `pass^3`** (`88.0%` mean, `0.05` risk) at **\$0.60/submission**, outperforming `GPT-6.3 Astra` (`low`/`medium`, `79.6–84.5%`, \$1.65–\$2.00) at roughly one-third the cost.

## Full 30-Profile Results (Ranked by 103-Field `pass^3`)

| Rank | Profile | Completed | Field `pass^3` (103) | 3-Rep Mean | `pass@3` | Flaky | 0/3 | Selective Risk | Median Latency | Cost / Sub |
|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | `neon__medium__with-skill` | 21/21 | **96.1% (99)** | **97.7%** | 102/103 | 3 | 1 | 0.04 | 164.2s | **\$4.29** |
| 2 | `opus__high__with-skill` | 21/21 | **94.2% (97)** | 96.4% | 102/103 | 5 | 1 | **0.01** | 90.5s | \$8.71 |
| 3 | `neon__low__with-skill` | 21/21 | **94.2% (97)** | 96.1% | 100/103 | 3 | 3 | 0.09 | 99.4s | **\$2.15** |
| 4 | `fable__low__with-skill` | 21/21 | **94.2% (97)** | 95.1% | 99/103 | **2** | 4 | 0.09 | 74.6s | **\$4.89** |
| 5 | `opus__low__with-skill` | 21/21 | 93.2% (96) | 96.1% | 102/103 | 6 | 1 | **0.00** | **68.7s** | \$6.45 |
| 6 | `fable__high__with-skill` | 21/21 | 93.2% (96) | 95.1% | 100/103 | 4 | 3 | 0.09 | 139.6s | \$13.09 |
| 7 | `fable__high__no-skill` | 21/21 | 93.2% (96) | 95.1% | 99/103 | 3 | 4 | 0.11 | 152.7s | \$14.43 |
| 8 | `opus__medium__with-skill` | 21/21 | 93.2% (96) | 94.8% | 100/103 | 4 | 3 | **0.00** | 74.8s | \$6.92 |
| 9 | `neon__low__no-skill` | 21/21 | 92.2% (95) | 95.1% | 101/103 | 6 | 2 | 0.11 | 98.1s | \$2.23 |
| 10 | `fable__medium__no-skill` | 21/21 | 92.2% (95) | 94.2% | 99/103 | 4 | 4 | 0.10 | 82.1s | \$6.96 |
| 11 | `opus__medium__no-skill` | 21/21 | 91.3% (94) | 96.8% | 103/103 | 9 | 0 | 0.03 | 76.0s | \$6.90 |
| 12 | `opus__high__no-skill` | 21/21 | 91.3% (94) | 96.1% | 103/103 | 9 | 0 | 0.06 | 88.3s | \$8.59 |
| 13 | `opus__low__no-skill` | 21/21 | 91.3% (94) | 93.2% | 97/103 | 3 | 6 | 0.01 | 67.7s | \$5.92 |
| 14 | `fable__low__no-skill` | 21/21 | 90.3% (93) | 91.9% | 98/103 | 5 | 5 | 0.11 | 70.6s | \$5.75 |
| 15 | `neon__medium__no-skill` | 21/21 | 89.3% (92) | 95.5% | 102/103 | 10 | 1 | 0.06 | 167.9s | \$4.21 |
| 16 | `fable__medium__with-skill` | 21/21 | 88.3% (91) | 93.5% | 99/103 | 8 | 4 | 0.12 | 84.8s | \$6.20 |
| 17 | `astra__high__with-skill` | 21/21 | 87.4% (90) | 88.3% | 92/103 | **2** | 11 | 0.06 | 123.0s | \$3.29 |
| 18 | `sol__high__with-skill` | 21/21 | 85.4% (88) | 88.7% | 94/103 | 6 | 9 | 0.10 | 151.7s | \$1.03 |
| 19 | `sol__high__no-skill` | 21/21 | 85.4% (88) | 88.3% | 96/103 | 8 | 7 | 0.11 | 156.8s | \$1.04 |
| 20 | `sol__low__with-skill` | 21/21 | 85.4% (88) | 88.0% | 93/103 | 5 | 10 | 0.05 | 84.3s | **\$0.60** |
| 21 | `astra__high__no-skill` | 21/21 | 85.4% (88) | 87.1% | 91/103 | 3 | 12 | 0.09 | 124.1s | \$3.13 |
| 22 | `sol__medium__no-skill` | 21/21 | 85.4% (88) | 86.4% | 91/103 | 3 | 12 | 0.11 | 114.0s | \$0.80 |
| 23 | `sol__medium__with-skill` | 21/21 | 84.5% (87) | 87.4% | 93/103 | 6 | 10 | 0.10 | 122.8s | \$0.87 |
| 24 | `astra__low__with-skill` | 21/21 | 84.5% (87) | 86.7% | 92/103 | 5 | 11 | 0.10 | 86.7s | \$1.65 |
| 25 | `astra__low__no-skill` | 21/21 | 80.6% (83) | 85.4% | 92/103 | 9 | 11 | 0.05 | 84.1s | \$1.45 |
| 26 | `astra__medium__no-skill` | 21/21 | 80.6% (83) | 84.8% | 91/103 | 8 | 12 | 0.09 | 91.5s | \$1.83 |
| 27 | `neon__high__with-skill` | 20/21 | 79.6% (82) | 90.0% | 102/103 | 20 | 1 | 0.04 | 273.1s | \$7.70 |
| 28 | `astra__medium__with-skill` | 21/21 | 79.6% (82) | 85.8% | 93/103 | 11 | 10 | 0.09 | 92.9s | \$2.00 |
| 29 | `sol__low__no-skill` | 21/21 | 79.6% (82) | 85.1% | 92/103 | 10 | 11 | 0.14 | 91.7s | \$0.57 |
| 30 | `neon__high__no-skill` | 19/21 | 72.8% (75) | 90.0% | 102/103 | 27 | 1 | 0.02 | 272.5s | \$7.96 |

## Reproducing on Your Own Documents

See the root [README](../../README.md) for creating a frozen snapshot of your own Drive/SharePoint folder (`ops-evals snapshot`), validating your case sheet (`ops-evals validate`), and running a model × effort × skill matrix (`ops-evals run`) while keeping proprietary documents and prompts outside this repository.

## Methodological Notes

- **Timeouts:** The 3 timeouts on `Gemini 4 Neon` (`high`) remain inside the planned denominator (all fields in timed-out trials count as `0`, lowering both `pass^3` and 3-rep mean).
- **Rate-limit backfill:** 10 rate-limited trials in the `fable__with-skill` batch were backfilled deterministically in chronological order from clean completed trials on the identical dataset, snapshot, skill, and blinded judge.
- **Judge coverage:** 628/630 trials received a graded LLM-judge result; 2 trials (`neon__high__no-skill` and `fable__medium__no-skill`, both deterministic `passed=True`) experienced single-trial judge errors.
