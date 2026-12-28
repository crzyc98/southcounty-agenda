# South County Agenda PRD

Dec 12, 2026 · @crzyc98

## Summary

South County Agenda is an unofficial, automated website that tells residents of Washington County, Rhode Island what their local governments are about to decide, what they decided, and what is happening around town. It is run by one person, updates itself daily, and links every claim to an official source.

## Problem

Nine towns each publish agendas, minutes, and meeting video in different places and formats. A resident who wants to follow a zoning change, a school budget, or a road project has to check several portals and read long PDFs. Local news coverage of routine board business is thin. Existing AI summary sites cover single towns or a national footprint, and none give a county-wide view that combines meetings with events and local news.

## Goals

- Publish a plain-language preview of every upcoming council, school committee, planning, and zoning meeting within 24 hours of the agenda posting.
- Publish a recap of what was decided once minutes or video are available.
- Give each town one page and the county one weekly digest, on the site and by email.
- Run unattended. No owner reviews, approvals, publishing or upkeep. Reader reports are the only human input.
- Keep running costs under $30 per month.

## Non-goals

- Original reporting, interviews, or opinion.
- Endorsements or commentary on candidates, officials, or ballot questions.
- Comment sections or user accounts in the first release.
- Coverage of state government or towns outside Washington County.
- Replacing official records. The site points to them.

## Audience

| Reader | What they want | How they use the site |
| --- | --- | --- |
| Resident who follows one issue | To know when their street, school, or tax rate is on an agenda | Town page, town feed or calendar, search |
| Engaged resident | A weekly read on what all boards did | Weekly email digest |
| Town official or staff | To see how their meeting was summarized and correct errors | Meeting page, correction link |
| Local reporter | Leads and a searchable record across towns | Search, RSS |
| Newcomer or seasonal resident | What is happening this week | Events page |

## Landscape

Single-town meeting summaries already exist in parts of the county. The gap is a county-wide digest that also carries events and local news.

