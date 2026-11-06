---
title: "Book Command Center"
subtitle: "Pitch, outline and build plan v2 (revised after GPT's review)"
author: "Jason Moon (drafted with Claude)"
date: "October 8, 2026"
---

# 1. The pitch

**One place that knows every book, every file, every decision, and the evidence behind each one.**

Jason runs a one-person publishing house:

- 35+ books in progress
- thousands of papers
- five to eight AIs drafting, researching and reviewing
- two published titles in stores

Today, the state of the work lives in file names that disagree, chat histories, and memory.

The Book Command Center is a free program on Jason's PC that keeps the **record**:

- which exact file of every chapter Jason accepted
- what each AI was asked to do, and whether it did it
- which outputs were built from which accepted versions
- what stands between each book and release

**Every status is traceable to evidence.** "Accepted," "reviewed," "complete" and "ready to publish" each open a record showing:

- the exact files, by fingerprint
- the checks that apply
- the decision, who made it, and when

The program doesn't write, publish or move anything on its own.

**First success target.** One book moves through the system with:

- no lost sources
- no repeated instructions
- no unclear acceptance
- no outdated exports

The expansions are built only after that works.

# 2. What changed in this version

| GPT's point | What changed | Where |
|---|---|---|
| Every status traceable to evidence | Became the core principle; acceptance records file fingerprint, decision source, scope, note and date | §1, §5.1 (done in Phase 1.1) |
| Second-AI agreement shouldn't replace Jason's approval or block work | Kept Jason's rule for AI-proposed changes, but it never replaces his approval and never blocks him | §6 |
| Track which versions produced each output | New: output lineage, with outdated flags | §5.3 |
| "Built and tested" mixed levels | Four status levels, stated honestly | §3 |
| Capabilities belong to environments, not "this session" | New capability table: where each one runs, last successful test, fallback | §8 |
| Listening ZIPs belong early | Moved into Phase 3, with manuscript assembly | §7 |
| Session estimates hide uncertainty | Replaced with demonstrated milestones | §7 |
| EPUBCheck doesn't prove the right text is inside | Four separate production results; source fidelity is the expanded checker | §5.5 |
| Review rounds need real structure | Round types, frozen snapshot, full responses kept, "Done" closes intake only, rejected-with-reason | §5.2 |
| Naming conflicts | Naming Standard v1.2: ODF and NSH = Natural Shaman (as GPT has from v1); revision and round numbers; version rule clarified | Separate file |
| "Resume this book" screen | Added to Phase 2 | §5.4 |
| Storage simple and recoverable | One authoritative record; exports are dated views; "unavailable to read" separated from "missing"; restore test covers accepted files | §5.6 (partly done in Phase 1.1) |
| Plaud: keep the recording; one recording can feed several books | Added | §5.7 |
| Song organizer: share parts, separate records | Adopted | §9 |

# 3. Where Phase 1 actually stands

| Part | Implemented | Tested here (stand-in folders built from your real file lists) | Tested on your PC | Used on a real book |
|---|---|---|---|---|
| Book list from the Oct 5 catalog | ✓ | ✓ | — | — |
| Read-only scan and file-name reader (standard + 15 legacy styles) | ✓ | ✓ (one pilot file needed a decision) | — | — |
| Newest-found vs accepted, vault copies | ✓ | ✓ | — | — |
| Acceptance evidence: fingerprint, decision source, scope (Phase 1.1) | ✓ | ✓ | — | — |
| Flags, including "online-only: listed, not read" separate from "missing" (Phase 1.1) | ✓ | ✓ | — | — |
| Full-text search | ✓ | ✓ | — | — |
| Publishing Checker: manifest from accepted parts, one-click run | ✓ | ✓ (a copy of your real checker: PASS, and DIFFERENCES on a one-word change) | — | — |
| Catalog export with timestamp and revision | ✓ | ✓ | — | — |
| Backups, vault mirror, **verify and repair accepted files** (Phase 1.1) | ✓ | ✓ (deleted a vault file; verify restored it) | — | — |
| Automated tests | 16 | 16 passing | — | — |

**Next milestone:** the "tested on your PC" and "used on a real book" columns, using one pilot book.

# 4. Outline of the whole system

