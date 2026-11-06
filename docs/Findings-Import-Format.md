# Findings Import Format, schema version 3 (for Claude, GPT and other AIs)

The Book Command Center keeps every review finding as an issue with a stable ID (for example `WS-0012`) until it is resolved. To bring a review round in, an AI turns the reviews into **one findings file**, and Jason imports it on the book's **Issues** page.

**File name:** `CODE MvN FINDINGS.json`, for example `WS Mv1 FINDINGS.json`.

**Importing records evidence only.** It never accepts a chapter, authorizes a repair, or changes a book's stage. Each of those needs its own recorded decision.

Schema 2 files are still read. Their observations have no `review_key`, so they keep the review marked incomplete until they are linked.

## Rules

1. **One finding per underlying problem.** Group observations by the problem they describe, not by the passage they point at.
   - Two reviewers who flag the same problem: one finding, two observations.
   - Two different problems in the same passage (say, an unsourced figure and an overstated claim): two findings, even though `passage` is the same.
   - When reviewers point at the same passage but it is unclear whether they mean the same problem, keep them as separate findings. Don't merge on a guess.
2. **Everything has a stable key.** Each round, review, finding and observation gets a `key` that stays the same every time the file is regenerated, for example `WS-Mv1-R1`, `WS-Mv1-R1-ChatGPT-1`, `R1-007`, `R1-007-a`.
   - Re-importing the same keys never creates duplicates and never changes a recorded decision or its history.
   - A re-import may add new findings and new observations. It never changes existing ones (see Rule 4).
3. **Link every observation to its exact review.** Each observation names the review it came from in `review_key`, which must match the `key` of a review in the same round.
   - An observation with no `review_key`, or one naming a review that isn't recorded, is imported but shown as **not linked to a review**. The book's review stays **incomplete** until the link is made.
   - Keep each reviewer's own words in `observation`, where it appears in their review in `review_locator`, and any proposed fix in `remedy`. Agreeing on the problem doesn't mean agreeing on the fix.
4. **Conflicts are flagged, never silently ignored or overwritten.** If a re-import brings a known key (or a finding the program recognizes by its fingerprint) with different content, the existing record is kept and an **import conflict** is listed for Jason. This covers:
   - a finding's text, part, locator, passage, category or severity
   - an observation's text, reviewer, review link or review locator
   - a review's reviewer, file, fingerprint or coverage
   - a round's manuscript fingerprint
   See **Conflicts and corrections** below.
5. **Tie everything to exact files.**
   - The round names the manuscript's file, version and SHA-256 fingerprint.
   - Each review names its file and, when known, its SHA-256.
   - See **Which manuscript was reviewed** below for what happens when the fingerprint is left out.
6. **Report only what the reviews say.** Don't add new criticism while converting. Never invent a page number, edition, access route, key link or fingerprint. Leave a field empty if it's unknown.
7. **Keep every original review file.** The findings file points to them; it does not replace them.
8. **A physical lookup request needs three things:** the exact `source.title`, the `question` to answer, and the `digital_routes` actually tried.
   - "Couldn't find it online" alone stays an online check. The program marks such an issue as **downgraded on import**, so it stays visible.
   - Even a complete request means only "physical lookup requested." The online routes tried didn't settle the question; it does not prove a physical book is the only way.

## Categories

| category | Use for |
|---|---|
| `mechanical` | Typos, formatting, broken notes or links, numbering |
| `editorial` | Wording, structure, argument, repetition |
| `digital-source` | A claim, quote or figure that can be checked online |
| `physical-source` | A physical lookup is requested. Only allowed when complete (see Rule 8) |
| `decision` | Something only Jason can decide |

## JSON format

```json
{
  "schema_version": 3,
  "book": "WS",
  "round": {
    "key": "WS-Mv1-R1",
    "kind": "first content review",
    "purpose": "Content and source review of Mv1",
    "manuscript": {"file": "When_Science_Gets_It_Wrong_Complete_Master.docx", "version": "Mv1",
                   "sha256": "<64 hex characters, if known>"},
    "parts": ["INT", "C1", "C2", "C3", "CON"],
    "expected_reviewers": ["Claude", "ChatGPT", "Perplexity", "Meta", "DeepSeek"]
  },
  "reviews": [
    {"key": "WS-Mv1-R1-Claude", "reviewer": "Claude", "file": "WS Mv1 REV Claude.docx",
     "sha256": "<if known>", "coverage": "complete", "scope": "Whole manuscript: content and sources"},
    {"key": "WS-Mv1-R1-ChatGPT-1", "reviewer": "ChatGPT", "file": "WS Mv1 REV ChatGPT part 1.docx",
     "coverage": "partial", "parts_covered": ["INT", "C1", "C2"], "scope": "Introduction and chapters 1-2"}
  ],
  "issues": [
    {
      "key": "R1-002",
      "unit": "C2",
      "locator": "paragraph beginning 'In 1847, Ignaz Semmelweis...'",
      "passage": "the death rate fell from 18 percent to under 2",
      "finding": "The mortality figure has no source, and reviewers disagree on the number.",
      "severity": "medium",
      "category": "digital-source",
      "observations": [
        {"key": "R1-002-a", "review_key": "WS-Mv1-R1-Claude", "reviewer": "Claude",
         "observation": "Figure needs a citation.", "review_locator": "item 8"},
        {"key": "R1-002-b", "review_key": "WS-Mv1-R1-ChatGPT-1", "reviewer": "ChatGPT",
         "observation": "The figure looks wrong; closer to 12%.", "review_locator": "section 2.4",
         "remedy": "Check the clinic records"}
      ]
    },
    {
      "key": "R1-008",
      "unit": "C2",
      "locator": "paragraph beginning 'In 1847, Ignaz Semmelweis...'",
      "passage": "the death rate fell from 18 percent to under 2",
      "finding": "The sentence presents the drop as proof of germ theory, which Semmelweis did not establish.",
      "severity": "medium",
      "category": "editorial",
      "observations": [
        {"key": "R1-008-a", "review_key": "WS-Mv1-R1-Claude", "reviewer": "Claude",
         "observation": "Overstates what the data proved.", "review_locator": "item 9"}
      ]
    },
    {
      "key": "R1-003",
      "unit": "C3",
      "locator": "epigraph",
      "finding": "Verify the wording and page of the Wegener quotation.",
      "severity": "high",
      "category": "physical-source",
      "source": {"title": "The Origin of Continents and Oceans", "author": "Alfred Wegener",
                 "edition": "Dover, 1966 (translation of the 4th edition)", "locator": "pp. 1-2"},
      "question": "Does the quoted sentence appear here, and with exactly what wording?",
      "digital_routes": ["Google Books: snippet view only", "Internet Archive: only the 1924 edition is available"],
      "observations": [
        {"key": "R1-003-a", "review_key": "WS-Mv1-R1-Claude", "reviewer": "Claude",
         "observation": "Could not confirm the quote.", "review_locator": "item 14"}
      ]
    }
  ]
}
```

