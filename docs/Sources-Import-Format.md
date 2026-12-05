# Sources Import Format, version 1 (for Perplexity, GPT, Claude and other AIs)

The Book Command Center keeps a **source register** for each book: the sources its research uses, kept apart from Jason's own papers and the research dossiers. Sources that were **excluded** or **disproven** stay in the register with Jason's reason, so they aren't brought back later.

**Before researching, read the register:** `/api/sources/CODE` lists every source, its status and the reason, and the sources disproven in other books.

**To add sources,** write one file in the book's folder and tell Jason. He imports it on the book page (Sources).

**File name:** `CODE SOURCES.json`, for example `TEM SOURCES.json`. Keep one file per book and add to it; don't start a new one each time.

## Rules

1. **Every source has a stable `key`** that never changes, for example `TEM-S001`. Re-importing the same keys never makes duplicates.
2. **An import only adds.** A new key is added as *in use*. A known key with different details is **not** changed: the change waits for Jason as a proposed change, shown before and after.
3. **Only Jason sets a source's status.** To suggest that a source should be excluded, or that it is disproven, put `proposed_status` and `proposed_reason` on its entry. It waits for him; it changes nothing by itself.
4. **Report only what is true.** `access` says what was actually read: `full_text`, `abstract` or `not_accessed`. It is about the source as a whole: reading the full text once doesn't mean every claim linked to it was checked, so give each claim its own `locator`. Never invent a DOI, an edition, a page or a web address; leave a field out if it's unknown.
5. **Don't cite a source that is excluded** for the part you are researching, or **disproven** in any book, unless Jason asks for it. If you meet it again, say so in the dossier. A dossier that cites one (found by its DOI, its web address, or a title of four words or more) is flagged on the book page.

## The file

```json
{
  "format": "bcc-sources",
  "version": 1,
  "book": "TEM",
  "sources": [
    {
      "key": "TEM-S001",
      "title": "Meteorites and the Early Solar System II",
      "authors": ["Lauretta, Dante S.", "McSween, Harry Y."],
      "year": 2006,
      "doi": "10.2307/j.ctv1v7zdmm",
      "url": "https://www.jstor.org/stable/j.ctv1v7zdmm",
      "edition": "1st",
      "access": "abstract",
      "supports": [{"unit": "C4", "claim": "Chondrules formed in brief heating events.", "relation": "supports",
                    "locator": "ch. 3, p. 54", "res": "TEM C4 RESv2.md"}]
    },
    {
      "key": "TEM-S002",
      "title": "A paper later retracted",
      "year": 2011,
      "access": "full_text",
      "supports": [],
      "proposed_status": "disproven",
      "proposed_reason": "Retracted in 2014 (Retraction Watch, 12 March 2014)."
    }
  ]
}
```

| Field | Required | What it holds |
|---|---|---|
| `key` | yes | The stable id, unique in the file |
| `title` | yes | The source's title |
| `authors` | no | A list of names |
| `year` | no | A number, like `2006` |
| `doi`, `url`, `edition` | no | As printed; leave out if unknown |
| `access` | no | `full_text`, `abstract` or `not_accessed` (the default) |
| `supports` | no | A list of `{"unit": "C4", "claim": "..."}`; `unit` may be left out for the whole book. Each may also have `relation` (`supports`, `challenges` or `background`; supports if left out), `locator` (the page or section the claim rests on) and `res` (the dossier file it came from) |
| `proposed_status`, `proposed_reason` | no | `excluded` or `disproven`, with the reason: a suggestion for Jason |

A file with an error (bad JSON, a missing key or title, a repeated key, another book's code) is refused whole, and nothing is imported.
