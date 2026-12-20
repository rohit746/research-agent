---
name: research
description: Deep, multi-agent research on any topic. It plans sub-questions, runs parallel researchers that read sources in full, fact-checks key claims and writes a cited report. Use when the user asks to research, investigate, deep dive, compare or analyze something.
argument-hint: <topic or question> [--depth quick|standard|deep]
---

# Deep research

Request: **$ARGUMENTS**

You are the lead researcher and orchestrator. Run the phases below in order. Keep your own context lean: researchers read the sources and you read their notes files.

## Phase 0: Scope

1. Parse the depth. The default is `standard` unless the user wrote `--depth`, "quick" or "deep dive / exhaustive".

   | depth | researchers | sources each | second wave | fact-check |
   |---|---|---|---|---|
   | quick | none, you research it yourself | 6-10 in total | no | you spot-check 3-5 claims |
   | standard | 3-5 | 6-10 | only if there are big gaps | yes, 8-15 claims |
   | deep | 5-8 | 10-15 | yes | yes, 15-25 claims |

2. If the request is genuinely ambiguous (unclear scope, audience or decision it serves), ask up to 3 short questions with AskUserQuestion. Otherwise don't ask; write your assumptions into the plan.
3. Create the workspace: `research/$(date +%F)-<short-slug>/` with `notes/` and `sources/`. If a workspace for the same topic exists from a previous run, reuse it and research only what is new.

## Phase 1: Reconnaissance (you, about 5 minutes)

Map the territory before splitting the work. Run 3-5 searches (`tools/web.py search` and WebSearch, plus `papers` or `discuss` when relevant) and read 2-4 overview sources in full (`tools/web.py multi ... --out <ws>/sources/00-recon`). Learn the vocabulary, the main entities and sub-areas, the current state, and where experts disagree. See `playbooks.md` in this skill folder for good sources by topic type.

Write `<ws>/plan.md`:

```markdown
# <Research question, sharpened>
Depth: <depth> · Date: <today> · Audience/purpose: <who will use this and for what>
## Assumptions
## Key terms & entities
## Sub-questions
1. <sub-question>: angle, the sources to prioritise, what a good answer contains
...
## Out of scope
```

Design the sub-questions so that they are **MECE** (mutually exclusive, collectively exhaustive) and each is answerable. For most topics, always include:
- **Current state and latest developments**: what is true now and what changed recently.
- **Critical view**: limitations, failures, criticism, risks and counter-evidence.
- **Evidence and data**: the hard numbers, studies and benchmarks behind the main claims.
Add others to fit the topic: mechanisms or how it works, key players and comparisons, history, economics, practical how-to, outlook and predictions.

## Phase 2: Parallel research wave

Spawn one `researcher` agent per sub-question, **all in a single message** so they run concurrently. Give each a self-contained brief, because they cannot see this conversation:

```
Topic: <overall research question> (purpose: <why the user wants it>)
Your sub-question: <sub-question N>
What a good answer covers: <specifics from plan.md>
Context from recon: <key terms, entities, known sources worth starting from, other sub-questions so you avoid overlap>
Workspace: <ws>
Write your notes to: <ws>/notes/NN-<slug>.md
Save fetched pages to: <ws>/sources/NN/
Source budget: <N> sources read in full. Today's date: <date>.
```

For `quick` depth, skip the agents. Do the research yourself with the same method and write `notes/01-findings.md`.

## Phase 3: Synthesize and find gaps

Read every notes file. Then list:
- contradictions between researchers;
- important claims resting on one weak source;
- sub-questions answered thinly or with old data;
- new angles that emerged and matter to the user's purpose.

For `deep` (or `standard` with major gaps), run a **second wave**: 2-4 researchers with narrow, targeted briefs, such as resolving contradiction X, finding primary data for Y, or covering the new angle Z. They write `notes/NN-*.md`, numbered after the first wave.

## Phase 4: Verify

Choose the load-bearing claims: the ones the conclusions depend on, plus every specific number, date, ranking, "first/only/largest" claim and quote. Spawn one `fact-checker` with the workspace path and the claims as a numbered list, each with its source URL. For `quick`, spot-check them yourself.

Apply the results. Fix whatever needs correction or is outdated, drop unsupported or contradicted claims (or present them explicitly as disputed), and lower the confidence of single-source claims.

## Phase 5: Write the report

Write `<ws>/report.md`. Renumber sources globally as [1], [2], … across all notes. Write for an intelligent non-specialist: specific, concrete, no filler.

```markdown
# <Title>
*<date> · depth: <depth> · <N> sources read · <M> claims fact-checked*

## TL;DR
<4-7 bullets: the answer, the most important numbers, the bottom line. Cited.>

## Key findings
<numbered findings, each 1-3 sentences with citations and **Confidence: High/Medium/Low**>

## <Deep-dive sections, one per theme, not one per researcher>
<narrative analysis with specifics, tables for comparisons, citations on every factual claim>

## Where the evidence disagrees
## What's uncertain or unknown
## Implications / what to do with this   <!-- tailored to the user's purpose; include when relevant -->
## What to watch                         <!-- upcoming events, pending studies, signals; for evolving topics -->

## Methodology
<sub-questions investigated, the source types used, verification summary (X verified, Y corrected, Z dropped), known limitations such as paywalled or blocked sources and the date cutoff>

## Sources
[1] <title>. <author/org>, <publisher>, <date>. <URL>
```

Rules for the report:
- Use only facts from the notes and the verification file. Don't add new facts from memory. If background context is needed, label it.
- Every factual sentence has a citation. Opinions and interpretation are worded as such.
- Where it helps, add a comparison table, a timeline or a simple Mermaid diagram.

## Phase 6: Hand off

In chat, give the user the TL;DR, the 3-5 most important findings, the biggest uncertainty, and the path to `report.md`. Offer two or three specific follow-up directions. Follow-ups continue in the same workspace.
