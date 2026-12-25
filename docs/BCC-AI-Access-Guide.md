# Book Command Center: AI Access Guide (version 0.4.20)

This guide is for the AIs that work on Jason Moon's books (ChatGPT, Claude, Perplexity and others). It explains how to get a book's actual files from the Book Command Center (BCC), how to resume work without rereading what hasn't changed, how to report finished work, and the rules that come with all of it.

## The rules (rule version `bcc-rules-2`)

1. **Reading is read-only.** Nothing you read through BCC changes anything. The one thing an AI may send is a **work receipt** for its own assignment (see below). No AI can record findings directly, change a manuscript, accept a version, set or clear a hold, or publish. Those are Jason's decisions.
2. **Work only with authorization.** Jason authorizes work in one of two ways: a book's **next authorized action**, or an **assignment** he made for you. If neither exists, the answer says *"No next action is authorized"*: ask Jason before starting. A task's name, or what seems the obvious next step, authorizes nothing.
3. **Respect holds.** A hold names a part, or the whole book, that must not be changed.
4. **A listing is not access.** Every file carries an access status:

   | Status | Meaning |
   |---|---|
   | `readable` | Read and fingerprinted at the last scan |
   | `online-only` | In iCloud or Dropbox but not downloaded to the PC |
   | `missing` | Not found at the last scan |
   | `access denied` | Windows refused access |
   | `unreadable` | Couldn't be read |
   | `unverified` | Listed but never read |
   | `not on record` | Not found in any registered folder (for example, a review recorded in a round but never saved) |

   Never report a book as accessible because its title appears.