`R1-002` and `R1-008` point at the same passage but describe different problems, so they are two findings (Rule 1).

### Field values

| Field | Values |
|---|---|
| `kind` | `first content review`, `technical / listening review`, `final EPUB review`, `source-clearance review`, `other` |
| `unit` and `parts` | Part codes from the naming standard: `C1`…, `INT`, `CON`, `EPI`, `FM`, `BM`, `NOTES`, or `M` for the whole book |
| `severity` | `high`, `medium`, `low` |
| `coverage` | `complete` or `partial` |
| `parts_covered` | The parts a partial review covered. Several partial reviews from one reviewer that together cover all of the round's `parts` count as complete. |
| observation `key` | Required. Stable, unique across the book (for example the finding key plus a letter). |
| observation `review_key` | Required. The `key` of the review this observation comes from. |

## CSV alternative

**A CSV can only be imported into a review round you choose on the import screen,** because it carries no round or review information. The round's reviews must already be recorded (from a JSON import or the **Record a review** form), so that each `review_key` can be linked.

**One row per observation.** Rows with the same `finding_key` are one finding. The finding's fields (`unit` to `digital_routes`) are taken from its first row; they may be left empty on later rows. A later row that gives a *different* value for the finding's text, part, locator or category is reported as an import conflict.

The first row holds these column names (the first four are required):

`finding_key, observation_key, review_key, finding, reviewer, observation, review_locator, remedy, unit, locator, passage, severity, category, source_title, source_author, source_edition, source_locator, question, digital_routes`

Inside a cell, separate several `digital_routes` with semicolons. The older one-row-per-finding layout (with a `reviewers` column) is refused.

## Which manuscript was reviewed

Each round shows how its manuscript fingerprint is known:

| Shown as | Meaning | Counts as linked? |
|---|---|---|
| **stated in the findings file** | The file gave the SHA-256 | Yes |
| **frozen by the program when the round was opened** | The round was opened in the program, which recorded the accepted manuscript's fingerprint | Yes |
| **confirmed by Jason** | Jason confirmed on the round that this is the exact file the reviewers received | Yes |
| **matched by file name only: not yet confirmed** | The fingerprint was found by looking up the file name in the folder scan | **No.** The review stays incomplete until it is confirmed |
| **no fingerprint** | Nothing was found | No |

A later findings file that states the same SHA-256 for the round upgrades a name match to "stated". One that states a different SHA-256 is an import conflict.

## Conflicts and corrections

When an import disagrees with the record, the issue list shows an **Import conflicts** section. Each entry shows what is recorded and what the new file says. Nothing is overwritten until Jason decides:

- **Keep recorded:** the existing record stands.
- **Use the new value:** the new value replaces the recorded one (for example, a transcription error in the earlier conversion). A category correction still has to meet the category rules (a physical lookup needs its three items).

Either choice needs a reason. The conflict, both values, the choice, the reason and the date stay in the history; nothing is erased. A difference that has been decided is not raised again on later imports. Comparisons are made against the finding *as imported* (or as corrected), so Jason's own later edits, such as reclassifying an issue, are never reported as conflicts.

While any conflict is open, the book cannot be marked as finished.

## After import

| Status | Requires |
|---|---|
| `resolved-verified` | The repaired file or version, what was checked, and who checked it. The date is recorded automatically. |
| `rejected-with-reason` | The reason. This counts as resolved: resolving a finding never means obeying it. |
| `deferred` / `waiting-on-Jason` | Still unfinished, in every category |

**When an accepted chapter changes,** every issue tied to it is marked **recheck**, including issues already resolved. A recheck is cleared only by saying what was checked against the new text.

## The verdict on the book page

The program keeps two questions apart: *is the review complete?* and *is anything still open?*

**The review is complete** when every round has every expected reviewer's review with complete coverage, every round's manuscript is linked (stated, frozen or confirmed), and every observation is linked to a recorded review.

| Verdict | When |
|---|---|
| **"Reviews complete: physical-book lookups are the only open items."** | The review is complete, no other issue is open, there are no import conflicts, nothing is deferred, waiting or due for recheck, and at least one physical lookup is open |
| **"Reviews complete and no open issues are recorded."** | The review is complete and nothing at all is open |
| **"Review incomplete: no open issues recorded yet."** | Nothing is open, but the review is not complete. The page lists the missing reviews, partial coverage, unconfirmed manuscripts and unlinked observations |
| **"Not yet: more than physical lookups remain."** | Anything else. The page lists what is still open and, separately, what the review is missing |
