---
title: "Book Command Center: Design Plan v2"
subtitle: "Revised after reviews by Perplexity and GPT, Jason's answers, and a read-only look at the real folders"
author: "Jason Moon (drafted with Claude)"
date: "October 7, 2026"
---

# 0. What changed from v1

v1 described a program that **moves files and tracks stages**. v2 describes a program that **records decisions and the evidence for them**: what was accepted, by whom, based on which exact file, and what is still unfinished. It moves nothing on its own.

| Change | Raised by |
|---|---|
| "Arrived" is not "accepted." Newest-found and accepted-current are tracked separately, and accepting requires Jason's decision. | GPT, Perplexity |
| Separate gates: manuscript integrity, research/citation review, editorial approval, production validation. A checker PASS is not publication approval. | GPT, Perplexity |
| Editions (ebook, paperback, audiobook) and retailers are tracked separately. An unfinished audiobook never makes a published ebook look unpublished. | GPT |
| Assignments must prove completion. States: received, running, partial, blocked, returned, validated, accepted. A receipt-only reply never counts. | GPT, Perplexity |
| Research readiness gets a verdict, and every dossier has a minimum structure. Original sources are kept separate from Jason's papers and AI dossiers. | Perplexity |
| Review findings get IDs and are tracked to resolution. Each reviewer reads the same frozen snapshot independently. | Perplexity |
| Duplicate detection compares the whole assignment (task + input files + rules), not just the wording. A near-match is a warning, never an automatic block. | GPT, Perplexity |
| Surgical repairs by GPT get their own controlled path. | GPT, Perplexity, Jason's standing rule |
| Books stay where they are: iCloud for working books, Dropbox Moon Book for published or final-phase books, Downloads only as a fallback. | Jason, GPT |
| Jason's existing Book Catalog and Publishing Register are imported as the starting truth. | Jason |
| One naming standard for all AIs (separate file: Book File Naming Standard v1.1). | Jason |
| A smaller first release, tested on four pilot books. Audiobook automation comes later. | GPT, Perplexity |
| AI stage changes require the step to be true and a second AI to agree. | Jason |
| The multi-AI review has 5–8 configurable slots: ChatGPT, Claude, Perplexity (when its upload limit allows), Meta AI, DeepSeek and others. | Jason, GPT |
| Status claims in Appendix A of v1 were partly wrong. Imported statuses are marked unconfirmed until checked. | GPT, Perplexity |

# 1. Purpose

The Book Command Center keeps a **trustworthy record** of Jason's book catalog:

- which books exist
- where their files live
- which version of each chapter and manuscript is accepted
- what has been verified
- what is waiting on whom
- what remains unfinished

It keeps that record current automatically by watching the book folders. It changes the record of a decision only when Jason (or, for routine steps, two AIs that agree) makes that decision.

**It is not:**

- a writer or editor
- a publisher
- a file mover
- a cloud service

# 2. Ground rules

These rules come from Jason's own instructions (the "00 START HERE" notes, confirmed October 1, 2026, and this review round). They are built into the program:

1. **Working books stay in iCloud** (`C:\Users\jason\iCloudDrive\<book folder>`). Dropbox holds only a shortcut until the book is published or in final-phase editing.
2. **Dropbox Moon Book tiers:** AAA - Published, AAA - Publishing, AAA = Working Towards Publishing. Jason's explicit instruction decides which tier a book is in. A complete draft, cover, listening copy or review packet does not, by itself, move a book to Publishing.
3. **Downloads is a fallback.** Look there only when a file cannot be found anywhere else. Jason copies files from Downloads to their book folder himself.
4. **The program never moves, renames, deletes or uploads a file on its own.** It proposes, and Jason authorizes each move.
5. **No percentages without evidence.** A completion figure must name its milestone and its evidence, or it is shown as UNVERIFIED.
6. **The record never infers a final version from a modification date or a file name.** It shows the candidates, and Jason accepts one.
7. **Identifiers go in file names and in the AI's reply footer, never inside the manuscript.** A footer never replaces the work.
8. **Emails are unsent Outlook drafts only.**

# 3. Where things live (from the October 7 read-only scan)

