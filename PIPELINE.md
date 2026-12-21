# Book Index pipeline (for Claude's scheduled runs)

Two scheduled tasks drive this. Each starts a fresh session, so everything it needs is here, in this repo, or in the artifacts listed below.

- **Monthly master** (1st of each month): build the master index for the month after next (on Dec 1, build February).
- **Weekly sweep** (Mondays): re-collect, add anything new to the current and next month's masters, and publish a page for the coming week.

## Where things live

| What | Where |
| --- | --- |
| Source registry (the user edits it) | Sheet "Book Index Sources — Publishers & Authors", artifact `8e59b22d-aba6-41f8-a97b-726ed581741b`. Tabs: Publishers, Core sources, Authors. Read and write it with the Claude Docs connector (`guide` topic.sheets first). |
| Cloud collectors | this repo, `collect.py`, run by `.github/workflows/collect.yml` (Run workflow with `what` = probe, discover, pw, publishers, authors, locus, lj, kirkus, lists (= the last three), all). Results in `data/`. |
| Site build scripts | `site/`: `build.py` (Edelweiss raw → books.json + desc shards), `merge.py REPO_DIR` (adds PW + publisher sites), `refresh.py REPO_DIR PAGE.html:OUT.html:START:END …` (weekly: re-merges the cloud sources into already-published pages without the private Edelweiss pull), `variant.py NAME START END TITLE H1 LEDE SPRITEMAP` (writes `out/NAME/index.html` + `desc/*.json`; set `MERGED=books_merged.json`), `template.html`, `foot.html`. |
| Relay (browser → workspace, and cover sheets) | artifact "Book Finder Import Relay" `1d14dc03-e77f-4716-b61d-85df59de496f` (`site/relay.html`). Its assets hold the Edelweiss JSON pulls and the cover sprite sheets. Keep private data (Edelweiss descriptions) here, never in this public repo. |
| Published pages | Main finder `e288d45e-5390-4422-9c1d-a0cc34108d40`; Dec 2026 `6da285ea-fb11-4d86-b37b-45d574f8a9ad` = https://claude.ai/artifact/EYDSG7tuiGMMiKj74cFKnt; Jan 2027 `e4c14525-69e0-4416-82da-203c60dcb4e7` = https://claude.ai/artifact/VFN47roY1juxR6vMPF2238; Feb 2027 https://claude.ai/artifact/WQXK5xXedtkFsHPnjthgzm (preliminary, PW + publisher sites only: republish to this URL once the Edelweiss pull and covers are done); week of Nov 24 `4d0ef235-cc16-4561-9747-f4cec8d9ba64`; week of Dec 1 `0390d8e9-23cf-4c77-8818-06f89d21b014`; week of Dec 8 https://claude.ai/artifact/DMLq8zN8Ew5aqBRyu64Kje; week of Dec 15 https://claude.ai/artifact/XQf6b3bmgb8aSMdqMUCT3Q; week of Dec 22 https://claude.ai/artifact/5HVyeBFBaCbw8FgGev88bg; week of Dec 29 https://claude.ai/artifact/2ueetZ6GddNjeQBJbMUjc6. New month/week pages: publish_files, then declare_capabilities `{"assets": {}, "downloads": true}`. |
| Daily Roundup book beats ("In the news") | repo For3stpunk/daily-roundup, `data/*.json`, topics book-news / book-releases / book-reviews. |

## Monthly master, step by step

