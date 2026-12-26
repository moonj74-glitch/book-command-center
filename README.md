# Book Command Center (version 0.4.23)

The Book Command Center is a record of Jason Moon's books, the files that make them up, and the decisions made about them. It runs on your own PC. The dashboard opens in your web browser, but nothing goes on the internet: it runs only on this computer.

**What this first version does**

- **Book list:** includes 45 registered books from the catalog and subsequent additions. Their stages are marked *imported, unconfirmed* until you confirm them.
- **Scanning:** scans every registered book's folders, **read-only**. It reads names, dates and fingerprints, and the text of documents so you can search it. (Version 0.1 scanned only the four pilot books.)
- **Reading file names:** understands the new naming standard (`TEM C4v2 - Title.docx`) and the older styles in your folders (`TEM-Ch04-…-rev1`, `ETB_C9v2_…`, `WD-Ch02-…`, `Chapter-1-Final`, `Wrong_Size_of_the_World_Ch06_…`, and others).
- **Newest file vs. accepted file:** for every chapter it shows the **newest file found** and the **file you accepted**, side by side. Clicking **Accept** copies that exact file into the program's *vault*, so the accepted text is kept even if the original changes later.
- **Flags:** points out copies, files in the wrong book's folder, missing chapters, very short "chapters" (possibly a "received" reply rather than the work), an accepted file that was edited afterwards, a newer file than the accepted one, and store listings that disagree.
- **Search:** searches every draft, dossier and review it has read.
- **Editions and stores:** shows the editions and store listings imported from the Master Publishing Register and the Book Catalog.
- **Publishing Checker:** builds the manifest from your accepted chapters and runs your existing Publishing Checker. A PASS is text-only and is **not** publication approval.
- **Catalog export:** writes `CATALOG.md` plus one page per book, with a timestamp and revision number, for ChatGPT, Perplexity and your phone.
- **Acceptance evidence:** every acceptance records the file's fingerprint, where the decision came from (your decision here, your instruction in a chat, a review round), what it covers, and a note.
- **Records:** keeps a cleanup list, a full history of every decision, and automatic backups with a restore option. The vault of accepted files is mirrored into the backups, and **Verify** proves every accepted file still matches its fingerprint (repairing it from the mirror if needed).

**New in 0.2 (October 10)**

- **Chapter list per book.** You set the parts a book must contain, in reading order (for example `INT, C1-C15, CON`). A Publishing Checker result is **certified** only when the text matches *and* every listed part was included. With missing or unlisted parts, a clean match is shown as **NOT CERTIFIED**, never as PASS.
- **Old results go out of date automatically.** Accepting or withdrawing a part, or changing the chapter list, marks earlier checker results as out of date.
- **Finishing and source clearance.** Each book has an **Issues** page:
  - review rounds, with each reviewer's coverage recorded
  - every finding kept as an issue with a stable ID (WS-0001…), imported once and never duplicated
  - categories: mechanical, editorial, online source check, physical-book request, your decision
  - statuses up to "resolved-verified" or "rejected with reason"