| Location | Role | Notes |
|---|---|---|
| `iCloudDrive\<folder>` | Working books | Flat folders: drafts, research, reviews and audio packs side by side. Several folder names differ from titles (table below). |
| `Dropbox\Moon Book\AAA - Published` | Published books | Held in Motion, Not So Human After All. Structured subfolders: Project Control, Older Drafts, Audio, Publishing, Research… |
| `Dropbox\Moon Book\AAA = Working Towards Publishing` | Developing books | Grouped by topic. Mature books have folders. Newer books are shortcuts (.lnk) back to iCloud. |
| `Dropbox\Moon Book\AAA - Publishing` | Books being published now | Currently empty by design |
| `Dropbox\Moon Book\00 Catalog and Project Control` | Catalog documents | Book Catalog (Oct 5), Master Publishing Plan, Loose Papers Master Catalog, folder maps |
| `iCloudDrive\PROCESSED - VERIFIED IN DROPBOX MOON BOOK` | Hand-off holding area | Files already verified in Dropbox |
| `Downloads` | Fallback only | About 360 book files and 159 repeat downloads ("_1", "(2)") |

**Folder aliases** (no renaming required; the program maps them):

| iCloud folder | Book |
|---|---|
| Odd Gods | Strange to Whom? (STW) |
| Trump paper | Is My President Fascist? (IMPF) |
| Interconnectedness and New Discoveries | The Wrong Size of the World (WSW) |
| Thecosmogenesis | The God Who Forgot (GWF) |
| White Identity_ | White History Month (WHM) |
| Women Warriors | A Woman's Place Is in Battle (WPB) |
| Investigating Miricles | Investigating the Extraordinary (ITE) |
| Christian Doctrine | From Jesus to Doctrine (HCDD) |
| Golden Rule | Beyond the Golden Rule (BGR) |

# 4. Starting truth

The program imports these existing records rather than starting from scratch:

- **Jason Moon Book Catalog (2026-10-05):** 29 books, with each book's stage group, description, current position, sources and owner conversation. It is imported **as-is** and then kept current.
- **Six newer books not in that catalog:** At the Edge, Before the Story, The Physics of Spirit, The Trickster at the Boundary, Natural Shaman, Letters to Myself.
- **Master Publishing Register (Listings, Accounts, Workflow):** editions and retailer listings for the published books.
- **Loose Papers Master Catalog:** imported in Phase 3 (papers).
- **Book codes** from the Book File Naming Standard v1.1.

Every imported status is marked **"imported, unconfirmed"** until a scan or Jason confirms it.

# 5. What the program records

## 5.1 Books

| Field | Notes |
|---|---|
| Code, title, subtitle, earlier titles, series, author name | Codes never change. Titles may change. |
| Stage group | Chapter work and development • Finishing and review • Publishing • Published • Memoir development • Paused • Archived. **Set only by Jason's instruction.** |
| Locations | Working folder (iCloud), Dropbox tier folder or shortcut, folder alias |
| Next action and who it's waiting on | Derived from open assignments |
| Owner conversation(s) | From the catalog (for example, the ChatGPT chat link) |

## 5.2 Chapters and other units

Units: chapters, introduction, conclusion, interludes, front matter, back matter, notes.

Each unit records:

- **Newest found:** the most recent candidate file found in the scan.
- **Accepted current:** the exact file Jason accepted. It is recorded with its fingerprint, location, date, the evidence for accepting it, and who accepted it.
- **Research readiness:**
  - Received
  - Incomplete
  - Ready with conditions (the conditions are listed)
  - Ready for drafting
  - No research needed (only as an explicit decision)
- **Protected:** yes or no. Only Jason can unlock a protected unit.

## 5.3 Versions and staleness

- **Every file found is a version record:** path, size, date, fingerprint (SHA-256), parsed identifier, and the folder it was found in.
- **Same content found in several places** is one version with several copies, which is how resends and "(1)" downloads are recognized.
- **Accepting a version** copies that exact file into the program's **Accepted Vault**. The accepted text is then preserved even if the original file is later edited.
- **When an accepted unit changes,** everything built on it is flagged **possibly stale** instead of keeping its approval: the manuscript, reviews, checker results and audio.

