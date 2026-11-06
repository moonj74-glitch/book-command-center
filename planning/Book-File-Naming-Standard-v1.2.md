# Book File Naming Standard (v1.2, October 8, 2026)

v1.2 keeps the codes GPT already has from v1 (ODF, NSH = Natural Shaman), adds numbered revisions and rounds for dossiers, prompts and reviews, and says when a version number changes.

**For:** GPT, Claude, Perplexity and every other AI that creates or returns book files for Jason Moon.
**Purpose:** Name every book file the same way, so people and the Book Command Center can tell exactly what a file is from its name alone.

## The pattern

```
CODE UNITvN [TYPE] - Short Title.ext
```

| Part | Meaning | Example |
|---|---|---|
| CODE | The book's permanent code (see the code list below) | TEM |
| UNIT | Which part of the book | C4 |
| vN | Version number of the **text**. A new number only when the words change (see Rule 3). | v2 |
| TYPE + n | Only when the file is not the text itself. A number right after the type is that item's own revision or round; no number means 1. | REV2 |
| Short Title | Optional. At most 6 words, for human readers. | The Narrowing |

**Examples**

- `TEM C4v2 - The Narrowing.docx`: chapter 4, version 2
- `TEM Mv2 - The Excluded Middle.docx`: full manuscript, version 2
- `TEM C4v2 PROMPT.docx`: GPT's prompt that will produce C4v2
- `TEM C4 RES - Meteorites.md`: Perplexity research dossier for chapter 4
- `TEM C4 RES2 - Meteorites.md`: the second revision of that dossier
- `TEM C4v2 PROMPT2.docx`: a revised prompt for the same target (C4v2)
- `TEM Mv1 REV Claude.docx`: Claude's review of manuscript version 1
- `TEM Mv1 REV DeepSeek.docx`: DeepSeek's review of the same version
- `TEM Mv1 REV2 Claude.docx`: Claude's review of the same Mv1 in a second round
- `TEM Mv1 REV Consolidated.docx`: the merged review of round 1
- `TEM C4v3 CHANGES.md`: what a surgical repair changed in going from v2 to v3
- `TEM Mv2 AUDIO.zip`: audio or listening review pack
- `TEM C4v2 PACKET.zip`: handoff packet

## Units

| Unit | Meaning |
|---|---|
| C1, C2 … C25 | Chapters. No leading zero needed. The program sorts numerically (C2 before C10), and the reading order of the book comes from its chapter map (OUTLINE), never from how a folder sorts. |
| M | Full manuscript |
| INT | Introduction |
| CON | Conclusion |
| PRO / EPI / AFT | Prologue / Epilogue / Afterword |
| IL1, IL2 … | Interludes |
| FM / BM | Front matter / Back matter |
| NOTES / BIB / IDX | Endnotes / Bibliography / Index |
| COVER | Cover art (for example, `TEM COVERv3.png`) |
| OUTLINE | Chapter map / book architecture |

## Types (only when the file is not the text itself)

| Type | Meaning | Usually from |
|---|---|---|
| PROMPT | Writing or revision prompt. It carries the version it will produce. | GPT |
| RES | Research dossier. Several dossiers for one chapter are told apart by their short title. | Perplexity |
| REV Name | A review, with the reviewer's name: Claude, ChatGPT, Perplexity, DeepSeek, Meta, or Consolidated | Reviewers |
| CHANGES | Change record for a repair | GPT |
| AUDIO | Audio or listening review pack | Any |
| PACKET | Handoff packet | Book Command Center |

## Rules

1. **The code comes first, every time.** No "WD-", "Chapter_7_", or book title in front of the code.
2. **No status words in file names.** Don't use FINAL, LOCKED, CORRECTED, REVIEWED, REPAIRED, DRAFT or Final_Candidate. Status changes but the file name doesn't, so status lives in the catalog. A corrected file is simply the next version (C9v2 → C9v3).
3. **The version number changes only when the text changes.** An unchanged resend, a repaired download, or an export of the same text to another format (`TEM Mv2 - The Excluded Middle.pdf` next to the `.docx`) keeps the same version. A Windows copy suffix such as "(1)" or "_2" is not a new version; the program compares contents to catch these.
4. **Codes never change when a title changes.** Strange to Whom? stays STW even though its folder is "Odd Gods." HCDD stays HCDD under the new title *From Jesus to Doctrine*.
5. **Use only letters, numbers, spaces and hyphens.** Leave out ? : / \ * " < > | and write "Strange to Whom", not "Strange to Whom?". Use spaces, not underscores or %20.
6. **The same identifier goes in the AI's chat reply** (at the start and end), never inside the manuscript text.
7. **A file must actually contain the work.** A reply that only says "received" or shows only the identifier is not a deliverable.
8. **Zip files** follow the same rule, and the files inside them do too.

## Book codes

Codes already in use are kept. New codes have 3–5 letters so they can't be confused with words like DR (draft) or WD.

| Code | Book | Status of code |
|---|---|---|
| HIM | Held in Motion | in use |
| NSHAA | Not So Human After All | in use (inside the Master Publishing Register only, its "NSH" means this book) |
| ODF | Ordinary Defiance | in use (OD in the Master Publishing Register is read as ODF) |
| ATL | Atlas Laughed | new |
| WHM | White History Month | in use |
| ITE | Investigating the Extraordinary | in use |
| MOC | The Mystery of Consciousness | new |
| SWS | Spirituality Without Sovereignty | in use |
| WS | When Science Gets It Wrong | in use |
| WWD | Why We Dance | new |
| GWF | The God Who Forgot (folder: Thecosmogenesis) | new |
| WPB | A Woman's Place Is in Battle (folder: Women Warriors) | new |
| IMPF | Is My President Fascist? (folder: Trump paper) | in use |
| BGR | Beyond the Golden Rule | new |
| DAR | Dreams and Revelations | new |
| TEM | The Excluded Middle | in use |
| WFH | When Faith Hurts | in use |
| HCDD | From Jesus to Doctrine / How Christian Doctrine Developed | in use |
| TP | The Third Presence | in use |
| CCR | Cycles of Collapse and Renewal | in use |
| WSW | The Wrong Size of the World (folder: Interconnectedness and New Discoveries) | in use |
| STW | Strange to Whom? (folder: Odd Gods) | in use |
| ECM | Exploring Common Myths | new |
| AW | The Awakened Woman | in use |
| ETB | Ethiopian Bible project | in use |
| JTF1 | The Jesus They Forgot, Book 1: The Foundations of Faith (later books JTF2, JTF3…) | new |
| MEM | Jason Moon Memoir | new |
| SOP | Seeds of Peace | new |
| TSW | The Songs I Wrote | new |
| ATE | At the Edge | new |
| BTS | Before the Story | in use |
| POS | The Physics of Spirit | in use |
| TTAB | The Trickster at the Boundary | in use |
| NSH | Natural Shaman | in use (as in v1) |
| LTM | Letters to Myself | new |

A new book gets its code when it is created, and the code is added to this list.

## Old names

Files named before this standard keep their names. The Book Command Center will recognize the old patterns: WD-ChNN, CODE_ChNN, Chapter_N, ChNN_DraftN, "_LOCKED", and so on. Use this standard only for new files.