- **An honest verdict.** The book page says **"Only physical-book lookups remain"** only when that is true. Otherwise it lists what is still open.
- **Physical-book lookup list.** It names the book, edition, page, question, the manuscript passage, and what was already tried online. A request that doesn't name the routes already tried stays an online check.
- **0.2.1, findings traceability (after GPT's review of the import format):**
  - Rounds, reviews and findings carry stable keys, so re-importing never changes a recorded decision.
  - Each round records the reviewed manuscript's version and fingerprint, and each review its file.
  - Each reviewer's own observation is kept, so disagreement isn't lost.
  - Several partial reviews from one reviewer can add up to complete coverage.
  - "Verified" requires the repaired file, what was checked and who checked it.
  - An edit marks resolved issues for recheck too.
  - A CSV must be imported into a chosen round.
  - The verdict "physical lookups are the only open items" now requires at least one open physical lookup, and counts deferred and waiting items as unfinished.
- **0.2.2, findings format schema 3 (after GPT's second review):**
  - Findings are grouped by the underlying problem, not by passage. Two different problems in one passage stay two issues.
  - Every reviewer observation has its own key and names the exact review it came from (`review_key`). An observation that isn't linked to a recorded review keeps the review marked incomplete.
  - A re-import that disagrees with what is recorded (same key, different text, fingerprint or review file) is listed under **Import conflicts**. Nothing is overwritten. You choose **Keep recorded** or **Use the new value** and give a reason; both values and the reason stay in the history, and a decided difference is not raised again.
  - CSV files have one row per observation, with `finding_key`, `observation_key` and `review_key`.
  - "No open issues" is no longer confused with "review complete". While reviews are missing or partial, the page says **"Review incomplete: no open issues recorded yet"** and lists what is missing.
  - A manuscript fingerprint found only by file name in the folder scan is shown as **unverified** until you confirm on the round that it is the file the reviewers received.
**New in 0.4.23 (December 26): thirty repairs from a full code check**

- **Backups:** a copy that an interrupted backup cut short is made again, and a damaged vault file never replaces a good copy. A backup can be restored after the program folder moved, or on a new PC, as long as the vault (or its mirror) came along.
- **Scans:** a zip that was in use is read at the next scan, what you decided about a document inside a zip is kept, a deleted zip in Downloads takes its documents with it, one refused look at a file no longer sticks, and PDFs are read once the PDF package is installed.
- **Reviews:** a finding seen again in a later round is linked to that round's review, a corrected list of covered parts is shown as a conflict to decide, a lapsed approval can't come back, a fixed receipt no longer counts as failed, and a packet is out of date when either of two files with one name changes.
- **Pages:** pressing Enter in a Reason or Note box no longer decides anything. An action that fails is fully undone. Links to a section of a page work. A book with an unknown stage is still on Today. History finds words with accented capitals. A version may be typed "v2".
- **Names and chapter lists:** `Draft_2`, `Interlude_2` and "Chapter Twenty" with a title are understood, C01 is C1, and a range typed backwards is refused.
- **Notes and sources:** B12 and MP3 aren't note numbers, the full manuscript isn't checked as one chapter, and a longer DOI or address is another source.
- **Papers and Zotero:** papers with very long paths are listed, a Zotero library on a network drive opens, and group items open in their group.
- **Publishing Checker 1.9.2** is accepted for books with saved Checker options.

**New in 0.4.22 (December 25): the dashboard always says what happened**

- **Every page shows its message.** On a whole-book file's results page, History, Flags, Search, Across books, Physical lookups and a few others, the answer to a button was lost: a refused release approval, an EPUBCheck result or a Verify that found something came back to a page that said nothing.
- **Long messages:** a Verify that names hundreds of files shows the first part. It used to end on an error page, although the work was done.
- **Filters stay:** after you save an issue, or use a button at the top, the page comes back with the filter or search you had.
- **Publishing Checker 1.9.0 and 1.9.1** are accepted for books with saved Checker options. Only the December 18 build was, so those checks would refuse to run with the newer Checker.

**New in 0.4.21 (December 25): EPUB chapters and listening ZIP names**

- **EPUBs:** a chapter whose file name inside the EPUB has a space or an accent was left out without a word, so its search, and the check of an EPUB against your accepted parts, treated it as missing. It is read now.
- **Word files:** a non-breaking hyphen (twenty-one typed with Ctrl+Shift+Hyphen) is kept. It used to disappear ("twentyone"). A passage moved with tracked changes on is read once, where it is now, and a text file saved as "Unicode" (UTF-16) is read as text.
- **Listening ZIP:** the files are named by your listening rule, `01 - CODE C1v2 - Title.docx`, `02 - …`, and the ZIP holds only the parts. The list of fingerprints is in the ZIP's comment and in the record. Listening ZIPs already built stay as they are.
- The next folder scan reads every document's text again once, so it takes longer.

**New in 0.4.20 (December 25): repairs**

- **Citation checks:** a Bible reference (John 3:16), a decimal, a time, a large number such as 1,200, a page (p.12) or a year such as '69 is no longer taken for a note number.
- **Papers:** a paper that is only in the cloud is listed and no longer downloaded. A paper that is open in another program no longer stops the whole reading. Both are tried again next time.
- **Direct AI connection:** a search with spaces or accents no longer ends the connection.
- **Sources:** an excluded web address or DOI is no longer seen inside a longer, different one.
- **Word reports:** the tables carry their column widths, which some programs need.

**New in 0.4.19 (December 5): a direct connection for Claude Desktop, Claude Code and Codex**

The AIs on this PC can now connect to the program directly (Plan v2, Phase 4), instead of being given web addresses. The connection has no access of its own: an AI can do exactly what the local AI interface allows and nothing more. It can read the catalog, the books, search and the record, and send a work receipt for its own assignment. Accepting, approving, unlocking, moving, renaming, deleting, uploading and publishing stay yours, in the dashboard. It never sends original files, only their text.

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

**New in 0.4.18 (December 4): across books, and citation checks for each book**

- **Across books** (in the menu under Books): click **Compare the books now** to see passages that appear in more than one book, side by side, with how much they have in common: a case study or a paragraph you used twice. It reads the accepted text of every book and changes nothing. It finds near-word-for-word reuse (eight words in a row in common); a passage rewritten in other words isn't found.
- **Citations** (a new section on each book page): choose how the book cites its sources. Nothing is checked until you do. With **note numbers in the text and a Notes section at the end of each chapter**, **Check the accepted parts** shows, for each chapter, whether the numbers run 1, 2, 3 in the text and in the Notes, whether every number has its note and every note its number, any empty note, and any note citing a source you excluded or found disproven. It checks the numbering and the register, not whether each note supports its claim. Word's own footnotes aren't read as text, so a chapter that uses them shows no note numbers.

**New in 0.4.17 (December 4): Word reports**

- On a book's **Resume** screen, **Make a Word report** writes everything about the book to a Word file: where it stands, holds, the next action, what waits on you and on the AIs, every part with its accepted file and evidence, review issues, whole-book files and their release state, and the sources you excluded or found disproven.
- It goes to the export folder's `Reports` folder, never into a book's folders, under a new name each time, so an earlier report is never replaced. It is a snapshot: it approves, publishes and sends nothing.

**New in 0.4.16 (December 4): the paper library and Zotero**

A new page, **Papers** (in the menu under Books), searches your own papers and your Zotero library together. Type a phrase you remember.

- **Your papers:** name the folders that hold them in `config.json` as `papers_folders`, then click **Read the paper folders now**. They are read only (names, dates, fingerprints and text for search), never changed or moved. Only changed papers are read again. A folder that can't be reached keeps its papers on the list.
- **Zotero:** put Zotero's data directory in `config.json` as `zotero_dir`. Your Zotero library is opened read-only, so Zotero can stay open and nothing in it is ever changed. Each result has a **Show in Zotero** link.
- AIs on this PC can search both at `/api/papers?q=PHRASE`.

**New in 0.4.15 (December 4): the Resume screen**

Each book page has a **Resume this book** button (Pitch and Plan v2, section 5.4). The screen shows, in one place: the stage and the accepted parts with their evidence, holds, the next authorized action, what waits on you (each item links to where you decide it), what waits on an AI, what was done last, the working conversation (you can save its link there), the folders, and a button that makes a Resume handoff packet (every file in it is read first; one that can't be read is named as missing).

**New in 0.4.14 (November 24): source records, so excluded and disproven sources stay out**

Each book page has a new section, **Sources** (Plan v2, section 5.10): the book's research sources, kept apart from your own papers and the dossiers.

- **Where they come from:** the researching AI (Perplexity) writes `CODE SOURCES.json` in the book's folder, in the format in `docs\Sources-Import-Format.md`, and you click **Import**. Importing the same file again changes nothing.
- **An import only adds.** If the AI changes a source it sent before, the change waits for you, shown before and after, with **Apply** and **Reject**.
- **The status is yours:** in use, **excluded** (for the whole book, or only some parts, for example `C4 C6`), or **disproven**, always with your reason. The AI can only suggest one; its suggestion waits for you.
- **Excluded and disproven sources stay in the register** with your reason, so they don't come back. An AI reads the register before researching at `/api/sources/CODE`, which also lists sources disproven in your other books.
- **A dossier that cites one is flagged** in Research, naming the source, your reason and how it was found (its DOI, its web address, or its full title).

**New in 0.4.13 (November 24): production results, kept separate, and your release approval**

Each whole-book file in the Outputs section now opens a **Production results** page (Pitch and Plan v2, section 5.5) with four separate results for that exact file. No result stands in for another.

- **Source fidelity** (from 0.4.12): its text matches your accepted parts.
- **Format validation:** a **Run EPUBCheck** button records EPUBCheck's result, its counts and its version. It checks conformance with the EPUB standard only. It needs Java and EPUBCheck on the PC, named in `config.json` as `epubcheck_jar` (see Settings).
- **Reading inspection:** your own checklist: the contents and navigation, note links, pictures, reading order, and how it looks in the readers it's for. Each answer is fine, a problem, or doesn't apply; a problem needs a note.
- **Release approval:** your decision about that exact file. It's only possible when source fidelity matches (punctuation differences only if you tick that you've looked at them and accept them), EPUBCheck has passed (for EPUBs), your inspection is all fine, and no hold applies.
- Every result belongs to the file's fingerprint: a new version of the file starts with none. An approval **lapses by itself** when one of your accepted parts or the chapter list changes, and the book page shows "release approval lapsed".
- Approving publishes, uploads and sends nothing.

**New in 0.4.12 (November 22): source fidelity: is the EPUB really your accepted book?**

The book page's **Outputs** section now lists the whole-book files the scan found (EPUBs, PDFs and manuscripts; not the source PDFs in research folders), each with **Check source fidelity** (Pitch and Plan v2, section 5.5).

- The check reads the file's text and compares it with your accepted parts, in chapter-list order. It passes only when **every paragraph of every accepted part is there, in order**.
- **An EPUB with an older Chapter 6 fails**, and the page names the version it carries instead (for example "Carries WSW C6v3, not the accepted version").
- It also catches a changed word, a missing or added paragraph, and chapters out of order. Each difference shows the accepted text beside the file's.
- **Production dress is not a difference:** curly quotes and dashes, spacing, capitals, note numbers the EPUB adds, a contents page repeating the chapter headings, and a heading split over two lines are ignored. A changed or missing number (Apollo 11 for Apollo 13) is a difference. Punctuation that really differs is shown as "punctuation differs" and doesn't count as a wording change.
- **Text that isn't in your accepted parts** (title page, contents, copyright, notes) is listed for you to look at; it doesn't fail the check.
- Text only: notes, pictures and formatting are not compared. Passing is not EPUBCheck, a reading inspection or your release approval, and checking changes nothing.

**New in 0.4.11 (November 21): surgical repairs**

Each part's page has a new section, **Surgical repair** (Plan v2, section 5.7), for the fixes you give GPT.

- **Order a repair** of the accepted version: say which paragraphs may change (for example `12-14, 30`), which are protected (for example `1-5`), and your acceptance checks. The page lists the accepted text's paragraphs with their numbers so you can pick them.
- **Give GPT the order:** `/api/repair/RP1` holds the base file and its fingerprint, the paragraphs that may change, the protected ones, your checks, the rules, and the base paragraphs numbered.
- **When GPT's file comes back** and the scan finds it, each candidate shows its **repair check**: every change, paragraph by paragraph, with before and after, marked inside or outside the order, and whether a CHANGES record was found.
- **While the order is open**, a version can be accepted only if every change is inside the authorized paragraphs (new text next to them is fine, but not next to a protected paragraph). Anything else, a protected paragraph above all, is refused and nothing is accepted. Accepting an in-scope version closes the order.
- **A full rewrite instead?** Cancel the order (with a reason); then any version can be accepted as before.
- The check compares text only: formatting, notes and pictures are not compared. Passing it proves the changes stayed in scope, not that the repair is good: accepting is still your decision, and GPT checking its own repair approves nothing.
- Reviewed by ChatGPT (the plan) and Vibe (the code): new text against a protected paragraph is refused, repeated paragraphs (scene breaks) can't hide a removal, a file edited after the scan is refused, and an order made under an older text reader can't be checked.

**New in 0.4.10 (November 21): research dossiers: a structure check, and your readiness decision**

Each book page has a new section, **Research dossiers** (Plan v2, section 5.10). It lists every file named as a dossier (`RES`, for example `TEM C4 RES - Meteorites.md`). Source files kept in a research folder are not dossiers and are not listed.

- **Structure check.** For each dossier it looks for seven sections, each with a heading and something under it: assignment and scope; findings; claim-to-source ledger; source custody (what was actually read); quotations with locators; counterevidence and limits; readiness verdict. It names what is missing and which headings have nothing under them. It only says the sections are there; it never says the research is checked or right.
- **Your decision.** Next to the check you can record **Ready for drafting** or **Not ready**, with a note. The decision is kept for that exact file: if the file changes, the page says the decision is for an earlier version and no longer counts. Marking a dossier ready while the check finds sections missing needs a note saying why. Withdraw takes a decision back; both are kept in History.
- **For the AIs:** `/api/research/CODE` gives the same results and decisions, never the dossiers' text.
- A heading is found from the text alone (Word heading styles aren't kept by the scan): a Markdown `#` line, or a short line that doesn't end like a sentence, optionally numbered ("2.", "Section 3:", "IV)"). A placeholder such as "TBD" or "N/A", or a short capitalised line such as "Timeline", doesn't count as a section's content. Each decision records which version of these rules made its check.
- Reviewed by ChatGPT (the plan) and Vibe (the code); their points are tested in `tests/test_release_0410.py`.

**New in 0.4.9 (November 21): outputs from accepted parts (assembly and listening)**

This is step 3 of the plan ("Assembly and listening"). Each book page has a new section, **Outputs from accepted parts**.

- **Build manuscript** assembles the parts you accepted, in chapter-list order, into one Word file (each part on a new page, its first line as the heading) and one plain-text file. It is a working assembly of the text, not a print-ready file: pictures, footnotes and endnotes are not carried over, and table cells become plain paragraphs. The outputs list names every part where that happened.
- **Build listening ZIP** packs the accepted files themselves, byte for byte, named `01 - CODE C1v2 - Title.docx`, `02 - …` in chapter-list order (0.4.21; before that `01 C1 - Title.docx`, with a `manifest.json`). Every file in the ZIP is checked against its accepted fingerprint before the ZIP is recorded.
- **Output lineage.** Every output records the exact accepted version of each part. When you accept a different version of a part, withdraw one, or change the chapter list, every output built from the old version is marked **out of date**. Building again from unchanged parts reuses the same output; it never makes a duplicate.
- **Your approval** is of one exact file (by fingerprint), made only on the book page. When the output goes out of date, the approval lapses and is never carried over to a newer output, even if you later go back to the old version. While a hold applies to the book, an output can't be approved. Approving publishes or sends nothing.
- **Nothing partial.** An output is refused while the book has no chapter list, a listed part isn't accepted, an accepted part isn't on the list, a hold applies, or an accepted file no longer matches its fingerprint.
- **Word count.** The section shows the words in each accepted part and the book's total.
- Outputs are written only to the program's own `data\outputs\<CODE>\` folder, never to your book folders.

**New in 0.4.8 (November 15): repairs from a second independent review**

A second review covered scanning, handoff packets, assignments, the findings import and paged reading. Every repair below has a test that fails on 0.4.7.

- **Your record:**
  - A file kept only in the cloud (iCloud "online-only") kept losing its fingerprint and text after a restore. Every assignment using it then failed, and its packets went out of date. Now an unchanged file keeps them.
  - If a folder in your settings was written differently from how files are stored (for example with `/` instead of `\`), a missing drive could mark all its files "gone". It never does now.
  - A zip that can't be opened (damaged, or still syncing) no longer marks the documents inside it gone. It is named in the scan's list of unreadable files.
  - A zip holding one large file (such as an mp3 over the text limit) is now still indexed, skipping only that file.
  - The scan's "changed" count now counts only real changes. Before, online-only files and very large files were counted as changed at every scan.
- **Reviews and findings:**
  - A findings file that is refused now leaves nothing behind. Before, its review round and reviews could stay in your record. Wrong value types, such as a number where text belongs, are refused with a clear message.
  - A round with no reviews recorded now counts as an incomplete review. The book page can no longer say "physical-book lookups are the only open items" when no review was ever received.
- **The AIs:**
  - A change to any of an assignment's inputs now sends the AI to you ("ask Jason") instead of asking it again for work that can no longer pass.
  - `/api/changes` for one book now includes its issues, review rounds and import conflicts.
  - Word text boxes are read once, as their own paragraphs. Before, they were read up to four times and run into the text around them. Documents are read again at the next scan.
- **Handoff packets:**
  - Packets now carry originals up to the packet limit (`handoff_max_mb`, 300 MB), not just files under 25 MB.
  - A packet no longer says "Manuscript accessible" when the manuscript couldn't be copied.
  - Two files with the same name but different types (such as `GPT review.docx` and `GPT review.txt`) now get their own text files in a packet.
- **File names:** a standard name with a leading zero (`TEM C04v2`) is now part C4, as the older naming styles were already read.

**New in 0.4.7 (November 13): a failed update always puts the earlier version back**

- **The automatic rollback works whatever spelling Windows uses for the folder.** Windows can name one folder in two ways: its full name, or a short form like `C:\Users\RUNNER~1`. If your record named the program folder one way and the installer the other, a failed update stopped its own rollback with "Restore the complete vault to relocate this database". The new, broken version was left in place until you ran the restore command by hand. Now the two spellings are recognised as the same folder, and the earlier version and your record are put back by themselves. Paths really outside your vault are still refused. Found and fixed by the first run of the installer on a real Windows computer (GitHub's test machine).
- **The installer is now tested on Windows after every change**, with a made-up book only:
  - an update with its own test run;
  - a broken release rolled back with every program file and record as before;
  - the update's backup restoring the earlier version;
  - an update refused while the program is running.

**New in 0.4.6 (November 6): repairs from an independent review, and the whole program on GitHub**

- **A checker that crashed is no longer reported as "DIFFERENCES".** A Python program that stops with an error also ends with exit code 1, the code for differences. Now the result is DIFFERENCES only when the checker says so. Otherwise it is **ERROR - CHECKER FAILED** with the checker's own last message, and you run it again. The checker now runs in UTF-8, so an accented letter or a long dash can't crash it on Windows.
- **Only the saved report can make a PASS.** A pass now needs the report's own last line to say so. What the checker printed while running can no longer certify a run whose saved report is cut short.
- **The AIs' catalog no longer calls an old limited check a "PASS".** A check saved before 0.4.5 that was really a limited pass reads **PASS (LIMITED COVERAGE) - NOT CERTIFIED** in `CATALOG.md` and on the book pages too, as it already did on the dashboard.
- **Each book card on Today shows its latest text check:** **certified**, **limited check**, **check not passed** or **check out of date**.
- **Another program's cookie can no longer lock you out.** Browsers send every cookie set for 127.0.0.1, whatever program set it. One with an unusual value (a space or a bracket in it) used to hide the dashboard's own sign-in, so every page asked for a sign-in again.
- **A damaged catalog file no longer stops the program.** A missing comma, a missing stage, or the invisible mark old Notepad puts at the start of a file made every start fail with an error. Now:
  - the mark is fine;
  - anything else wrong is named, on the command line and on Today;
  - nothing in your record changes;
  - the books are read again once the file is fixed.
- **Clearer messages when starting:**
  - If a different copy of Book Command Center (another program folder) is using the same port, it says so and how to fix it. Before, it tried to sign you in to that copy, over and over.
  - If Scan Folders Only is running, it says so, instead of saying the dashboard would open by itself.
- **Copies made before a restore are pruned again.** Each is a full copy of your record. They were meant to be limited to the newest ten, but their names had changed, so none was ever removed.
- **Smaller repairs:**
  - original files downloaded from the dashboard are never kept by the browser;
  - a sign-in key is taken out of the address bar even when you were already signed in;
  - an old report is read only from this PC, never from a network path (on Windows, opening one can send your account's credentials);
  - a missing old report is called missing.
- **The whole program is in its GitHub repository:** the guide, the launchers, the docs and the plans, not only the code. Your catalog, the pilot books' file listings, your settings and your record are never in it, and the repository refuses them. Every change there is tested automatically on Linux (Python 3.8 and 3.13) and on Windows.

**New in 0.4.5 (November 6): a checker result you can trust, a sign-in, and the security repairs**

This version joins three pieces of work: 0.4.4 (the version you have), the security repairs from the review of October 28, and a correction to how Publishing Checker results are read.

- **A limited-coverage pass is never certified.** Publishing Checker ends with the same exit code for a full PASS and for PASS (LIMITED COVERAGE), when part of the files' content was not compared. Before, both counted as certified. Now the program reads the result line at the end of the checker's report:
  - only a full PASS, with every part on the chapter list included, is **certified complete (full pass)**;
  - a limited pass says **PASS (LIMITED COVERAGE) - NOT CERTIFIED**, and the report lists what was not checked;
  - a result line it cannot read is never treated as a pass.

  Checks saved by earlier versions are judged again from their reports. One marked certified that was really a limited pass is flagged on the book page.
- **A report that could not be saved is explained.** The checker's reports quote your manuscript, so it saves them only in a folder no other account can change. If it could not, the book page says so and what to check, and nothing is certified without a saved report.
- **The dashboard signs in your browser.** Start Book Command Center opens it with a one-time link, so only that browser can use the dashboard. Another web page, or another program on this PC, can no longer read your record or change it.
  - If you close the browser, double-click **Start Book Command Center** again. It signs your browser in to the dashboard that is already running; it does not start a second copy.
  - The black window shows the link too, in case the browser does not open by itself. Each link works once.
  - The AIs' read-only interface and their work receipts work as before.
- **Twelve security repairs** from a review of the code (October 28):
  - limits on the size of receipts, backups, archives and documents, checked before they are read;
  - originals are read only from your registered book folders, and accepted files only from the vault, with their fingerprints checked every time;
  - a restore checks every file before writing anything, keeps a safety copy, and a complete backup moved to another folder restores safely;
  - review findings stay with their own book and round;
  - if the database can't be opened, the message names the file.
- **It starts without the catalog file.** If `seed\books.json` is missing, the program still starts, with no books and a note saying where to put the file. `seed\books.example.json` shows the format. Your installed copy keeps its catalog: an update never removes it.
- **Python 3.8 still works.** Part of the repairs needed Python 3.9 or later; they now work on every Python from 3.8 on, which the launchers accept.

Tested in this cloud session, not on your PC (details under Tests):
- the whole suite on Python 3.8 and 3.13;
- an update from 0.4.4, and from a mixed 0.3.1 install;
- the launchers under Wine's Windows command interpreter;
- a real browser: signing in, every page, a second start, and a link that does not work twice.

**New in 0.4.4 (November 1): sturdier on your PC, and help inside the program**

- **Every launcher finds Python the same way.** Before, only Install or Update.bat looked where your PC keeps Python (the Python install manager's `pythoncore` folder). The others tried only `py` and `python`, so they could fail where the installer worked. Now all of them look, in order:
  - a `BCC_PYTHON` setting, if you made one;
  - the install manager's folders;
  - the python.org install folders;
  - `py`, then `python` (each only if it really starts Python 3.8 or later).

  If none is found, you get a plain message instead of an error. A `BCC_PYTHON` path copied with quotes (Explorer's "Copy as path") works too. In this cloud session the launchers were tested with Wine's Windows command interpreter, in each of these situations, including a user folder with `(`, `)`, `&` and spaces in its name. On your PC, a test runs the finder in Windows' own interpreter.
- **Starting it twice is harmless.** While Book Command Center runs, it holds a lock in its data folder from the moment it starts. So double-clicking Start Book Command Center.bat again:
  - opens the dashboard that is running, even while it is busy;
  - or, if the first one is still scanning before it opens, says so and leaves it to finish.

  Before, the second one scanned beside the first and then failed with an error. Scan Folders Only.bat and the installer also wait while it runs. If a different program has taken the port, it says so and how to change it.
- **Backups keep weeks of history.** Before, only the newest 40 backups were kept. Since one is made each time the program starts, a busy few days could push out everything older, including backups you made yourself. Now these are kept:
  - every backup you make (Back up now), and any backup you copy or rename;
  - the newest 20 automatic ones, and one for each of the last 26 weeks;
  - the newest 10 copies made before a restore;
  - every update backup.

  The System page shows how much space they take.
- **Help** in the menu shows this guide inside the program, with its contents beside it. After an update, Today shows a one-time note linking to what's new.
- **Search results** link to their book and part.
- Fixed: the install steps above named the 0.4.2 file. A test now checks that this guide, CLAUDE.md and the AI guide name the version that is installed.

**New in 0.4.3 (October 31): a clearer dashboard**

The program works as before: no change to the record, the AI interface or the installer. What changed is what you see.

- **Today** is the first page. It shows what is waiting for you, each with a count:
  - results to accept or decline;
  - receipts that failed BCC's check;
  - results now out of date;
  - files to place, folder suggestions, import conflicts and flags.

  Below are the books the AIs are working on, recent history, and every book. Type in the filter box, or pick a stage, to narrow the books down. Each book card shows a bar of how many parts you have accepted.
- **Work and results** lists every assignment and receipt in one place: waiting for you, failed, out of date, open, conflicts, decided. You can show one book or one AI.
- **Each result has its own page.** It shows what was asked (the exact prompt), what BCC's check found, the result itself (long ones in pages) and the AI's notes. You accept or decline there, after reading it. BCC checks the result again when you accept.
- **Each assignment has its own page,** with **Copy** buttons for the exact prompt and for the instructions an AI on this PC needs. A cloud AI gets the packet, with a button to copy its folder. When you assign work, this page opens by itself.
- **System** shows:
  - the running version and whether the database is healthy;
  - when you last backed up, with a **Back up now** button;
  - the result of the last install or update;
  - whether each folder is found.

  Use it to confirm an install. **Check it now** runs the full database check (a few seconds on a large record).
- **Book pages** start with an at-a-glance summary (stage, parts accepted, issues, flags, holds, next action, assignments, results waiting) and a menu of their sections.
- **The menu down the side** shows how many things are waiting. The search box is always at the top (press <kbd>/</kbd> to jump to it). Search can be narrowed to one book, and History can be filtered by words and by book.
- **Asks before undoing:** withdrawing an acceptance or an assignment, clearing a hold or the next action, declining a result, removing a folder. Long actions (a scan, a backup) show that they are working.
- **Dark mode** follows Windows, or choose it with the **Theme** button at the bottom of the menu. On a narrow window or a phone, the menu moves to the top. Printing leaves out the buttons.
- **Safer:** the dashboard uses only its own files, nothing from the internet. Each page tells the browser to run no script but the program's own, so text an AI sent can never act in the dashboard; it was already shown as plain text.
- Tested on Python 3.8, 3.11 and 3.13 (the whole suite on each), and in a real browser: theme, filters, copy buttons, confirmations, accepting a result, phone width.

**New in 0.4.2 (October 21): the two 0.4.1 builds combined**

Two different builds were called 0.4.1: Claude's (two independent reviews, sixteen repairs, a safer installer) and GPT's (completion, reuse and acceptance rules, an interrupted-copy rollback). 0.4.2 contains both, and every test from both (`tests/test_repairs_041.py`, `tests/test_release_041.py`, `tests/test_install.py`).

What an AI's work has to show:

- **Coverage is evidence about extracted text, not proof that an AI read or understood it.** Word notes, images and other content that text extraction leaves out still need the original document. You alone accept a result.
- **A read can't be faked.** Each page's fingerprint includes its place in the text, so the whole-text fingerprint shown on every page can't stand in for reading every page.
- **A full review needs source material, coverage of every required text, and the reviewer's explicit "complete".** With no manuscript and no chapters on record, a review is blocked and can't validate; without a manuscript, every part on your chapter list is required. Drafting and research can still start on a book with no text yet.
- **Text always belongs to the file it is shown for.** When a file changed and its new text couldn't be taken (too large, damaged, locked by Word, online-only, inside a changed zip), BCC no longer serves the earlier version's text. Text taken by an older text extractor is refused until the next scan. A "next page" link refuses a document that changed between pages.

Assignments, receipts and reuse:

- **Duplicates** compare the exact prompt, purpose and rules as well as the AI, task, parts, round and inputs. Changed instructions are new work; independent reviews and deliberate repeats stay separate.
- **Receipts:** the same receipt sent twice is recorded once, also under 0.4.0's older receipt keys and after a failed attempt. A corrected receipt is recorded as a new receipt, and the failed one stays in the history. A receipt key can't hide changed content. A wrongly typed field gets a clear answer, and a receipt saved by Notepad is accepted.
- **Reuse** returns earlier work only when it is complete, current, validated, not declined, and its text was kept. That text can be read in pages at `/api/receipt/ID/output`. A reused result is a reference to earlier work, not a new review.
- **Accepting** a result rechecks it, and refuses changed inputs and withdrawn assignments.
- **An assignment is for the AI it names.** Resume won't tell another AI to do it. Your holds appear on the assignment card and in `ASSIGNMENT.md`, and you are warned when you assign work on a held part. AI names are not verified identities: an AI on your PC that lies about its name could file a receipt for another AI's assignment. Your acceptance is the safeguard.
- **Packets:** each reviewer keeps its own current packet (parallel reviews), and so does an open assignment. Withdrawing an assignment marks its packet out of date.
- **What changed:** pages of `/api/changes` continue after the last file listed, so a file changing again while an AI pages can't push another out; it is listed in the next answer. After a restore from a backup, the record's revision keeps rising.

Measured on 0.4.2 (`tests\measure_workflows.py`, a 91,000-word stand-in book with 20 chapters; bytes are real HTTP responses, tokens are estimates at about 4 characters each, not measured usage). In each case, how much less an AI receives than with 0.3.2's routes:

- **Resume an assignment:** 38% less (36,645 → 22,740 bytes).
- **Repair one finding in chapter 6:** 33% less (63,596 → 42,515), with chapter 6's full text included once either way.
- **Find and read one changed chapter:** 95% less (809,160 → 39,376).
- **Whole-book review:** 49% less (1,558,719 → 802,388), because the chapters' text was matched inside the manuscript and paged once. The receipt validated with complete extracted-text coverage: evidence that the text was delivered, not that it was read or judged.
- **Repeat an unchanged request:** 811,082 → 286 bytes. BCC answers "nothing changed" and returns the existing packet. Nothing is re-read or re-reviewed, so this is a reference to earlier material, not new work.

The update itself:

- **Tested against the kind of install on your PC.** A database made by the real 0.3.1 code, with leftover 0.2.2 files beside it, was updated: every record kept, every page and AI request answering, the full test suite passing in the updated copy.
- **Backups and rollback.** If the backup can't be made or proven, nothing changes. If any check fails, the previous program and database are put back by themselves, and files the update added are taken out, including one only partly copied. Restoring a backup by hand later takes out only files that update added, never anything else in the folder.
- **Old program code is taken out.** Python files an earlier version left in `bookcc` or `tests` are removed during the update (they stay in the backup), so an old test can't fail a good update. Nothing else in the folder is touched.
- **No silent new install.** If the installer finds no Book Command Center in the folder, it stops and asks before making a new, empty one. An install whose program files were only partly copied (records there, no readable version) is updated, not treated as new.
- **Opened from inside the zip?** Install or Update.bat says to unzip the whole release first.

**New in 0.4.0 (October 18): saving the AIs' time and tokens, and keeping their work straight**

- **One answer to resume a task.** `/api/resume/CODE?task=review&ai=NAME` gives an AI what it needs in a few kilobytes:
  - the exact inputs, by reference and fingerprint, not their text;
  - the rules and your recorded authorization, holds and open decisions;
  - work done and awaiting you;
  - the next eligible action.

  It never treats a task's name as permission: with no next action and no assignment, the answer is "ask Jason".
- **Reading in pages.** `/api/read/REF` gives a document's text in pages, each with its place in the whole and a link to the next, so nothing is skipped. Each page carries a fingerprint of exactly its text, and each answer says what text extraction leaves out.
- **No reading the same text twice.** When a chapter's extracted text matches a stretch of the manuscript (ignoring whitespace), its text coverage can be credited there. This does not establish that images, notes or formatting match.
- **Assignments and work receipts.** You assign work to one AI (book page → **Assign work**, or `assign` on the command line). BCC records the exact prompt, the inputs and their fingerprints, and the rule versions.
  - **The AI reports back with a work receipt:** on this PC through `POST /api/receipts`, from the cloud as a file in the handoff folder's `receipts` folder (Handoffs → **Import work receipts**).
  - **Three separate states:** **received**, **validated** by BCC's own check, **accepted** by you. Only you accept, in the dashboard.
  - **A review needs complete source coverage:** checked page by page against extracted text, or declared by file fingerprint from a packet. Neither fingerprint method proves reading or understanding. An excerpt or summary never counts as full coverage.
  - **Duplicates and independence:** an accidental duplicate (same AI, task, parts, round, inputs, exact prompt, purpose and rules) is refused. Independent reviews by different AIs, separate rounds and deliberate repeats are kept.
- **Reuse, and what changed.**
  - A matching request returns a complete validated result only when it is current, has retained output text and has not been declined by Jason.
  - The same packet asked for again, with nothing changed, is reused rather than copied again (**new one even if nothing changed** makes a fresh one).
  - `/api/changes?since=N` lists exactly what changed after a known revision, and which packets and results that makes out of date. A result whose own inputs changed is marked **stale**; results elsewhere in the book name the parts that changed.
- **Two repairs.** The command line reads a request's query (`api "/api/search?q=words&book=WS"` used to answer "not found"). The global work list now includes books that have only a next action or a hold, with who the action is assigned to and which part each hold covers.
- **Install or Update.bat** (see *Install or update*). The release no longer carries `config.json`, so your settings are never overwritten; it carries `config.example.json` for a first install.

Claude reported the following 0.4.0 measurement on a 91,000-word stand-in book with 20 chapters (`tests\measure_workflows.py`), what an AI receives fell by 39% to resume an assignment and 95% to find and read one changed chapter. A repeated, unchanged request dropped from about 811 KB to 287 bytes. A whole-book review dropped by 49%, because no chapter was read twice. These are reported response sizes, not measured model token usage or a fresh 0.4.1 benchmark.

**New in 0.3.2 (October 16): repairs from a second full review**

- **A damaged file no longer stops the scan.** One half-synced or damaged zip used to stop the whole scan, so the dashboard didn't open and nothing from that scan was saved. Now that file is skipped and named in the scan message and the History, and it keeps its last known record.
- **Long paths are read.** The earlier scan could miss long Windows paths; the release includes extended-path handling and a Windows regression test. Held in Motion's audio folder already has one at 270, and 103 files in the four pilot books are over 220. They're now read like any other file. Vault copies of long-named files get a shortened name; the record keeps the real one.
- **Holds and next actions are saved at once.** Before, setting either one marked packets out of date without saving that. Closing the program could lose the marks, and in the meantime Scan Folders Only, Verify Record and the other launchers failed with "database is locked".
- **A refused import records nothing.** A findings file is checked in full first. A file with one unknown category used to leave its round and its first findings behind, even though the message said it was refused. Any dashboard action that fails part-way now leaves nothing behind.
- **Accepting is of what you saw.** A file edited after the last scan can't be accepted until you scan again and see its new text. Before, the vault got text the dashboard never showed you.
- **Removed folders stay out of the way.** The folder check no longer suggests a folder you removed from that book. Its files are no longer listed as "missing" in the book's task lists and packets.
- **Reviews are the book's own.** A review recorded in a round is matched to a file by its fingerprint, or else by name among this book's own files. Before, a generic name like "ChatGPT review.docx" could pull another book's review into a packet.
- **Counts match.** The book list's readable and online-only counts follow the same rules as each file's status, including files freed to the cloud.
- **The chapter list counts.** Changing a book's chapter list marks its packets out of date, because packets carry the list.

**New in 0.3.1 (October 16): repairs from a full review of 0.3**

- **Removed folders stay removed.** A folder you take out of the register no longer comes back when the program restarts, and its files stop counting as the book's straight away.
- **Files really in the cloud say so.** A file that was read earlier and has since been freed to the cloud now shows as online-only, not readable.
- **Files gone from a book are noticed** even when the book has no folders left in the register.
- **A stopped iCloud or Dropbox isn't "everything deleted".** If the drive itself isn't there, files keep their last known state and packets aren't marked out of date. The scan warns you instead.
- **Packets are exact.**
  - Two files with the same name no longer overwrite each other.
  - Long names are shortened, so the paths stay openable in Word and Windows.
  - The fingerprint and text recorded for a file are those of the copy actually in the packet.
  - A packet is written completely or not at all.
- **Out of date means out of date.** A packet is also marked **OUTDATED** after a scan if its task's files changed: a new or edited review, a newer draft, or a file that's gone.
- **Holds protect.** Accepting a new version of a part on hold (or a new full manuscript, which contains it) needs the **accept despite the hold** box. The history notes it.
- **Accepted text for AIs.** `/api/book/CODE/accepted/UNIT` gives the exact accepted version of a part. A file edited since the last scan isn't handed out under its old fingerprint.
- **Smaller backups.** Backups leave out the search text, which is rebuilt from the files. In a test with 5,850 documents, a 78 MB backup became 4.5 MB. After a restore, the next scan rebuilds search.
- **Dropbox space.** The Handoffs page shows the folder's size and can clear the copied files of out-of-date packets, keeping their records.
- **Book pages** show access for all four tasks. Decisions for WS no longer include WSW's or WSGL's. Version labels read "Mv1" / "C4v2" instead of "v1".
- **Five more books are registered**: Art Is Medicine, Famous and Strange, From Theosophy to the New Age, Knowing the Unknowable and Why We Tell Stories. That makes 45.

**New in 0.3 (October 14): the whole catalog, and real access for AIs**

- **Every book, not just the pilots.**
  - `scan_books` is now `"all"`.
  - Five newer books are registered: Christianity and Empire, Christianity Reimagined, The Global Reinvention of Jesus, What We Call Magic and When Science Got Lucky. Their stages are marked unconfirmed.
- **A folder register.**
  - A book can have several folders.
  - Each folder shows **found**, **not found** or **not checked**.
- **The folder check** (Folders page, or **Check Folders.bat**):
  - lists folder names only. It downloads nothing and changes nothing.
  - suggests folders that look like a book's, including misspellings and books with no folder yet.
  - You choose **Add to this book** or **Not this book**. A rejected suggestion isn't raised again.
- **Access you can trust.** Each file is shown as readable, online-only, missing, access denied, unreadable or unverified. Each book shows what a task needs, item by item, for example "Manuscript accessible; 1 review file unavailable: MOC Mv1 REV Meta.docx (not found in any scanned folder)". A missing old draft never makes a book "unreadable".
- **Next authorized action and holds** on every book page. Only you set them, and AIs are told to ask you when no action is set.
- **Read-only interface for AIs on this PC.** See `docs\BCC-AI-Access-Guide.md`. It cannot change anything, and answers only at 127.0.0.1.
- **Handoff packets for cloud AIs**, written to Dropbox (`00 Catalog and Project Control\BCC Handoffs`):
  - **What's in one:** the original files, extracted text, outline, decisions, holds and the next action, with every included file's version and fingerprint, and every missing item named.
  - **When one goes out of date:** if an accepted part, a hold or the next action changes, the packet is marked **OUTDATED**, both here and inside its folder.
- **Retrieval test** (Handoffs page): proves each AI can actually open the Dropbox folder before you rely on it.
- **More file names are read**, for example `01-Chapter-The-Mystery-of-Consciousness.docx`, numbered front and back matter, and "Editorial Candidate" manuscripts.

- **More text is read.** EPUBs, documents inside zip packs (listening packs, for example), and PDFs if the optional `pypdf` package is installed.
- **Names.** "HCD" files are read as HCDD. "NSH" is read by its folder: Natural Shaman normally, Not So Human After All inside that book's folder. When there's no folder to go by, the file is marked for you to confirm.

**What it never does**

- It never moves, renames, deletes, uploads or publishes your files.
- It writes only inside its own folder and, when you make a packet or a retrieval test, inside the handoff folder. Packets contain copies; your originals stay where they are.
- It never decides which version is final. You do.
- It never changes a book's stage on its own.
- It never sends email.

## Install or update

1. Close Book Command Center (its black window).
2. Unzip **Book-Command-Center-0.4.23.zip** anywhere, for example in Downloads (right-click → Extract All). It makes a folder named `Book Command Center 0.4.23`.
3. In that folder, double-click **Install or Update.bat**. It installs into `C:\Users\jason\Documents\Book Command Center`:
   - It stops if BCC is still running.
   - It backs up the database, the vault of accepted files, `config.json` and the current program into `data\backups\pre-update ... .zip`, and proves that backup before changing anything.
   - It replaces only the program files. `data\` and `config.json` are never touched.
   - It starts the installed copy on a spare port and checks the version, every record and real requests, then runs the tests. If any check fails, it puts the previous version back from the backup by itself.
   - If it finds no Book Command Center in that folder, it stops and asks before making a new, empty one (and names the OneDrive Documents folder if one is there). To update a copy kept somewhere else, give its folder: `Install or Update.bat "D:\Somewhere\Book Command Center"`.
4. Double-click **Start Book Command Center.bat**. Leave the black window open while you use it.
5. Check the result: the window ends with "Done. Book Command Center 0.4.23 is installed", the version, the record counts and the test summary. The same report is in `data\install-log.txt`. If it says FAILED, the reason is shown and the previous version is back in place.

To undo an update later: `py -3 -m bookcc.install --restore "data\backups\pre-update ... .zip"` in the program folder. (If Windows says `py` is not recognized, type the full path of Python instead of `py -3`; the System page shows it.) It puts back that backup's program, database, vault and settings, and takes out only the files that update added.

**A first install on a new PC** (no Book Command Center yet) is a separate, deliberate step. In a Command Prompt, in the unzipped release folder:

    py -3 -m bookcc.install "C:\Users\jason\Documents\Book Command Center" --new

It makes the folder, copies the program and `config.example.json` as `config.json`, and checks the new copy. Then edit `config.json` (Settings below) before the first scan. Double-clicking Install or Update.bat with no install found asks the same question and needs you to type yes.

Python is already on your PC (the Publishing Checker uses it). Nothing else needs to be installed.

## Using it

| To… | Do this |
|---|---|
| Open the dashboard again after closing the browser | Double-click **Start Book Command Center** again: it signs your browser in to the one that is running |
| See what is waiting for you | **Today** (the first page): results to decide, failed receipts, files to place, flags… each with a count |
| See every book | **Today** → **Books** at the bottom. Type in the filter box or pick a stage. |
| Check this install | **System**: version, database health, last backup, last update, folders found |
| Confirm a book's stage | Open the book → choose the stage → **Confirm stage** |
| Choose the accepted version of a chapter | Open the book → **Open** on the chapter → type why (optional) → **Accept** |
| Tell it what an unknown file is | **Needs a decision** → choose the book and part (C4, M, INT, CON…) → **Save**. Or choose **Not a book part**. |
| Find a passage | **Search** → type a few words you remember |
| Check the manuscript against the accepted chapters | Accept the chapters and the full manuscript (part **M**) → **Run Publishing Checker** on the book page |
| Update the catalog the AIs read | **Export catalog** (top right) |
| Set a book's chapter list | Book page → **Chapter list** → type `INT, C1-C15, CON` → **Save** |
| Bring in review findings | Book page → **Open the issue list** → **Import findings** (format: `docs\Findings-Import-Format.md`) |
| Get the library list | **Physical lookups** (top menu) → **Save this list as a file** |
| Prove nothing accepted has been lost | **History** → **Verify the record**, or double-click **Verify Record.bat** |
| Rescan after new files arrive | **Scan folders now** (top right) |
| Find each book's folders | **Folders** → **Run the folder check** → **Add to this book** / **Not this book** |
| Tell the AIs what to do next | Book page → **Next authorized action** → **Authorize** |
| Protect a part from changes | Book page → **Holds** → **Add hold** |
| Give a cloud AI a book | Book page → **Make a packet** (choose the task) → tell the AI the packet ID |
| Check an AI can open the Dropbox folder | **Handoffs** → **Write the test file** → ask the AI for the code → paste its answer → **Record** |
| Give an AI a piece of work | Book page → **Assign work** (AI, task, parts, the exact prompt) → the assignment page opens: **Copy the prompt** (and **Copy the instructions** for an AI on this PC), or **Make a packet for this assignment** for a cloud AI |
| Bring in cloud AIs' work receipts | **Handoffs** → **Import work receipts** |
| Accept or decline an AI's result | **Work and results** (or Today) → **Review and decide** → read it → **Accept this result** / **Decline** (only validated results can be accepted) |
| Back up now | **System** → **Back up now** (a scan also backs up first) |

**Online-only files.** If an iCloud or Dropbox file is "online-only," the scan lists it without downloading it. That means no fingerprint and no search text for that file. If you want a book fully indexed, right-click its iCloud folder and choose **Always keep on this device**.

## Settings (config.json, edit with Notepad)

A first install copies `config.example.json` to `config.json`. Updates never change `config.json`.

- **`workflow_rules`:** the name and version of your book workflow guide, if you want it recorded with every assignment, e.g. `"Book Creation and Publishing Guide v1.14"`. Left out, assignments say "not recorded in BCC".
- **`scan_books`:** `"all"` (with the quotes) scans every book. For a test, list codes instead, e.g. `["HIM", "WS"]`.
- **`handoff_dir`:** where handoff packets go. Its parent folder must already exist.
- **`export_dir`:** where the catalog is written. To let ChatGPT and Perplexity read it through Dropbox, set it to, for example: `C:\\Users\\jason\\Dropbox\\Moon Book\\00 Catalog and Project Control\\Live Catalog`
- **`scan_downloads`:** leave this `false`. Downloads is only a fallback.
- **`papers_folders`:** the folders that hold your own papers, for the Papers page (0.4.16), for example `["C:\\Users\\jason\\Dropbox\\Moon Book\\Loose Papers"]`. Read-only.
- **`zotero_dir`:** Zotero's data directory (in Zotero: Edit, Settings, Advanced, Files and Folders), for example `"C:\\Users\\jason\\Zotero"`. Read-only (0.4.16).
- **`epubcheck_jar`:** for the **Run EPUBCheck** button (0.4.13). Install Java, download EPUBCheck from w3c.github.io/epubcheck, unzip it, and put the path of `epubcheck.jar` here, for example `"C:\\Users\\jason\\epubcheck\\epubcheck.jar"`. Left as `null`, the button explains this and records nothing.

Book codes follow the Book File Naming Standard v1.2 (in `docs`): for example ODF = Ordinary Defiance and NSH = Natural Shaman. Inside the Master Publishing Register only, its "OD" and "NSH" mean Ordinary Defiance and Not So Human After All, and the program reads them that way.

## Where its own files are

Everything the program creates stays inside its own folder, under `data\`:

| Folder | What it holds |
|---|---|
| `data\bookcc.db` | the database |
| `data\vault\<CODE>\<part>\` | exact copies of accepted files, plus the Publishing Checker manifest |
| `data\backups\` | automatic backups (before every scan) and manual ones (**Back Up Now.bat**) |
| `data\reports\` | Publishing Checker reports |
| `data\export\` | the readable catalog (unless you change `export_dir`) |

**To restore a backup**, open a command window in the program folder and run:

```
py -3 -m bookcc restore "data\backups\<file>.db"
```

The current database is kept first, so a restore can itself be undone.

## Tests

Double-click **Run Tests.bat**. The tests build stand-in copies of the four pilot folders from their real file listings (with made-up contents) and check:

- name reading
- scanning, including that it changes nothing
- accepting and the vault
- flags
- export
- backup and restore

When the Publishing Checker is present, they also run a real PASS and a real DIFFERENCES check.

The 0.3 tests add **The Mystery of Consciousness**, a book that was never a pilot, built from its real file listing. They check that:

- every registered book is listed with its real access status
- the folder check suggests folders and you decide
- the book can be read through the AI interface, original file included
- a missing review is named and a misplaced review stays with its own book
- repeated scans change nothing
- packets are traceable and go out of date
- the AI interface refuses changes and requests from anywhere but this PC

The 0.3.2 tests (`tests/test_repairs_032.py`) check each repair above. Twelve of the thirteen fail on 0.3.1; the thirteenth checks that a file really deleted from a registered folder is still reported missing.

The 0.4.0 tests (`tests/test_release_040.py`, `tests/test_install.py`) check, through real requests and real command-line runs:

- the two repairs (both fail on 0.3.2);
- that pages leave nothing out and changes are named exactly;
- that a chapter differing by one word is not treated as inside the manuscript;
- that a review read in part, read from excerpts, or cited with a forged page fingerprint is not validated;
- that independent reviews stay independent, duplicates are refused, unchanged work is reused, and changed inputs make results stale;
- that reading changes nothing in the record;
- that the installer keeps your data and settings, refuses while BCC runs, and puts the previous version back when a check fails.

The 0.4.2 tests keep both 0.4.1 builds' tests:

- `tests/test_repairs_041.py` (17): one per repair from Claude's two reviews. Each fails on the code before its repair.
- `tests/test_release_041.py` (12): GPT's checks of missing sources, changed instructions, declined and incomplete reuse, stale acceptance, receipt-key conflicts, bounded retained output, and rollback after an interrupted file copy. Each failed on 0.4.0.
- `tests/test_install.py`: a database made by 0.3.1 (and one from before 0.3, without holds) brought to exactly the current layout with its records kept; no new install without asking; a partly copied install updated; old code taken out and put back on rollback; no change at all when the backup can't be made; a manual restore takes out only what the update added.

The 0.4.3 tests (`tests/test_dashboard_043.py`) check the dashboard:

- every page answers and changes nothing;
- pages use only the program's own files and carry the policy that blocks injected scripts;
- text an AI sent is shown, never run;
- a long result reads in pages, and you decide on its page;
- an assignment's copy text is right;
- Search and History filters work;
- the System page and Back up now work (the full database check runs only when you ask, since it pauses everything for a few seconds on a large record);
- an out-of-date packet is never offered as current, and pressing Enter in a decision's note box decides nothing;
- an error page says nothing was changed.

The whole suite passes on Python 3.8 and 3.13 (3.11 too, through 0.4.4).

The 0.4.4 tests (`tests/test_robustness_044.py`):

- backups keep weeks of history and never remove yours;
- starting twice opens the running dashboard and scans nothing;
- another program on the port is named plainly;
- every launcher uses the same Python finder, with Windows line endings. On Windows, the finder runs in the real command interpreter and must find a working Python.
- The Help page and the version named in every guide are checked too.

The 0.4.5 tests:

- `tests/test_checker_coverage.py`, `tests/test_checker_report_saving.py`: a full PASS, a limited-coverage pass, differences and errors are told apart, on the book page too; a check saved before 0.4.5 is judged from its report; a report that could not be saved is explained and never certified; the program starts, and the dashboard explains it, without the catalog file.
- `tests/test_cloud_security.py`, `tests/test_restore_security.py`: the twelve security repairs, with signing in, oversized and malformed requests, unsafe paths, archives and restores.
- `tests/test_roundtrip_synthetic.py`: a backup and restore of a made-up record, and the example catalog.
- `tests/test_release_048.py` (0.4.8): one or more tests for each repair from the second review; each fails on 0.4.7.
- `tests/test_release_0419.py` (0.4.19): the direct AI connection: the conversation an AI app has with it, only `/api` paths and never original files, a clear answer when the program isn't running, it runs from any folder, and, end to end against the real dashboard on a free port, an AI reads through it but a receipt with a wrong token changes nothing.
- `tests/test_release_0420.py` (0.4.20): the repairs above, each failing on 0.4.19
- `tests/test_release_0423.py` (0.4.23): the thirty repairs, each failing on 0.4.22
- `tests/test_release_0422.py` (0.4.22): every page shows its message, long messages, filters kept, and the known Publishing Checker builds
- `tests/test_release_0421.py` (0.4.21): EPUB chapters with a space or accent in the file name, non-breaking hyphens, listening ZIP names
- `tests/test_release_0418.py` (0.4.18): across books (a passage in two books is found, other text isn't, and the page shows them side by side) and citation checks (nothing checked until a style is chosen, notes in order, numbers out of order or missing, an empty note, a note citing a disproven source, and the book and check pages).
- `tests/test_release_0417.py` (0.4.17): Word reports: the report holds the book's state and is a well-formed Word file, a new name each time, nothing written into the book's folder.
- `tests/test_release_0416.py` (0.4.16): the paper library and Zotero: a remembered phrase finds the paper, only changed papers are read again, gone ones are marked but an unreachable folder keeps its papers, the folders are never changed, and a miniature Zotero library is searched read-only (attachments and deleted items left out).
- `tests/test_release_0415.py` (0.4.15): the Resume screen shows the book's state and changes nothing, says AIs will ask first when no action is authorized, and the working conversation is a link only when it is a web address.
- `tests/test_release_0414.py` (0.4.14): source records: an import adds and a repeat changes nothing, a changed entry and an AI's status suggestion wait for you, your status needs a reason and can be limited to parts, a dossier citing an excluded or disproven source is named (also across books), a bad or changed file is refused whole, and the API and book page.
- `tests/test_release_0413.py` (0.4.13): production results: EPUBCheck (mocked), the reading inspection and the release approval of one exact file, an approval refused while a result is missing or failed, punctuation differences needing your tick, results belonging to the exact file, and an approval lapsing when a part changes.
- `tests/test_release_0412.py` (0.4.12): source fidelity: the accepted text in production dress matches (a contents page and added note numbers too), an older chapter fails and is named, a changed word, missing or added text and chapters out of order fail, a book without every part accepted can't be checked, research PDFs aren't candidates, a changed number, words glued to a chapter opening and a repeated paragraph fail, and the page changes nothing.
- `tests/test_release_0411.py` (0.4.11): surgical repairs: an in-scope repair accepted and the order closed, a change outside the order or to a protected paragraph refused, added text next to an authorized paragraph, the base itself refused, a changed base, cancelling, the order rules, the AI's card and the part page changing nothing.
- `tests/test_release_0410.py` (0.4.10): research dossiers: the structure check (missing, heading-only, Word-style and numbered headings, sentences that aren't headings), only RES files listed, the decision kept for the exact file, ready-with-missing-sections needs a note, the API never gives text, the book page changing nothing.
- `tests/test_release_049.py` (0.4.9): outputs from accepted parts: the milestone (a changed chapter flags the listening ZIP out of date), reuse, approval that lapses, manuscript order, refusals, the book page changing nothing, and the points from GPT's and Vibe's reviews (a renamed file gives a new ZIP, what a manuscript leaves out is named, no approval under a hold).
- `tests/test_install_synthetic.py` (0.4.7): the installer end to end on a made-up book, so it runs on Windows in the GitHub test run, and the folder-spelling repair (it fails before the repair).
- `tests/test_release_046.py`: one or more tests for each 0.4.6 repair; each fails on 0.4.5.
- `tests/test_reconcile_045.py`: the sign-in page works under the dashboard's security policy; the launcher's link and a second start's link each sign in once; old, wrong and odd keys are refused; the folder checks work on Python 3.8.

Some older tests use your real catalog and the pilot books' file listings, which are in your program folder but not in the code repository. Without them, those tests are skipped and say why. Two tests need a real Publishing Checker folder (set `PUBLISHING_CHECKER_DIR`).

One test makes a real 280-character Windows path; it runs only on Windows.

## Next phases (see Book Command Center Plan v2)

| Phase | Adds |
|---|---|
| 2 | Handoff packets and their validation, the prompt log and duplicate-assignment check, research readiness, review rounds with finding IDs, the surgical-repair path |
| 3 | All books, the paper library, Zotero |
| 4 | Direct connection for the Claude Desktop app and Codex |
| 5 | Production checks and Word reports |
| 6 | Audiobook pipeline |
