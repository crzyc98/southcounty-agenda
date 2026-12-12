# South County Agenda: build task list

Goal: every Saturday, publish a plain-English preview of the coming week's public meetings in all nine South County towns (Charlestown, Exeter, Hopkinton, Narragansett, New Shoreham, North Kingstown, Richmond, South Kingstown, Westerly), as a static site plus an email.

Unofficial site: no state or town seals, no "official", no .gov address, and a disclaimer on every page.

Suggested stack: Python 3.12, httpx, BeautifulSoup, pdfplumber, Jinja2, editor-reviewed summaries, GitHub Actions for the weekly run, Cloudflare Pages for hosting.

## 1. Project setup
- [x] Add `pyproject.toml` (uv or pip) and a `src/sca/` package
- [x] Lay out folders: `src/sca/sources/`, `src/sca/build/`, `templates/`, `data/`, `site/`
- [x] Add `config/towns.yaml` with each town, its platform and its agenda URLs
- [x] Add a `Meeting` model: town, body, date, time, location, agenda_url, agenda_text, source, fetched_at
- [x] Add ruff, pytest and a basic CI workflow

## 2. Weekly meeting list (the backbone)
- [x] Scrape the RI Secretary of State Open Meetings upcoming list, filtered to the nine towns
- [x] Parse body name, date, time and the meeting dashboard link for each entry
- [x] Map each meeting to the right town even when the body name doesn't include the town
- [x] Resolve the agenda file link from each meeting's dashboard page (it loads on click, so check the network calls it makes)
- [x] Save the week's list to `data/<week>/meetings.json`

## 3. Agenda text, per platform
- [x] ClerkBase HTML agendas (South Kingstown, Narragansett, Westerly, Richmond, Exeter, New Shoreham): build the URL from the meeting date, fetch and clean the text
- [x] North Kingstown: CivicPlus AgendaCenter (it has an RSS feed)
- [x] Charlestown: IQM2 portal (it has a calendar RSS feed)
- [x] Hopkinton: PDF agendas on the town site
- [x] Fallback for anything else: the agenda PDF from the state portal, read with pdfplumber
- [x] Cache raw downloads in `data/<week>/raw/` so reruns don't refetch
- [x] Polite fetching: a real User-Agent, rate limits, retries with backoff

## 4. Summaries
- [x] Prompt that turns one agenda into 2 to 4 plain-English bullets, flags votes, public hearings and money items, and never invents anything not in the agenda
- [x] Score each meeting for "worth watching" (zoning, budgets, big contracts, public hearings)
- [x] Write a short intro for each town and a "Worth watching" top section for the week
- [x] Store summaries in `data/<week>/summaries.json`, keyed by meeting, so edits survive reruns
- [x] Spot-check a week by hand against the real agendas before launch

## 5. Site build
- [x] Turn the current `index.html` preview into Jinja2 templates (week board, worth watching, town by town, about)
- [x] Generate `site/index.html` for the current week and `site/archive/<week>/` for past weeks
- [x] Link every item to its official agenda
- [x] Add RSS for the digest, plus basic SEO tags and a favicon
- [x] Keep the unofficial disclaimer in the footer and the About section

## 6. Weekly automation
- [x] GitHub Actions workflow on a Saturday morning schedule plus a manual trigger
- [x] Use saved editorial summaries without a paid AI API key
- [x] Store the Cloudflare account ID and Pages token as repository secrets
- [x] Commit the week's data and deploy the generated site to Cloudflare Pages
- [x] Fail loudly when a town's source breaks (open an issue or send an alert)

## 7. Email
- [ ] Pick a newsletter service (Buttondown or similar) and connect the signup form
- [ ] Send the digest by email after each build, or paste it in by hand at first

## 8. Launch
- [x] Keep the repository private and use Cloudflare Pages Direct Upload
- [ ] Buy southcountyagenda.com and point it at Cloudflare Pages
- [ ] Check any employer outside-activity rules before the site ever makes money

## 9. Weekend picks (after the meeting digest works)
- [ ] Add a short "This weekend" section: five to eight picks, not a full calendar
- [ ] Sources: town library event calendars, town recreation departments, URI public events, farmers markets and the regional tourism calendar
- [ ] Prefer feeds (iCal, RSS) over scraping; record each source's terms and link back to the original listing
- [ ] Tag each pick by town and type (family, outdoors, music, food) so the email can mix them
- [ ] Add a seasonal block for the big recurring events (holiday strolls, summer concerts, festivals)
- [ ] Let readers suggest an event through a simple form, reviewed by hand