## 5.4 Separate gates (per book and per edition)

1. **Manuscript integrity:** a Publishing Checker PASS against the accepted units. The result names the exact files checked.
2. **Research and citation review**
3. **Editorial approval** (Jason)
4. **Production validation** for each edition: EPUBCheck, print PDF, cover, metadata
5. **Retail release** for each retailer

No gate opens another gate automatically.

## 5.5 Editions and retailers

- **Editions:** ebook, paperback, audiobook.
- **Retailers:** KDP, Apple Books, Kobo, Google Play, Spotify, with Books2Read as the discovery page. Barnes and Noble is a separate pending matter. Draft2Digital was declined.
- **Each listing records:** submitted, approved, live link, ASIN/ID, and last verified date.
- **Imported from the Master Publishing Register:** Held in Motion (Kindle B0HJJCYCRV, paperback B0HKCCZWHY, books2read.com/u/49rkop) and Not So Human After All (Kindle B0HKX4QGMC, paperback B0HKXZGD1T, books2read.com/u/b59qv7).

## 5.6 Assignments (handoffs)

**Types:** research, writing prompt, draft, repair, review, consolidation, audio.

**Each assignment records:**

- the base version, with its input files frozen by fingerprint
- the expected deliverable and its required sections
- the return identifier
- the rule set in force
- required materials vs. optional context (an unwritten next chapter is optional, not a blocker)

**States:**

- received
- running
- partial (partial work is kept so it can resume without starting over)
- blocked
- returned
- validated (it really does the task)
- accepted

**Missing required material** produces a ready-to-paste note to GPT that lists exactly what's needed.

**Packets** are compact: the assignment, the relevant research, the chapter map, the necessary neighboring chapters, and the applicable rules. Never the whole catalog.

## 5.7 Surgical repair path

- **A repair assignment names:** the exact base version, the authorized passages, the protected material, and the acceptance checks.
- **GPT returns** the finished repaired file plus a short CHANGES record.
- **A change outside the authorized scope** blocks acceptance.
- **GPT can verify** that its repair was done correctly, but that does not approve the chapter or the manuscript.

## 5.8 Multi-AI review rounds

- **Slots:** 5–8 configurable reviewers per round. Each one receives the **same frozen manuscript snapshot** without the other reviewers' verdicts.
- **Each review states its scope:** which version, complete or partial coverage, and what was actually checked.
- **Each actionable finding gets** an issue ID, a passage locator, a severity, its evidence, a proposed action, and a disposition:
  - Accepted
  - Rejected with reason
  - Deferred
  - Resolved and verified
- **Once every review is in,** the round is ready for consolidation, not cleared. The original reviews are kept beside the consolidated summary.

## 5.9 Prompt log and duplicate assignments

- Every prompt is saved exactly as written.
- **"Duplicate"** means the same task, the same input fingerprints, the same target version and the same rules. A near-match shows the differences as a warning.
- A receipt-only or incomplete reply never makes the next attempt count as a duplicate.

## 5.10 Research dossiers and sources

**A dossier is checked for these sections:**

- assignment and scope
- findings
- claim-to-source ledger
- source custody (what was actually read)
- quotations with locators
- counterevidence and limits
- readiness verdict

The program checks that the sections are **present**. It never labels research "verified" just because the template is complete. Perplexity fills in the sections; Jason does not.

**Source records** (bibliographic details, DOI/URL, edition, access status, linked claims) are kept separate from Jason's own papers and AI dossiers. Sources that were excluded or disproven are kept, with the reason, so they are not reintroduced later.

## 5.11 Rule sets

The exact rules in force for each assignment are stored with it: naming standard, citation standard, protected material, and book-specific overrides. The rules can be updated over time without rewriting history.

# 6. AI permissions

| Action | Who can do it |
|---|---|
| Read the catalog, books and search | Any connected AI |
| Propose a stage change, filing, or new version | Any connected AI |
| Apply a routine stage change | Only when the step is **true** (the deliverable exists and passes its check) **and a second AI confirms** |
| Accept a version, unlock protected material, approve a manuscript, open a gate | **Jason only** |
| Move, rename, delete, upload or publish a file | **Jason only**, by specific authorization |
| Email | Unsent Outlook drafts only |