| # | Module | What it does |
|---|---|---|
| 1 | Library | Books, parts, files, versions, accepted vault, flags, search |
| 2 | Assignments | Handoff packets with readable source files and current rules; return validation (received → returned → validated → accepted); missing-materials notes to GPT |
| 3 | Prompt log | Exact prompts; duplicate-assignment check (task + input fingerprints + target version + rules) |
| 4 | Research | Dossier structure check, kept separate from a readiness decision; source records |
| 5 | Review rounds | Configurable round types; frozen snapshot; full responses kept; findings with IDs and dispositions |
| 6 | Surgical repairs | Before/after view beside the authorized scope; out-of-scope changes flagged |
| 7 | Resume this book | One screen showing where a book stands and what's next |
| 8 | Assembly and outputs | Manuscript assembled from accepted parts in chapter-map order; listening ZIPs; lineage and outdated flags |
| 9 | Production | EPUB build; four separate results (fidelity, format, reading, release) |
| 10 | Papers and comparison | Paper library, Zotero, cross-book repetition, citation checks per book |
| 11 | Connections | Plaud intake, scheduled refresh, direct link for Claude Desktop and Codex, store verification |
| 12 | Audiobook | Narration prep, speech, mastering, retailer delivery |

# 5. Key designs

## 5.1 Acceptance with evidence (done in Phase 1.1)

Each acceptance records:

- the file's SHA-256 fingerprint
- its original location
- the vault copy
- the **decision source**: Jason in the dashboard, Jason's instruction in a named chat, after a named review round, or imported from an earlier record
- the **scope**: for example, full text of this part
- a note, the date, and who made it

Earlier acceptances are kept as history. Acceptance never comes from a file name, a date, or an AI's claim.

## 5.2 Review rounds

**Round types** (configurable):

- first content review
- technical/listening review
- final EPUB review
- any custom type

**Each round records:**

- its purpose
- the selected reviewers (5–8)
- the shared prompt
- the **frozen manuscript snapshot**, with its fingerprint
- the expected returns
- the **full original response** from each reviewer

**How a round runs:**

- Reviewers work independently. Nobody sees another reviewer's verdict before consolidation.
- "Done" closes intake. It does not approve a rewrite.
- Each finding gets an ID, a passage locator, a severity, the reviewer's reasoning, and a disposition:
  - Accepted
  - **Rejected with reason**
  - Deferred
  - Resolved and verified
- Resolving a finding never means obeying it.

**Research:** a dossier that has all the expected headings passes a **structure check** only. Whether the research is ready for drafting is a separate decision.

## 5.3 Output lineage

Every manuscript, listening ZIP, EPUB, PDF and audiobook records the exact accepted part versions it was built from.

When an accepted part changes, every output that used the old version is flagged **outdated**. Its approval is not carried forward.

Re-importing an unchanged file never creates a new assignment, acceptance or AI job.

## 5.4 Resume this book (Phase 2)

One screen per book showing:

- the current stage, and the accepted sources with their evidence
- what was completed last, and the next authorized action
- what's waiting on an AI vs. on a decision from you
- the working conversation and the exact folder
- any STOP, hold or protected-chapter restriction

The **Resume handoff** bundles the needed source files and the current rules. It first checks that every file in it is actually readable. A list of file names alone doesn't count as a handoff.

## 5.5 Production results, kept separate

| Result | What it establishes |
|---|---|
| **Source fidelity** (the expanded checker) | Every expected section, paragraph, note, table and image of the accepted manuscript is in the output. Unexplained differences are flagged. A technically valid EPUB containing an older Chapter 6 **fails** this check. |
| **Format validation** | EPUBCheck results, including warnings and the checker version. This checks conformance with the EPUB standard only. |
| **Reading inspection** | Navigation, note links, images, reading order, appearance in the intended readers |
| **Release approval** | Jason's decision about that exact output, by fingerprint |

## 5.6 Storage and recovery

- **One authoritative record:** the database on your PC. The Dropbox and phone catalogs are dated views of it, each showing its revision and last successful refresh.
- **Originals are never touched.** Unclear matches are recorded as unclear.
- **"Online-only (unavailable to read)" is kept separate from "missing."**
- **Recovery is tested, not assumed.** The verify step checks every accepted file against its recorded fingerprint and restores it from the backup mirror if needed (done in Phase 1.1).

## 5.7 Plaud intake

- Each recording and its transcript are both preserved.
- One recording can link to several books or chapters.
- When unsure where it belongs, it goes to "Needs a decision."

# 6. Who may change what

