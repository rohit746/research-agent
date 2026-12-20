# Writing style: STE80

Write reports, summaries and hand-off messages in **STE80**. STE80 is about 80% of the way to ASD-STE100 Simplified Technical English (Issue 9, 2025). ASD-STE100 is the controlled language for aerospace maintenance documents. Its rules make text short, clear and easy to scan. The rule numbers below refer to that specification.

STE80 keeps the structural rules. It does not apply the approved-word dictionary, because research needs domain words. Use the simplest common word that is correct.

## Rules

1. **Short sentences.** Use a maximum of 25 words in a descriptive sentence (6.3). Use a maximum of 20 words in an instruction (5.1). Aim for a median of about 12 words.
2. **One idea in each sentence.** If a sentence has "and", "which" or "while" that joins two ideas, make two sentences (4.1).
3. **Paragraphs.** Each paragraph has one topic (6.5) and a maximum of six sentences (6.6). A list item is a paragraph.
4. **Active voice.** Say who did what: "The FDA removed the warning", not "The warning was removed" (3.6). Use the passive only when the agent is unknown.
5. **Simple verbs.** Use simple present, simple past and simple future (3.2). Use the verb for an action, not a noun: "they analyzed", not "they carried out an analysis" (3.7). Do not use phrasal verbs when a single verb is available (9.3).
6. **No "-ing" verbs** unless they are part of a technical name (3.5): "while you take them", not "while taking them".
7. **Instructions** use the imperative: "Check the date of the LFP price" (5.3). Put a condition first and separate it with a comma (5.4).
8. **Consistent terms.** Use one term for one thing in the whole report (1.11, 9.4). Define an abbreviation once.
9. **Keep the articles.** Do not drop "the", "a" or "this" to save words (4.2, 4.5). Do not use contractions (4.2).
10. **No semicolons** (8.1). Use a full stop, or a vertical list for complex information (4.3).
11. **Most important information first** (6.1). Start a section with its conclusion, then give the evidence.

## Exceptions

- **Verbatim quotations** stay word for word, whatever their style. `check_citations` requires exact quotes.
- Technical names, product names, study names and units stay as the source writes them.
- The style check ignores tables, headings, source lists and code.

Word count follows the specification (8.5-8.7). A number with its unit is one word ("2.4 mg"). Text in parentheses is one word. A hyphenated word is one word. A quotation also counts as one word.

## Example

Before (37 words, two ideas in one sentence):

> They work, and keep working while you take them: in placebo-controlled trials in adults without diabetes, semaglutide 2.4 mg gave about 15% average weight loss and tirzepatide about 15-21% depending on dose, against 2-3% on placebo [1][3].

After (five sentences, 6 to 12 words each):

> The drugs work while people take them. In placebo-controlled trials, adults without diabetes lost weight [1][3]. Semaglutide 2.4 mg gave an average loss of about 15% [1]. Tirzepatide gave about 15-21%, against 2-3% on placebo [3]. The result changes with the dose.

## Check

Run `tools/web.py style <workspace>/report.md` (MCP: `check_style(path)`). It lists every sentence that breaks a hard rule, longest first. Rewrite those sentences until the check shows PASS: at least 80% of sentences meet every hard rule, and no paragraph is longer than six sentences. With `--style strict`, the target is 100%, and the passive-voice and "-ing" rules also count.