5. **The original file is authoritative.** Extracted text loses footnotes, comments, images and table layout (a text box's text follows the paragraph it is anchored in). Every text answer says what its extraction leaves out. Use the original DOCX/PDF when those matter.
6. **A page, an excerpt or a summary is not a complete read.** A full review covers every assigned source completely (see *What counts as read*).
7. **Cite what you worked from.** Give the packet ID or assignment number and the fingerprints (SHA-256) of what you used.

## Start here: one answer to resume a task

`GET http://127.0.0.1:8765/api/resume/CODE?task=review&ai=YOUR-NAME` (tasks: `review`, `finishing`, `research`, `drafting`; add `&assignment=ID` for a specific assignment).

One compact answer, a few kilobytes, with:

- the book's identity (code, title, stage, and whether Jason confirmed the stage);
- every input, by reference (`A12` = an accepted version, `F345` = a file found by the scan), version and fingerprint. No text is included; fetch only what you need with `/api/read/REF`. A chapter whose extracted text matches the manuscript says where (`in_manuscript`). Its text coverage can be credited there; notes, images and other extraction omissions still need separate review;
- the rules and their version, Jason's recorded authorization (the next action and who it is assigned to, or your assignment), holds, and unresolved decisions;
- work done: results Jason accepted, results validated and waiting for him, and receipts that failed validation;
- `next_eligible_action`: what you may do next, derived only from what Jason recorded. It is often `ask_jason`;
- freshness: the **record revision**, the last scan, inputs edited on disk since that scan, and the link to ask what changed later.

## Reading in pages

`GET /api/read/REF?start=0&max_chars=20000` returns one page of a source's text (pages are 500 to 100,000 characters):

- `start`, `end` and `total_chars`: where the page sits in the whole text;
- `next`: the link to the following page, which starts exactly where this one ended; nothing is skipped. It carries the text's fingerprint (`text=`): if the document changed in between, it is refused (HTTP 409) rather than joining two versions, and you start again at `start=0`. Pages end at a paragraph break when one falls in the second half of the page;
- `remaining_chars`, and `complete` (true only when one page holds the whole text);
- `chunk_sha256`: the fingerprint of this page: its place and exactly its text (SHA-256 of `"<start>-<end>"`, a line break, then the page's text). Keep these for your receipt;
- `sha256`: the source file's fingerprint; `text_sha256`: the fingerprint of the whole extracted text;
- `extraction`: what the extracted text leaves out; `original`: where the file itself is.

A source that can't be read is refused (HTTP 409), with the reason (online-only, missing, not a document BCC reads, vault copy damaged). It is never returned empty.

## What counts as read

- **Verified extracted-text coverage:** every page is cited with its `start`, `end` and `chunk_sha256`. BCC recomputes each fingerprint. This verifies matching text coverage, not whether the AI read or understood it. A matching extracted chapter can be covered through the manuscript; omitted notes, images and formatting cannot.
- **Declared:** a whole file cited by its own fingerprint (`"sha256"` with `"whole": true`), or by its `text_sha256`. This is how AIs that read packets report. It is accepted as complete but labelled *declared*, because a fingerprint can be copied without reading.
- **Nothing:** an excerpt without page fingerprints, a summary, or a fingerprint that doesn't match BCC's text.

## Assignments and work receipts

Jason assigns work in the dashboard or on the command line. An **assignment card** (`GET /api/assignment/ID`, or `ASSIGNMENT.json` inside a packet) holds the exact prompt, the inputs with their fingerprints, the rule versions and Jason's **holds** that apply (parts that must not change). Your **receipt token** comes with your instructions: the text Jason copies for you from the assignment page (**Copy the instructions**), and a packet's `ASSIGNMENT.json` and `ASSIGNMENT.md`. Since 0.4.5, `GET /api/assignment/ID` leaves the token out, so no other program on the PC can read it there. An assignment is for the AI it names: resume tells any other AI to ask Jason.

When you finish, send a **work receipt**:

```json
{"assignment": 12, "ai": "Claude", "token": "from the card", "rules_version": "bcc-rules-2",
 "output": {"name": "MOC REV Claude.md", "sha256": "SHA-256 of your output (or give \"text\" instead)"},
 "coverage": [{"ref": "A31", "start": 0, "end": 19876, "chunk_sha256": "..."}],
 "claims": {"complete": true}, "notes": ""}
```

- **On Jason's PC:** `POST http://127.0.0.1:8765/api/receipts` with that JSON. This is the only request an AI may send. Without the right token, or from an AI other than the assigned one, it is refused (HTTP 403). Everything else under `/api` refuses changes (HTTP 405).
- **From the cloud:** save it as a `.json` file in the handoff folder's `receipts` subfolder. Jason imports it. Afterwards it is in `receipts\imported`, or in `receipts\not recorded` with the reason beside it.
- **Three separate states:**
  - **received**: you sent it;
  - **validated**: BCC's own deterministic check passed: the inputs are unchanged since the assignment, the submitted coverage matches the extracted text (or is explicitly declared), and your name and rule version match;
  - **accepted**: Jason accepted the result. Nothing an AI sends can set this.
- `GET /api/receipt/ID` shows a receipt's states and any problems. If it failed, fix the problems and send it again (without a `receipt_key`, or with a new one): the corrected receipt is recorded beside the failed one, which stays in the history. Sending exactly the same receipt twice records it once. A `receipt_key` sent again with different content is refused.
- **What the name and token prove.** BCC does not authenticate AIs: the `ai` name is what the sender says. The receipt token is given only with the assigned AI's instructions and packet, so it prevents mistakes (a receipt sent for the wrong assignment) and makes it hard for another program to send one in its place. It is not proof of who sent it. Nothing an AI sends counts until Jason accepts it.
- A receipt changes nothing else. It can't accept a manuscript, change a hold or approve itself.

**Duplicates and independence.** If the same AI already has the same task, scope, round, inputs, exact prompt, purpose and rules open, a second identical assignment is refused as a duplicate. A different AI, a different round, or a deliberate repeat (Jason's choice) gets its own assignment. Each AI's review stands on its own: one AI's receipt never completes another's assignment.

**Reuse.** Reuse requires the same prompt, purpose, rules, AI, round and inputs, explicit completion, current validation, retained output text and no decline by Jason. A valid receipt reporting partial work is not a completed result. Read retained output via `/api/receipt/ID/output?start=0&max_chars=20000`, following `next` until it is null. Receipt metadata stays compact; a name and fingerprint alone do not make the output retrievable. A reused result is a reference to earlier work, not a new review. If an input changes, the earlier result is marked **stale**. Because a substantive change in one chapter can affect conclusions elsewhere, results on other parts of the book also list the parts that changed since (`other_parts_changed`).

## What changed since you last looked

`GET /api/changes?since=REVISION&book=CODE` (the revision is in every resume answer). It lists:

- Jason's and the program's recorded actions since then;
- every file whose content changed, appeared, came back, went, or was dropped from the register (each with its reference and fingerprint);
- for one book, the packets and work results this makes out of date.

A file that was only re-read, or freed to the cloud, is not a change. Long lists come in pages (`files_total`, `next`); `until=` pins the answer while you page through it. A file that changes again while you page is listed in the next answer (`since=` the `until` you used). A revision newer than the record (after Jason restores a backup) is refused with HTTP 400: start again from the resume answer.

## Route 1: cloud AIs, through handoff packets

Cloud AIs can't reach Jason's PC. When Jason assigns a task, BCC writes a packet into the shared Dropbox folder:

`Dropbox\Moon Book\00 Catalog and Project Control\BCC Handoffs\`

| In that folder | What it is |
|---|---|
| `BCC CATALOG.md` / `catalog.json` | Every registered book, its folder status, its access for a review, and its current packets |
| `RETRIEVAL TEST.txt` | The access test (see below) |
| `CODE\CURRENT.md` | Which packets for that book are current and which are out of date |
| `CODE\CODE-Hnnn task date\` | One packet |
| `receipts\` | Where cloud AIs leave work receipts for Jason to import |

**Each packet contains:**

- `READ ME FIRST.md`: the book, the task, the next authorized action, holds, and what's included. Every item that couldn't be included is named, with the reason.
- `packet.json`: the same information as data. It records the generation time, the rule version and every file's reference (`ref`), version and fingerprint.
- `ASSIGNMENT.md` and `ASSIGNMENT.json`, when the packet is for an assignment: the exact prompt, the inputs, and how to send your receipt (with its token).
- `originals\`: the actual files (the accepted versions come from BCC's vault), grouped as manuscript, chapters, reviews, research and so on. Each fingerprint in `packet.json` is that of the copy in the packet. When two files share a name, or a name is too long for Windows, the copy's name ends in `~F123` (its BCC file ID); `packet.json` gives the original name.
- `text\`: extracted text of each document, for convenience.
- `book-record.md`: decisions on record and open issues.

**Tasks and what each packet carries:**

| Task | Carries |
|---|---|
| `review` | Manuscript, chapters, earlier reviews, control and outline files |
| `finishing` | The review contents plus research and change records |
| `research` | Manuscript, chapters, research, outline |
| `drafting` | Manuscript, chapters, research, prompts, change records |

Historical drafts are not included, and a missing old draft never makes a book "unreadable". Files in a folder Jason removed from a book's register are no longer that book's material.

A review recorded in a round is included only if it is provably that review: the same fingerprint, or the same name among this book's own files. A file of the same name filed under another book is not included, and the packet names it instead.

**The same packet is reused.** Asking again for a packet with the same book, task, AI and assignment, when nothing has changed, gives the existing packet. Jason can still ask for a fresh one.

**Out-of-date packets.** If a packet folder contains `OUTDATED - read this first.txt`, stop. Something it relied on has changed, and the notice says what. It could be:

- an accepted part
- a hold or the next action
- the book's chapter list
- the task's files: a new or edited review, a newer draft, or a file that is gone

Ask Jason for the current packet. Work done from an outdated packet must say which packet it came from. An outdated packet may also contain `FILES REMOVED.txt`. That means Jason cleared its copies to save space; its `packet.json` still lists every file and fingerprint it carried.

**Accepted versus newest.** A chapter item labeled *"(accepted)"* is the version Jason accepted. If it also says *"a newer, unaccepted file also exists"*, review the accepted one unless told otherwise.

**Retrieval test.** Before relying on this route, Jason writes `RETRIEVAL TEST.txt` and asks each AI to open it and report the code inside. A connection being available doesn't prove an AI can open this particular folder; the test does. BCC records each AI's result.

## Route 2: AIs on Jason's PC, through the interface

An AI with a browser or shell on Jason's PC (Claude Desktop, Codex) can ask BCC directly while the dashboard is running.

| Request | Returns |
|---|---|
| `GET http://127.0.0.1:8765/api` | Index, rules, rule version and the current record revision |
| `GET /api/resume/CODE?task=...&ai=NAME` | **Start here:** the compact resume answer (above) |
| `GET /api/read/REF?start=0&max_chars=20000` | A source's text in pages, with page fingerprints |
| `GET /api/changes?since=N&book=CODE` | What changed after revision N, and which results it affects |
| `GET /api/assignments?book=CODE` | Assignments and their receipts' states |
| `GET /api/assignment/ID` | An assignment card (prompt, inputs, rules; the receipt token is in your instructions or packet, not here) |
| `GET /api/receipt/ID` | A receipt: received, validated (BCC's check), Jason's decision, and whether it is still current |
| `POST /api/receipts` | Your work receipt for your own assignment (the only request that records anything) |
| `GET /api/books` | Every book: code, title, aliases, stage, folder status, file access counts, access for a review |
| `GET /api/book/CODE` | Outline, each part's accepted and newest versions, folders, holds, next authorized action, decisions, open work, packets |
| `GET /api/book/CODE/access?task=review` | Each item the task needs, with its access status (also `finishing`, `research`, `drafting`) |
| `GET /api/book/CODE/accepted/UNIT` | The accepted version of a part (`M` for the full manuscript): its record and the text of the exact accepted file |
| `GET /api/book/CODE/accepted/UNIT/original` | The accepted file itself, checked against its fingerprint |
| `GET /api/repair/RP<n>` | A surgical repair order from Jason: the base file and fingerprint, the paragraphs you may change, the protected ones, his acceptance checks, the rules, and the base paragraphs numbered. Change only those paragraphs; return the whole file and a CHANGES record. A change outside them blocks acceptance. |
| `GET /api/papers?q=PHRASE` | Jason's own papers containing the phrase (name, path, a snippet), and matching items in his Zotero library (title, authors, year, DOI, collections). Read-only. |
| `GET /api/sources/CODE` | The book's source register: each source's details, the claims it supports, and its status (in use; excluded, for the whole book or only some parts; or disproven) with Jason's reason, plus sources disproven in his other books. Read it before researching, and don't cite an excluded or disproven source. To add sources or suggest a status, write `CODE SOURCES.json` (`docs/Sources-Import-Format.md`); only Jason sets a status. |
| `GET /api/research/CODE` | Each research dossier (named `RES`): the structure check (sections present, missing, heading only) and Jason's readiness decision, and whether that decision is for the file as it is now. Never the text; read a dossier with `/api/read`. The check is not a verification of the research. |
| `GET /api/search?q=WORDS&book=CODE` | Matching chapters, research and reviews |
| `GET /api/file/ID` | A file's record, access status and extracted text |
| `GET /api/file/ID/original` | The original file. Refused, not downloaded, if it is online-only. Also refused if it was edited since the last scan, until a rescan records its new fingerprint. |
| `GET /api/work[?book=CODE]` | Every book with anything open: findings, review gaps, import conflicts, the next authorized action (and who it is assigned to), holds with the part they cover, open assignments |

The same answers are available without the dashboard running. The command line reads the request exactly as the web interface does, query included:

```
py -3 -m bookcc api "/api/resume/MOC?task=review&ai=Claude"
py -3 -m bookcc receipt my-receipt.json
```

This needs a shell in the program folder. Files can only be requested by their BCC reference, so no path outside the registered book folders can be read.

## Coming later, not in 0.4

- Recording findings sent by AIs straight into the issue list (findings still come in through Jason's import).
- Watching folders automatically, or anything that runs in the background or uses paid services.

A full review with no required source material, a missing required chapter, or `claims.complete` other than `true` fails validation. Receipt templates start with `complete: false`; set it to true only after completing the work. Reusing a receipt key with altered coverage or claims is refused. Jason's acceptance rechecks the recorded inputs and refuses withdrawn assignments.

## Direct connection (MCP, 0.4.19)

Claude Desktop, Claude Code and Codex on this PC can connect through `bookcc\mcp_server.py`, a bridge to the running program with no access of its own. It offers two tools: `bcc_get` (any `/api` path above, read-only; original files are refused, read their text instead) and `bcc_submit_receipt` (a work receipt for your own assignment, the same as `POST /api/receipts`). Start with `bcc_get /api/resume/CODE?task=...&ai=NAME`.

**To connect an AI app** (you do this; the program changes no app's settings). The program must be running for the AI to reach it.

- **Claude Desktop:** Settings → Developer → Edit Config, and add to `claude_desktop_config.json`:
  ```json
  {"mcpServers": {"book-command-center": {"command": "py", "args": ["-3", "C:\\Users\\jason\\Documents\\Book Command Center\\bookcc\\mcp_server.py"]}}}
  ```
  (If the file already has `mcpServers`, add the `book-command-center` entry inside it.) Then restart Claude Desktop.
- **Claude Code:** in a terminal: `claude mcp add book-command-center -- py -3 "C:\Users\jason\Documents\Book Command Center\bookcc\mcp_server.py"`
- **Codex:** add to `%USERPROFILE%\.codex\config.toml`:
  ```toml
  [mcp_servers.book-command-center]
  command = "py"
  args = ["-3", "C:\\Users\\jason\\Documents\\Book Command Center\\bookcc\\mcp_server.py"]
  ```