1. **Sync the registry.** Read the Publishers, Publisher directory and Authors tabs; write `sources/publishers.csv` (Include-ticked rows from Publishers, plus Include-ticked rows from Publisher directory with their Website as `releases_page`; run `collect.py discover` once for new ones to find a better listing page) and `sources/authors.csv`; commit and push. The Publisher directory tab is the publishersarchive.com directory (re-crawl with the `publishersarchive directory` workflow; it resumes and only fetches ids it hasn't seen).
2. **Cloud collection.** Dispatch the workflow with `what=all` (REST: `gh api -X POST repos/For3stpunk/book-index/actions/workflows/collect.yml/dispatches -f ref=main -f 'inputs[what]=all'`), wait for it, `git pull`. Write `data/publishers/_report.json` results back to the Sheet's Last checked / Notes columns.
3. **Edelweiss (needs the user's Chrome, signed in).** In an edelweiss.plus tab:
   - Catalog list: on Catalogs → Newly Added → All Publishers with the time frame "In Last Year", `window.items` holds every catalog id. Set the time frame back to "In Last 3 Months" afterwards.
   - Titles per catalog: `POST /api/list-views/items` with `{"pageProperties":{"resultType":31,"itemType":1,"listId":<catalogId>,"listSku":null,"itemsPerPage":50,"searchQuery":null,"startDateAdded":null},"sortProperties":{"overrideSortColumn":1,"overrideSortDirection":0},"filterProperties":{"hasFiltersSelected":false,"filteredListItemIds":[],"showHidden":false}}` → `unfilteredListItemIds`.
   - Pub dates: `POST api/v2/products/product?apiView=standard` with up to 100 skus; keep those in the target month.
   - Details: `POST api/v2/products/images,categories,contributors,audienceRanges,product?apiView=standard` and `POST api/v2/products/descriptions?apiView=standard,advanced` (50 skus each). Keep sku, ean, name, subName, contributorsWithType, supplier, pubDate, format, pages, BISAC categories, audience, language, status, jacketCover uri, summary or keynotes.
   - Run the loops in the background inside the page (store progress on `window`), poll with short calls, save the result to IndexedDB `bookfinder`/`kv`, then send it through the relay: open the relay artifact, press "Open Edelweiss sender", and from that new tab `postMessage({type:'bfchunk', name, text})` to `window.opener`, waiting for each `bfack`. Read the assets back with read_asset.
   - The site is flaky: 503s on first load, and a reload fixes broken page scripts. The extension's output filter blocks strings with `= & ?`, so replace those characters in anything you return.
4. **Covers.** Press "Open cover sender" in the relay (it opens an images-azf.edelweiss.plus tab). Ask the relay for the list (`bflist`, served from `covlist.json`, which you publish to the relay first: one `PUB|file.jpg` per book with a cover, in books.json order). Draw 100 covers per 1200×1800 JPEG sheet (10×10 cells of 120×180) and send each as `bfchunk` with a `blob`. Keep the relay tab in front: in a background tab its uploads stall. Then `copy_asset` the sheets into each page that needs them, and pass a sprite map (`{"sheets":[["/_blob/<id>",rows]|null,…],"miss":{}}`) to variant.py.
5. **Book Riot** comes from the cloud collector (`collect.py bookriot`: public posts found through the WordPress API, cumulative in `data/bookriot/mentions.json`, matched by ISBN or title + author; each match links to the posts). The user has no All Access membership, so skip the New Release Index. **Amazon** "Hot New Releases" needs a normal browser (Chrome); if unreachable, say so in the summary and carry on.
6. **Build.** In `site/`: put the Edelweiss pull in `raw.json` and the Daily Roundup book items in `feed_items.json`; run `START=YYYY-MM-01 END=YYYY-MM-31 python3 build.py`, then `python3 merge.py ..`, then `MERGED=books_merged.json python3 variant.py <name> …`. Test the page locally with Playwright before publishing.
7. **Publish** the month page (new artifact for a new month) and update the main finder. Send the user a short summary: counts by source, anything that failed, links.

## Weekly sweep

1. Steps 1–2 above with `what=all`. The Publisher directory tab is large: read its Include column alone (`B1:B2000`, `B2001:B2892`) and fetch only ticked rows.
2. If Chrome is available: Amazon (step 5). Book Riot is already in the cloud collection. Without Chrome, skip and say so.
3. Merge without re-pulling Edelweiss: read the published Dec/Jan masters and the current week page (Artifact read saves each page's HTML), then in `site/` run
   `TODAY=YYYY-MM-DD python3 refresh.py .. week.html:out_week.html:MON:SUN dec.html:out_dec.html:YYYY-MM-01:YYYY-MM-31 jan.html:out_jan.html:…`.
   It pools the pages' rows (so a PW title matches an Edelweiss record on any page), runs merge.py, keeps each page's own cover cells and desc shards, and prints what was added / newly matched by source. Run it once first with last week's `data/` (copy it aside before `git pull`) as a baseline: anything "added" in the baseline too is a match outside these pages, not new — drop it.
   Republish only `index.html` of each page (its desc/*.json files and cover sheets stay).
4. Week page for the week after the run (the Monday run on Dec 7 built Dec 14–20, "Week of Dec 15"), "New Book Releases — Week of <Tuesday's date>" (set the HTML `<title>` too: it names the artifact). If it doesn't exist yet, cut it from the refreshed month master with `python3 cut.py out_dec.html week.html MON SUN "Title" "H1" "lede"` (variant.py needs the private Edelweiss pull, which the weekly sweep doesn't have); it prints the cover-sheet blob ids the week needs. Then: publish it with `files` copying the master's `desc/NN.json` (two digits: `desc/00.json`…`desc/09.json`, as cut.py's `shards` 0–9; `{"artifact": <master's claude.ai/artifact/… link>, "path": "desc/00.json"}`; a one-digit path copies nothing) and capabilities `{"assets": {}, "downloads": true}`, copy the cover sheets its rows use (`cv[0]` indexes the master's `sprites`) with an asset copy from the master (10 ids per call), rerun cut.py with a blobmap.json (`{"<old id>": "/_blob/<new id>"}`) to point `sprites` at the copies, test with Playwright, republish.
   A week that spans two months (e.g. Dec 28 – Jan 3) takes both refreshed masters, comma-separated: `python3 cut.py out_dec.html,out_jan.html week.html MON SUN …`. Sheet numbers are shared across masters, so sprites merge by index; a sheet number both masters hold under different blob ids (the boundary sheet) goes to a new index. The second master's desc shards are offset by 20: copy its `desc/NN.json` to the week as `desc/(NN+20).json` — cut.py prints the map. Copy each cover sheet from the master it came from. cut.py leaves out month-only (`tba`) rows, which sit on the 1st.
   Keep the saved pages (`dec.html`, `out_*.html`) in the scratchpad, not in the repo: they carry Edelweiss metadata.
   `refresh.py` and `cut.py` strip the viewer skeleton that Artifact read wraps around a saved page, so their output can be republished as is.
5. Summary to the user: what was new this week, by source (PW, PW starred, Library Journal, Locus, Kirkus + Kirkus Stars, publisher sites, Book Riot, Amazon).

### Review and trade lists (added Dec 15, 2026; all in the cloud collect)

- **Library Journal Prepub Alert** (`lj`, src `LJ`): one post per publication month, `/story/prepub/Prepub-Alert-<Month>-<YYYY>-Titles`; the collector reads last month through 7 months ahead. Lines are `Surname, Given. Title. Publisher. Mon. YYYY. ISBN …. NNNp. $NN. GENRE`. New titles are added with `tba` (month only) and a genre mapped from LJ's. → `data/lj/prepub.json`.
- **Locus forthcoming books** (`locus`, src `LO`): https://locusmag.com/forthcomingbooks/, refreshed each quarter from the magazine (Dec issue covers Oct 2026 – Jun 2027). SF, fantasy and horror only; no ISBNs or days, so it matches by title + author surname and adds misses with a `locus-` key and `tba`. Code `h` → Horror, `ya` → YA; UK editions are skipped when the US one is listed. → `data/locus/forthcoming.json`.
- **Kirkus** (`kirkus`, src `K`, `kStar`, `kUrl`, `kVerdict`): runs after the others and looks up ISBNs due in the next ~10 weeks (from PW, LJ and publisher sites) with `/search/books/?q=<ISBN>`, then reads the review page for the Kirkus Star (`kirkus-star` class), verdict and pub date. Up to 200 lookups a run (per the run log), ~2.5 s apart; misses are re-checked after 14 days. Kirkus only annotates books other sources found; it never adds rows. → `data/kirkus/lookups.json`.
- The PW Translation Database was considered but its search stops at 2024, so it isn't collected.
- `refresh.py` rewrites each published page's `SRCN` source-name list, so older pages show "Library Journal", "Locus" and "Kirkus" instead of raw codes.
## Known gaps (Nov 30, 2026)

- Dec 21: first refresh of the Dec/Jan masters since LJ, Locus and Kirkus joined the merge (the Dec 15 sweep didn't republish them), so their LJ/Locus/Kirkus badges all appeared this week. Chrome wasn't connected: Amazon skipped. LJ's Nov, Dec 2026 and Jun, Jul 2027 alerts returned 0 titles (Dec/Nov may be unpublished URLs or a different slug; Jun/Jul not out yet). Kirkus looked up 200 of 1,018 pending ISBNs (cap 200 per run, not 400 as below). Publisher sites: Milkweed connection error, Astra House HTTP 202 with no listing, Erewhon timeout.

- Dec 14: refresh.py now also sets each page's `<title>` from its cfg title (the Dec/Jan masters were still named "New Book Releases Finder"). Chrome wasn't connected, so Amazon was skipped again; Astra House returned HTTP 520. Cloud collect took ~35 min.

- Dec 7: publisher-site scrapes often take page furniture as the title ("Search Icon" ×115 at New Directions, "Home" at Norton, "Cart (0 items)" at HarperCollins, "Reset your password" at Verso, "Filter:" at NYRB). merge.py now treats a title repeated 3+ times in one publisher file (or a known UI label) as junk: those books match by ISBN only, are never added on their own, and take PW's title when PW has the ISBN. The collector's title extraction for those sites still needs fixing (most "P" matches are ISBN-only).
- Dec 7: the Monday 12:23 UTC scheduled collect didn't run (last scheduled run Dec 2); the sweep dispatched it by hand.

- Dec 1, 2026 monthly run: Chrome wasn't connected, so February 2027 has no Edelweiss pull, covers or Amazon yet. The page is up with 167 PW titles; the next run with Chrome should do steps 3–4 for 2027-02 and republish to the Feb URL above (not a new artifact), then add February to the main finder if it's still kept up (it was last refreshed Nov 24).
- The scheduled run only has this repo attached, so `feed_items.json` (For3stpunk/daily-roundup) can't be fetched; "In the news" flags stay empty until that repo is added to the task.
- variant.py now writes the page's `<title>` from its TITLE argument (the static template title otherwise names every new artifact "New Book Releases Finder").

- PW returned no new reviews on Nov 30 (same 360; listing pages unchanged since Nov 24, likely the Thanksgiving-week issue). The collector now adds a cache-busting query and no-cache headers; if it stays at 0 next week, look at PW's page markup.

- Kirkus: discover pages are built in the browser and froze Chrome; `/search/books/?q=` is server-rendered and readable from GitHub, so a per-title lookup is the likely route.
- PW category pages only go back four pages (about 40 reviews each), so the PW file grows week by week rather than reaching far back.
- Publisher sites that block GitHub's servers (S&S, Macmillan, Bloomsbury, Kensington, Candlewick, Sourcebooks) rely on Edelweiss.