| Project | Covers | What to take from it |
| --- | --- | --- |
| [OpenRhodeIsland](https://northkingstown.openrhodeisland.org/about) | North Kingstown meetings, transcripts synced to video | Direct overlap in one town. Do not duplicate its transcripts. |
| [MyTownView](https://mytownview.com/rhode-island/washington/charlestown/government/meetings) | Charlestown meeting summaries | "What passed, how each member voted, what it costs" page structure. |
| [CouncilNotes](https://councilnotes.ai/) | Newport, Middletown, Portsmouth; statewide planned | Likely future overlap. Search with cited records. |
| [Citizen Portal](https://citizenportal.ai/articles/8447330/Rhode-Island/Washington-County/Hopkinton/Residents-push-for-community-building-access-and-raise-school-repair-and-performance-concerns) | National, includes Hopkinton | Article-per-item format. |
| [City Hall Votes](https://github.com/AndyKwiat/citycouncil) | Five Ontario councils | Multi-town static site on Cloudflare. Votes taken from minutes, never from the summary. |
| [council-watch](https://github.com/brooksmcmillin/council-watch) | Campbell, CA | Content-hash PDFs to detect revised agendas. |
| [grandview-zoning](https://github.com/uxandyphil/grandview-zoning/pull/9) | One city's agendas | Prompt rules: stick to the agenda, never say passed or failed, omit private names. |
| [MeetingWatch](https://meetingwatch.org/ma/sudbury/) | Sudbury, MA | Weekly digest across all boards with per-board follows. |
| [community-calendar](https://github.com/judell/community-calendar/blob/main/docs/curator-guide.md) | Citywide event calendars | Feeds first, scrapers last. Cheap model classifies events daily. |
| [Inside Arlington](https://ai-literacy.northeastern.edu/2023/11/06/local-news-unleashed-how-inside-arlington-is-using-ai-to-cover-town-government) | Arlington, MA | Topic lists instead of news-style stories. Supply a list of local names. |

## Coverage and sources

The site covers the nine Washington County towns: Charlestown, Exeter, Hopkinton, Narragansett, New Shoreham, North Kingstown, Richmond, South Kingstown, and Westerly. The weekly list covers all nine. Council previews run for Charlestown, North Kingstown, Westerly, Narragansett and South Kingstown. Deeper coverage goes to the three priority towns first.

| Content type | Bodies or sources | Where it comes from |
| --- | --- | --- |
| Meeting previews | Town council, school committee, planning board, zoning board | Each town's agenda portal; the RI Secretary of State open meetings listings as a cross-check |
| Meeting recaps | Same bodies | Posted minutes first; meeting video captions where minutes lag |
| Events | Libraries, recreation departments, chambers, land trusts, venues | Calendar feeds (ICS, RSS) first; scrapers only for high-value sources |
| Local news links | Area news outlets, town announcements | RSS headlines with a link out. No article text reproduced. |
| Public notices | Hearings, road closures, bid notices | Town notice pages |

The audit of each town's agenda platform and video host is in the [source inventory](docs/sources.md).

## Features

The [content roadmap](docs/content-roadmap.md) explains when to add previews, participation instructions, recaps, seasonal notices and events. The MVP below spans several releases. Follow the [current release gates](TASKS.md) where owner decisions supersede the original milestones.

Owner decision, December 13, 2026: North Kingstown, Narragansett and South Kingstown, in that order, are the priority towns and get deeper coverage first. The other six towns keep the weekly list with lighter coverage.

Owner decisions, December 13, 2026: town pages, town feeds, calendar subscriptions and archive search are built now from the weekly data. Recaps need their own automated accuracy gate. Email follows the feeds. Seasonal information starts as a one-town trial later. The site links to town and state records, not to other local sites.

### MVP

| Feature | Requirement |
| --- | --- |
| Home page | This week across the county: upcoming meetings, recent decisions, events. |
| Town page | One per town. Upcoming meetings, past meetings, events, notices. |
| Meeting page | Preview before the meeting, recap after. Overview in 2 to 4 sentences, one line per agenda item, terms explained, links to agenda, packet, minutes, and video. |
| AI label | Every summary is marked as AI-generated and possibly wrong, with the official wording available below it. |
| Correction link | "Spot a mistake?" on every meeting page files a private report. An automated re-review withdraws confirmed errors and logs the correction on the page. |
| Events list | Chronological, filterable by town and category. |
| Weekly digest | County-wide email every Sunday, generated from the week's pages. |
| RSS and calendars | One feed per town and one county feed. An add-to-calendar file per meeting, and town and county calendar subscriptions. |
| Search | Static search across published weeks, built at publish time. |
| About and methodology | How summaries are made and what the site does not do. It does not name who runs it, and it carries the terms of use and the contact policy. |

### Later

| Feature | Why it waits |
| --- | --- |
| Vote records per member | Only reliable from minutes, which vary in format by town. |
| Topic pages (housing, schools, coastal) | Needs several months of tagged items. |
| Seasonal information (beach passes, parking) | One-town trial with structured data and automatic expiry. Closures link to the responsible agency only. |

Not planned, because nothing may depend on owner upkeep: accounts, keyword and address alerts, per-board email follows, event submission forms, chatbots, sentiment scores and comment sections.

## Content rules

Trust is the product. One wrong vote or fabricated quote in a small community ends the site's credibility, so these rules are requirements, not style preferences.

1. **Source-bound.** A summary may only state what is in the document it was generated from. Every page links that document.
2. **Previews never report outcomes.** An agenda preview says what is scheduled. It never says an item passed, failed, or was approved.
3. **Outcomes come from the record.** Votes and tallies are extracted from minutes and shown as extracted data. They are never taken from a model's prose summary.
4. **No quotes.** Summaries paraphrase. Direct quotation of speakers is out of scope until transcripts are verified.
5. **Names.** Officials and staff acting in their roles are named. Private individuals, including public commenters and applicants who are private residents, are not named.
6. **Flat tone.** Topic lists and plain statements. No headlines that characterize, no adjectives about people, no speculation about motives.
7. **Local names list.** The model is given a maintained list of officials, boards, streets, and place names per town so it does not misspell or invent them.
8. **Labeling.** Every AI-written block is labeled, with the date generated and the source document version.
9. **Corrections.** A reported error is fixed within 48 hours and the correction is noted on the page.
10. **Elections.** No candidate coverage beyond official notices such as dates, polling places, and filing deadlines.
11. **News links.** Headlines and links only. No reproduction or rewriting of another outlet's article text.
12. **Sensitive items.** Personnel matters, litigation, executive session items, and items involving minors get no summary and are left to the linked agenda. Aggregate figures about students, such as enrollment or the number of students a redistricting plan affects, are not items involving minors. Agenda titles can name private residents, so unsummarized items are counted, not printed.

## Architecture and pipeline

The site is a static site rebuilt by a scheduled pipeline. There is no server and no database to operate; state lives in files in the repository.

1. **Discover.** A scheduled job checks each town's agenda portal, minutes pages, calendar feeds, and news feeds for new or changed items.
2. **Fetch and hash.** New documents are downloaded and content-hashed. An unchanged hash is skipped. A changed hash marks the item as revised.
3. **Extract.** Text is pulled from PDFs, with OCR as a fallback for scanned documents. Agenda items are split deterministically where the format allows.
4. **Summarize.** A scheduled agent on the owner's Mac drafts structured JSON for each new or revised document: overview, per-item lines, terms explained, and tags. It uses existing subscriptions, not a paid model key. Rejected drafts are retried, and after three failures only the source is shown.
5. **Validate.** Three models independent of the drafter score each preview against the full agenda. Automated checks also reject a summary that names a person not in the source, states an outcome on a preview, or exceeds length limits. Rejected items publish with the official agenda text only.
6. **Build.** A static site generator renders town pages, meeting pages, the events list, feeds, and the weekly digest from the JSON.
7. **Deploy.** GitHub Actions builds the site and publishes it to Cloudflare Pages.
8. **Notify.** The weekly digest is sent through an email service from the same generated content.

| Component | Choice | Reason |
| --- | --- | --- |
| Language | Python | Scraping and PDF tooling. |
| Scheduler | GitHub Actions for collection (morning and midday), the Saturday weekly build and a morning refresh of the current week from Sunday to Friday. Scheduled agents on the owner's Mac for drafting and review. | Free, because the repository is public. No paid model key. |
| State | JSON files and document hashes in the repo | No database to run; full history in git. |
| Summaries | Subscription models, structured JSON output, reviewed by a different model | Prompts versioned in the repo. |
| Event classification | Small, cheap model | High volume, low stakes. |
| Site generator | Python and Jinja | Already in place. Kept until a change is justified. |
| Search | Static JSON index built with the site | No backend. |
| Email | Buttondown (`digest@southcountyagenda.org`, `https://buttondown.com/southcountyagenda`) | Free up to 100 subscribers ($9/mo up to 1,000), free custom sending domain, full REST API, hosted subscribe/unsubscribe. |

## Hosting, privacy, and operations

- **Repository.** Public, by owner decision on December 28, 2026, so that GitHub Actions minutes are free. Raw documents, reader reports and subscriber data stay out of it.
- **Hosting.** Cloudflare Pages, deployed from the repository, served at `https://southcountyagenda.org` (`southcountyagenda.com` and `www.` redirect to it). Access is granted to this one repository only.
- **No repository traces in the built site.** No source links, account handles, or author fields in footers, meta tags, or generated files. Source maps are off in production.
- **Secrets.** There is no model API key. The deploy and reader-report tokens, and later the email service key, live in the scheduler's encrypted secrets, never in the repository.
- **Reader data.** Email addresses for the digest are the only personal data collected, held by the email service. No analytics that track individuals; aggregate page counts only.
- **Scraping conduct.** Identify the bot in the user agent, respect robots rules, cache aggressively, and fetch each source at most a few times per day.
- **Monitoring.** Each run writes a status file. A failed source or a town with no new items for 14 days raises an alert to the owner.
- **Kill switch.** One config flag per town and per content type turns AI summaries off and falls back to official text and links.

## Success metrics

| Metric | Target at 6 months |
| --- | --- |
| Towns covered | 9 of 9 |
| Agenda previews published within 24 hours of posting | 95% |
| Reported factual errors per 100 meeting pages | Under 2 |
| Corrections fixed within 48 hours | 100% |
| Weekly digest subscribers | 500 |
| Digest open rate | 50% |
| Owner time per week | None beyond one-time setup |
| Monthly running cost | Under $30 |

The subscriber and open-rate targets are placeholders to revisit after the first month of real data.

## Cost

Hosting and the scheduler are free at this scale. The recurring costs are the domain and the email service once the list passes its free tier. Drafting and review run on existing subscriptions, so there is no model API bill. The hash check that skips unchanged documents keeps that usage low.

## Milestones

Development, testing and merges to `main` may proceed for phases 2–4 while the council pipeline collects evidence. Use private builds, historical filings and simulated email delivery. These tests never count toward live gates.

There is no launch gate. Each council or board preview publishes once it passes independent scoring by Astra, Neon and Fable. It needs a median of at least 8/10, no score below 7 and no editorial violation found by two or more reviewers. One reviewer's lone objection lowers its score without blocking. A failure affects only that preview. Council and board coverage publish together. Recaps also require verification for each minutes format. Release events and the Sunday digest after four live weeks of expanded coverage without uncorrected errors. Keep county rollout for later, after four consecutive automated weekly sends.

| Phase | Work | Release criterion for the next phase |
| --- | --- | --- |
| 0. Source audit | Inventory agenda portals, minutes, video hosts, and calendar feeds for all nine towns. Pick the three pilot towns. | Source list complete; pilot towns chosen. |
| 1. Pipeline | Discover, fetch, hash, extract, summarize, and validate for town council agendas in the pilot towns. Output JSON only. | First qualifying live council preview under the [8/10 panel rubric](docs/reviewing.md). |
| 2. Site | Static site with home, town, and meeting pages, AI labels, correction link, about page. Built. Publishes automatically when the phase 1 gate passes. | Dropped by owner decision. Reader reports replace it. |
| 3. Expanded pilot | Add school committee, planning, and zoning in the three priority towns. Add how to weigh in, dated notices, then recaps from minutes behind their own gate. | Four weeks live with no uncorrected errors. |
| 4. Digest and events | Weekly email and events list. RSS, calendars and search are already live. | Digest sent four weeks running without manual edits. |
| 5. Full county | Settle and roll out lighter coverage for the other six towns. | 95% of covered agendas previewed within 24 hours. |
| 6. Later features | Vote records, topic pages, tracked developments and budgets, seasonal trial. | Prioritize from reader requests. |

## Risks

| Risk | Mitigation |
| --- | --- |
| A summary states something false about a person or a vote | Content rules 1 to 5, automated validation, visible correction path, kill switch. |
| Pushback that AI recaps undercut local journalism | Publish no article-style stories, state the method openly, free to read. |
| A town changes its agenda platform and the scraper breaks silently | Per-source status file and a 14-day silence alert. |
| Overlap with existing single-town sites | Position as the county digest. Link to town and state records, not to other local sites. |
| Scanned or image-only PDFs | OCR fallback; publish title and link only when text quality is low. |
| Owner time creeps up | Nothing may depend on the owner. Features that need upkeep are excluded. |
| Summaries read as endorsing or criticizing officials | Flat tone rule, no characterizing headlines, no election coverage. |

## Open questions

- [x] Which three towns pilot first? Charlestown, North Kingstown and Westerly. Priority is now North Kingstown, Narragansett, South Kingstown.
- [x] Does the About page name the person who runs the site, and how are corrections and press inquiries addressed? No name. The page says a South County resident runs it. The private report form is the only contact channel. There is no inbox, and reports and press inquiries get no individual reply. Decided 2026-12-13.
- [x] Does every summary get a human read before publishing during the pilot, or only flagged ones? Neither. Three independent automated reviewers read every preview.
- [x] Which email service? Buttondown (`digest@southcountyagenda.org`, hosted signup/unsubscribe at `https://buttondown.com/southcountyagenda`, API key in GitHub Actions secret `BUTTONDOWN_API_KEY`). The site generator stays Python and Jinja. Decided 2026-12-13.
- [ ] Is the news-links section in the MVP, or does it wait for the digest?
- [x] What disclaimer and terms language is needed? A short plain-language terms section on the About page: provided as is, not legal notice, not legal advice, the town or state posting is the record that counts. The pages never use the word "official" for themselves or their wording. No legal review, and launch does not wait on one. Decided 2026-12-13.
- [x] Domain name. `southcountyagenda.org` is the primary domain on Cloudflare Pages, with `southcountyagenda.com` and `www.` redirecting to it. Decided 2026-12-13.
