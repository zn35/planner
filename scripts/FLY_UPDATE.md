# Fly shop report update (runs three times a day: about 10 am, 2 pm and 5 pm Denver time)

Goal: refresh `fly-reports.json` in this repo so the planner shows each shop's latest report. Commit and push only when something changed.

## Steps

1. Read the current `fly-reports.json`. Its `rivers` object maps each river id to a list of shop entries. Each entry has:
   - `shop`, `url`, `date` (the shop's own report date, `YYYY-MM-DD`);
   - `water` (water temperature as the shop states it, or null);
   - `conditions` (1–3 short sentences in plain words);
   - `flies`: a list of `{type, pattern, size, color}`, where `type` is `Nymph`, `Dry` or `Streamer`.
   - `hatches`: a list of `{bug, role, note}` — what the shop says is in the water now. `bug` is one of: `Midges`, `BWOs`, `PMDs`, `Tricos`, `Caddis`, `Stoneflies`, `Green Drakes`, `Mysis`, `Scuds & sow bugs`, `Eggs`, `Worms`, `Leeches`, `Terrestrials`. `role` is `main` (the shop calls it the main, primary or dominant food or hatch), `secondary` (called secondary, or a regular hatch such as afternoon BWOs) or `also` (sporadic, sparse, or just mentioned as in the water). `note` is a few words on timing, color or stage (e.g. `late morning to early afternoon`), or null.
2. Pull the latest `main` first (`git pull`). A GitHub Action (`.github/workflows/shop-pages.yml`) opens every shop page in a headless browser about 20 minutes before each run and saves what it shows:
   - `shop-pages/status.json` maps each `url` to `{ok, fetched, file, dates, error, last_ok}`.
   - `shop-pages/<file>` is the page's full visible text.
   For every entry, look up its `url` in `status.json`:
   - **`ok` is true:** read `shop-pages/<file>` and find the report date the shop shows (the `dates` list is only a hint; read the text). Do not fetch the page yourself.
   - **`ok` is false, or the url is missing:** try the page yourself (WebFetch, then the browser). If that also fails, keep the entry unchanged and list the shop as "couldn't check" in your summary.
   Then, for each entry:
   - **Same date as stored:** leave the entry exactly as it is (except: if it has no `hatches` field, add it from the same report).
   - **Newer date:** rebuild the entry from the new report:
     - `date`: the shop's date.
     - `water`: the water temperature, if stated.
     - `conditions`: flows and clarity, hatches, timing and tactics, in your own short words. Never paste long passages.
     - `flies`: every recommended fly, with type, pattern, size (`#18–22` style, en dash) and color exactly as the shop lists them. Use null when not given.
     - `hatches`: the insects and other food the report says are in the water now, with their role. Take them from the current report only, not from the page's general or seasonal hatch chart. If two foods are named together with no ranking ("midges and BWOs"), mark both `main`. If the report names none, use an empty list.
   - **Page can't be reached or shows no date:** keep the old entry unchanged. Never guess a date and never invent flies.
   - Some pages carry two rivers. Flies & Lies covers Deckers and Cheesman, so update both entries from the same report.
   - Orvis report pages (`fishingreports.orvis.com`) show the reporting shop's date. Use that date.
   - St. Peter's Fly Shop (Big Thompson, `stpetes.com/pages/big-thompson-fishing-report`) covers the river above and below Lake Estes in one write-up. Use only what applies below Lake Estes (the tailwater below Olympus Dam and the canyon): the "below Lake Estes" flow, conditions near the dam and downstream, and the flies the write-up recommends there. Leave out anything about the river above the lake (Rocky Mountain National Park, Moraine Park), except that it is iced over or closed, which can go in `conditions`. The report date is the "Latest Update" date. Take flies from the write-up only: the "Recommended Big Thompson Flies", "Fly Assortment" and "Collection" sections are store products, not part of the report, so skip them. If the write-up names no hatch, `hatches` is an empty list.
   - The Drift Fly Shop (Pueblo) posts each report as a new page, so its entry keeps the stable category URL (`https://thedriftflyshop.com/category/pueblo-tailwater/`). The Action finds the newest Pueblo report post and saves that post's text under the category URL; the file starts with `LATEST POST`, `POST TITLE`, `PUBLISHED` and `LAST EDITED` lines (also in `status.json` as `resolved`, `published`, `modified`). Use the report date from the post title or text (fall back to `PUBLISHED`). If `LAST EDITED` is newer than the stored date and the text changed, rebuild the entry as for a newer report but keep the post's own date. Each report starts with labeled lines: put the dam and downstream water temperatures in `water` (e.g. `48°F at the dam, 44–50°F downstream`) and flows and clarity in `conditions`. Flies are named in sentences, not a list: list each one the report names, with the size if given; midge or mayfly imitations tied to the surface hatch go under `Dry`, egg and worm (annelid) patterns go under `Nymph`, and leeches and streamers under `Streamer` (as for the other shops).
3. Set the top-level `checked` to the current time (ISO 8601 with the Denver offset). Set `updated` to today's date if any entry changed, otherwise leave it.
4. Validate: the file must parse as JSON, keep every river and shop that was there, and keep the same field names.
5. If any entry changed, commit with the message `Fly reports: <shops that changed>`. Otherwise commit with the message `Fly reports checked` (the `checked` time is new). Then push to `main`.
6. Finish with a short summary listing each shop and its report date, marking the changed ones.

## Rules

- Use only what the shop's page says. If a report is ambiguous, keep the old value.
- Do not add or remove shops or rivers. The list is managed by the owner.
- Do not edit any other file (the Action owns `shop-pages/`). In particular, never edit `fly-history.jsonl` or `fly-strip.json`: after each push that changes `fly-reports.json`, the `fly-history` Action adds every new or edited report to the history and rebuilds the strip file automatically.