**STOP / WAIT** pauses queued work without erasing its state.

# 7. File naming

See **Book File Naming Standard v1.1**: `CODE UNITvN [TYPE] - Short Title.ext` (for example, `TEM C4v2 - The Narrowing.docx`, `TEM Mv1 REV DeepSeek.docx`).

- Codes come first.
- No status words in file names.
- Codes never change.

Old names stay as they are, and the program recognizes the 15 legacy patterns found in the scan.

# 8. Connections

- **Catalog export:** readable Markdown files (CATALOG.md and one page per book) with an **export timestamp and revision number**. They are written to a folder Jason chooses, such as `Moon Book\00 Catalog and Project Control\Live Catalog`. A catalog listing is not proof that a file is accessible.
- **Manual handoff packets** are the guaranteed fallback for every AI.
- **Direct connection (Phase 4):** a local MCP server for the Claude Desktop app and for Codex, with the permissions in Section 6.
- **ChatGPT reading Dropbox and Perplexity connectors:** these need an actual test in each app before anything relies on them.

# 9. Safety and backup

- The active database lives locally: `Documents\Book Command Center`.
- Scanning is **read-only**: it reads names, dates and fingerprints, and text only for search.
- The database is backed up automatically before every scan and every day. A **restore test** is part of the build.
- The Accepted Vault keeps exact copies of accepted files.
- Every change goes in an event log (who, what, when, before → after).

# 10. Build phases

| Phase | Delivers |
|---|---|
| **1 (now)** | Book registry imported from the catalog • read-only scan of the pilot books • name parser for the standard plus the 15 legacy patterns • fingerprints and copy detection • newest-found vs accepted, with the Accepted Vault • flags (copies, misfiled files, missing units, files only in Downloads, stale) • search across names and document text • dashboard in the browser • catalog export with timestamp • Publishing Checker manifest from accepted units • editions/retailers for the published books • backup and restore |
| **2** | Assignments and compact handoff packets with validation • prompt log and duplicate-assignment check • research readiness and dossier-structure check • review rounds with finding IDs and dispositions • surgical repair path |
| **3** | All books • paper library (Loose Papers catalog, full-text search) • Zotero (read-only) • source records |
| **4** | Direct AI connection (MCP) for Claude Desktop and Codex, with the propose/confirm permissions |
| **5** | Production checks (EPUBCheck, word counts, missing pieces) • Word reports |
| **6** | Audiobook pipeline, after the TextAloud version, voices and retailer audio requirements are verified |

# 11. Pilot books

| Book | Why | Where |
|---|---|---|
| Held in Motion (HIM) | Published, well structured | Dropbox AAA - Published |
| Not So Human After All (NSHAA) | Published, with audiobook sections in iCloud | Dropbox AAA - Published + iCloud |
| The Excluded Middle (TEM) | Finishing; legacy names (Chapter-1-Final, -rev1, -final, -repaired) and an Mv2 audio pack | iCloud |
| The Wrong Size of the World (WSW) | Chapter work, in a folder named differently from the book | iCloud "Interconnectedness and New Discoveries" |

**The pilot passes when:**

- every file in the four books is recognized or listed as "needs a decision"
- copies are grouped
- Jason can accept chapters and see them in the vault
- the export shows correct stages and editions
- a Publishing Checker manifest is generated from accepted units
- a backup can be restored

# 12. Cleanup list (Jason-authorized intentions, not yet done)

- Archive the old Physics of Spirit material in the Natural Shaman folder (the active POS is in iCloud Physics of Spirit).
- Move the White History Month zip out of the When Science Gets It Wrong folder.
- Remove old draft audio files that are no longer needed.

The program lists these items and does nothing until Jason says go for each one.

# 13. Still open

- What "WD-" originally meant. The prefix is retired by the naming standard either way.
- A real test of ChatGPT and Perplexity reading the Dropbox catalog.
- The TextAloud version and voices (before Phase 6).
- Where the live catalog export should be written (proposed: `Moon Book\00 Catalog and Project Control\Live Catalog`).