| Action | Rule |
|---|---|
| An AI proposes a routine stage change ("C4 drafted") | Applies only when the step is true: the deliverable exists and passes its check. **Your rule stands:** a second AI confirms it, **or you approve it directly**. An unavailable second AI never blocks you. Which steps need a second AI is set per task. |
| Accept a version, unlock protected material, approve a manuscript, open a gate, release an output | **Jason only.** AI agreement never substitutes. |
| Move, rename, delete, upload, publish | Jason only, by specific authorization |
| Email | Unsent Outlook drafts only |

# 7. Build order and milestones

A phase is done when its milestone has been **demonstrated**, not when a time estimate runs out.

| Step | Delivers | Done when (demonstrated) |
|---|---|---|
| **1. Prove Phase 1** | Install on your PC; one pilot book | One pilot book scanned on your PC; chapters accepted with evidence; the checker runs on accepted parts; verify passes; one backup restored |
| **2. Workflow core** | Naming v1.2 (written) • assignments with readable handoffs • approval evidence • review rounds with full-response retention • Resume screen • surgical-repair before/after view | One real chapter goes out and back through an assignment; one real review round is recorded with its findings and dispositions; Resume shows the true next step |
| **3. Assembly and listening** | Manuscript assembled from accepted parts in chapter-map order • verified chapter-by-chapter listening ZIPs • output lineage and outdated flags | A listening ZIP is built from accepted parts; changing one accepted chapter flags that ZIP as outdated |
| **4. Whole catalog** | All books • paper library and Zotero • cross-book comparison • citation checks configurable per book | Every book appears with its parts; a remembered phrase finds the paper; a repeated case study across two books is shown side by side |
| **5. Production** | EPUB build • the four separate results (§5.5) | One book's EPUB passes source fidelity and EPUBCheck, with the reading inspection recorded; your release decision is tied to that exact file |
| **6. Connections** | Plaud intake • optional nightly refresh • direct link for Claude Desktop and Codex | A walk recording is filed with its transcript; the overnight catalog shows its revision; Claude answers "what's waiting on me?" from the live record |
| **7. Commercial** | Audiobook narration, mastering and retailer delivery • store-listing verification • promotional tools | One audiobook passes the audio checks and your listening; one store listing shows a verified "last live" date |

# 8. Capabilities by environment

| Capability | Where it runs | Access | Last successful test | Fallback |
|---|---|---|---|---|
| The Book Command Center program | Your PC | Your folders, read-only | Not yet on your PC (tested here on stand-ins) | — |
| Your Publishing Checker | Your PC (called by the program) | Accepted files in the vault | A copy tested here Oct 7 (PASS, DIFFERENCES) | Run it yourself with the generated manifest |
| Listing and copying files from your PC | Claude, through the link to your computer (desktop app open) | Folders you approve, one request at a time | Oct 7: listed iCloud, Moon Book and Downloads; copied the catalog files | You attach the files |
| Running commands on your PC | Not available in this setup | — | — | The program runs when you double-click it |
| Document, EPUB and audio tools (pandoc, LibreOffice, Java/EPUBCheck, ffmpeg, OCR) | Claude's cloud workspace | Only files copied there | Oct 7–8 (documents built, tests run) | Run the same tools on your PC later |
| Helper agents | Claude's cloud workspace | Same as above | Oct 7 (folder mapping) | Done one at a time |
| Plaud recordings | Connector in Claude | Your Plaud account | Not yet tested | Export transcripts by hand |
| Scheduled tasks | Claude, on a schedule | Your PC only when it's on and the app is open | Not yet tested | Run "Scan" yourself |
| Browser (store pages) | Claude | Public pages only | Not yet tested | Check the stores by hand |
| Adobe tools | Connector in Claude | Your Adobe account | Not yet tested | — |
| ChatGPT and Perplexity reading the Dropbox catalog | Their apps | Depends on their plans | Not yet tested | Upload the catalog or handoff packet by hand |

# 9. Song organizer

The song organizer would share the search, backup and file-handling parts of this program. Its records and workflow stay separate.

# 10. Decisions for you

1. Approve this build order (§7). Step 1 needs you to run the program on your PC.
2. Choose the pilot book for Step 1. I suggest *The Wrong Size of the World*: it's small, in chapter work, and in a renamed folder.
3. Confirm Naming Standard v1.2, and give it to GPT for the "how to make books" project memory.
4. Choose where the live catalog goes. Proposed: `Moon Book\00 Catalog and Project Control\Live Catalog`.
