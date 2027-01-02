# South County Agenda implementation plan

[Product requirements](South%20County%20Agenda%20PRD.md) · [Content roadmap](docs/content-roadmap.md) · [Previous weekly build checklist](docs/weekly-plan.md)

Owner decision, December 12, 2026: nothing in this project may depend on the owner doing anything. No manual reviews, approvals or publishing steps. Reader feedback is the only human input. Gates that needed people are replaced by automated checks and pass or fail on their own.

Owner decision, December 12, 2026: the pilot is public. Keep the existing nine-town site running. Upgrade three councils first. The current weekly digest does not establish that any new quality gate has passed. Preserve subscription-based editorial work without a paid model key.

Owner decision, December 13, 2026: development, testing and merges to `main` can proceed for phases 2–4. Use private builds and simulated sends until release. Fixtures and replays never satisfy live gates. Keep the nine-town weekly list independent.

Owner decision, December 28, 2026: the repository is public, so that GitHub Actions minutes are free. This replaces the December 12 decision to keep it private. Treat everything committed or posted to it as public.

Owner decision, December 31, 2026: the owner may choose to download a council meeting video by hand for transcription with Whisper on the owner's Mac. This is an optional exception to the December 12 decision. Nothing waits for a video, and recaps publish on their usual schedule without one. A transcript may support discussion notes only, after the usual independent review. Decisions, votes and amounts still come from the minutes or town overviews. Automated video downloads still need a source whose robots file and terms allow them.

Owner decision, January 1, 2027: publish town budget pages, starting with North Kingstown's 2026–27 budget. This turns on `content.budgets` ahead of Phase 5 and documented reader demand. Each page needs an independent review of every claim and hides itself if its content changes afterward ([runbook](docs/budgets.md)). Nothing waits for a new page, and towns without one are listed as not covered.

Owner decision, January 2, 2027: allow local-only Google API keys in `~/.sca/` on the Mac Studio (`youtube-api-key` and `gemini-api-key`, never committed and never in GitHub Actions) to attach first-party YouTube discussion context and timestamped links to verified South Kingstown and Narragansett council recaps (`sca.video_context`). Video notes require code-enforced date matching, independent clip verification by a second Gemini model, and strict editorial/privacy checks; minutes remain the sole authority for actions, votes and dollar amounts. Publication stays gated behind `content.video_context: false` in `config/pilot.yaml` until reviewed locally.

- Publish council pages only after #19. Release expanded boards after council publication, with the separate recap checks in #30.
- Publish events and start Sunday delivery only after four live weeks without uncorrected errors (#32). Keep the county rollout for later, after four consecutive automated sends (#36).

Owner decision, December 13, 2026: town priority is North Kingstown first, Narragansett second, South Kingstown third. Deeper coverage (council pages, other boards, participation, recaps) goes to these three first. The other six towns keep the weekly list and get lighter coverage, to be settled later. Charlestown and Westerly council connectors already work, so they keep running and their reviews still count toward the Phase 1 gate, but they get no new work ahead of the priority towns.

## 0. Source audit
- [x] Record agenda and minutes systems, video availability, calendar feeds and access gaps for nine towns in the [source inventory](docs/sources.md).
- [x] Choose Charlestown, North Kingstown and Westerly to exercise three different publication systems with current council agendas.

## 1. Council pipeline, JSON only
- [x] Replay four saved council filings from three town indexes, cross-check state meeting IDs and times, hash original documents, and separate review JSON from publication.
- [x] Test draft version binding, source-only fallback, town and preview switches, unsafe language rejection and changed document handling.
- [x] Discover new and revised council documents at the town source, cross-check state filings, respect robots, cache and hash original bytes.
- [x] Extract text, split known agenda formats and add OCR with a low-confidence fallback.
- [x] Maintain local names, version prompts, generate structured previews with evidence, date, version, tags, items and terms. Reuse unchanged work.
- [x] Enforce the PRD's content rules that apply to previews. Withhold unsafe copy, retry rejected drafts, add town and content switches.
- [x] Run morning and midday discovery, record health and alert on failures or 14 silent days. Track latency, review time and cost.
- [x] Owner decision, December 12, 2026: the owner reviews nothing. An independent automated reviewer, a different model from the drafter, checks each preview following [docs/reviewing.md](docs/reviewing.md). This replaces the PRD's manual review.
- [x] Recheck discovery after #89. The [December 14 rerun](https://github.com/crzyc98/southcounty-agenda/actions/runs/49336660250) collected all five towns with no alerts and saved seven board filings through [PR #98](https://github.com/crzyc98/southcounty-agenda/pull/98).
- [x] Implement [per-agenda review](docs/reviewing.md). There is no launch gate. Each council or board preview publishes once it passes independent scoring by Astra, Neon and Fable. It needs a median of at least 8/10, no score below 7 and no editorial violation found by two or more reviewers. One reviewer's lone objection lowers its score without blocking. A failure affects only that preview.
- [x] Publish the first approved previews. Eight went live under `/council/` on December 14, 2026: six board previews and two Westerly council sessions.
- [x] Get a newly posted council agenda through the panel. Both Narragansett agendas for December 21 passed on December 18 ([PR #189](https://github.com/crzyc98/southcounty-agenda/pull/189)), the regular meeting on its second draft. For the December 14 meetings, Charlestown and North Kingstown used all three attempts on December 12 under the old single reviewer and never reached the panel. South Kingstown failed once on December 13 and twice with the panel on December 14. The saved rejected drafts now fail the free local check before they can use an attempt, and the last attempt falls back to agenda titles.
- [x] Split short agendas with bare lettered items, and report an agenda with no readable items instead of drafting it (#111).

## 2. Public site pilot
- [x] Build home, town, meeting and methodology pages from reviewed pipeline state with `uv run python -m sca.build.council`. Dated AI labels, source version, agenda wording, source links, corrections history and limitations. No project traces. Output goes to `site-council/`, which is not deployed.
- [x] Publish automatically. Each pipeline run republishes the site with council pages under `/council/`. No approval step.
- [x] Reader feedback: a Spot a mistake form on every published meeting page files an issue in a separate private repository through `functions/api/feedback.js`. The scheduled agent follows [docs/feedback.md](docs/feedback.md): an independent re-review, and a confirmed error is withdrawn, logged on the page and redrafted.
- [x] Store the one-time `FEEDBACK_GITHUB_TOKEN` Actions secret (issues only, the private `southcounty-agenda-reports` repository).
- [ ] Count four clean weeks from when that inbox first works (#32). The form refused every report while this repository was public, so the weeks of December 14 and 21, 2026 do not count.
- [x] The five-outside-readers gate is dropped by owner decision. Reader feedback replaces it.

Develop and test privately now. Verify the live release after publication.
- [x] Show the notice venue beside the time. Link weekly rows to published council pages only on matching state meeting IDs.
- [x] Check in a private build that previews show an overview, one line per covered item, short definitions and a dated AI warning with the source version. Count sensitive items without displaying titles or summaries that could identify residents.
- [ ] Verify automatic deployment under `/council/` for all five councils as reviewed records become available (#22). On December 15 the live council index, methodology and both December 14 Westerly council previews matched the local build byte for byte. Deployment checks compare each listed council preview with its reviewed build. Narragansett's two December 21 previews went live on December 19 with the overview, item lines, definitions, source links, date, version and AI warning, and omitted items shown only as counts. Charlestown, North Kingstown and South Kingstown still need live previews.
- [x] Test revisions and corrections with synthetic private reports. Withdraw stale previews immediately, show the revised agenda during review and keep only the source after three failures. Check dated corrections against the 48-hour deadline without exposing reader messages.
- [ ] Verify correction delivery times from the weekly deployment summaries.

## 1a. Priority town connectors
- [x] Narragansett Town Council: the town's Granicus index bars all robots, so agendas come from the copy the town files with the state. The yearly meeting schedule, which is filed as a meeting, is skipped.
- [x] South Kingstown Town Council: agendas come from the town's CivicClerk portal, newest published agenda file per meeting, cross-checked against the state filing.
- [x] Both towns' local names lists are in `config/pilot.yaml`, with saved fixtures for their index pages and agenda formats. A revised agenda at a new address stays one meeting.
- [x] [Replay both December 7 Narragansett agenda versions](docs/sources.md#narragansett-verification-december-13-2026) through screening and simulated review.
- [ ] Confirm Narragansett end to end on its first real agenda. The [December 21 work session and regular meeting](docs/sources.md#narragansett-live-run-december-1719-2026) were collected, drafted, reviewed and published. Still open: no revision has been filed, so a revised agenda at a new address has only the saved replay behind it.

## 2a. Weekly list improvements
Owner decision, December 13, 2026: these use data the weekly site already holds and do not wait for the Phase 1 gate. The [content roadmap](docs/content-roadmap.md) gives the publication rule for each. No links to other local sites.
- [x] Shorten board names only when distinct. Keep full filing names available.
- [x] Group joint sessions only when both agendas confirm the same session, time and place. Retain both IDs and links. Otherwise keep separate rows.
- [x] Require agenda evidence for budget, proposed spending and possible vote labels. Reserve hearing badges for hearings at that meeting.
- [x] Offer an ICS download only for confirmed local times. Include the notice link and known venue. Warn that saved copies do not update. Events run one hour and say the length is a placeholder, because notices give no end time.
- [x] Build town pages with current and past weeks. Link to the state portal when no meetings are listed.
- [x] Publish town RSS feeds and town and county calendar subscriptions, keyed by filing ID.
- [x] Refresh the weekly list, feeds and calendars every morning from Sunday to Friday, so a time change, new filing or cancellation reaches subscribers mid-week. Meetings that have started are left as saved. A meeting is marked canceled only when the state notice says so; one that just leaves the listing is dropped.
- [x] Queue and validate [midweek previews](docs/midweek.md) for new and revised upcoming filings. Keep links available while pending or on failure.
- [x] Verify live midweek drafting through the protected branch and deployment. The December 14 manual trigger used the subscription task, [PR #96](https://github.com/crzyc98/southcounty-agenda/pull/96) and [verified publication](https://github.com/crzyc98/southcounty-agenda/actions/runs/49337281453). Richmond and Narragansett published. Exeter stayed link-only in that run.
- [x] Start a missed council run from the [schedule monitor](README.md#scheduled-run-monitoring). By 11:30 a.m. on December 15, GitHub had started two scheduled council runs for five slots, at least ten hours late, and none of the monitor's hourly runs.
- [x] Verify that the monitor starts a missed council run on the live repository. On December 15 a CI run on main led the [monitor](https://github.com/crzyc98/southcounty-agenda/actions/workflows/schedule-monitor.yml) to start the missed morning run at 11:36 a.m.
- [x] Start a missed Saturday build or daily refresh from the monitor too. By 10 p.m. on December 15, GitHub had not started that morning's refresh, and the Saturday summaries and Sunday edition both wait for these runs.
- [x] Verify that the monitor starts a missed weekly run on the live repository. On December 21, 2026, [`schedule-monitor.yml`](https://github.com/crzyc98/southcounty-agenda/actions/runs/50890984206) started the missed [Weekly digest (refresh)](https://github.com/crzyc98/southcounty-agenda/actions/runs/50891040161), which completed cleanly after the first [Saturday build](https://github.com/crzyc98/southcounty-agenda/actions/runs/50494723594) and [summaries](https://github.com/crzyc98/southcounty-agenda/actions/runs/50518454216) under the new setup succeeded on December 19 ([PR #194](https://github.com/crzyc98/southcounty-agenda/pull/194)).
- [x] Verify a scheduled midweek draft and publication without a manual trigger. On December 16, 2026 the scheduled midweek task drafted previews for Kingston Hill Academy, Block Island Utility District and a Charlestown commission and published them through [PR #153](https://github.com/crzyc98/southcounty-agenda/pull/153).
- [x] Index published text at build time for archive search. Show coverage dates and preserve past-week browsing if indexing fails.

### Discovery and citations ([#64](https://github.com/crzyc98/southcounty-agenda/issues/64))
- [x] Verify dates, hearing leads, discovery files, real 404s, public JSON, structured events, notice timestamps, permanent links and the 30-day calendar (#65–72). On December 14 the public export and JSON-LD agreed on all 50 URLs. The [North Kingstown hearing](https://southcountyagenda.org/meetings/1097146/) matched the listing and town RSS. The [Coming Up calendar](https://southcountyagenda.org/coming-up/) showed Narragansett’s December 21 council meeting with its official source and pending agenda.
- [ ] Verify the first live cancellation across the weekly listing, permanent page, town feed, JSON and structured event. The December 15 check of the December 14 edition found no cancellations. Deployment checks also verify timed cancellations in the county and town calendars and individual downloads. A fixture exercises this path.

## 3. Expanded pilot
- [ ] Add school, planning and zoning coverage, starting with North Kingstown, then Narragansett, then South Kingstown. North Kingstown (#25), Narragansett (#26) and South Kingstown (#27) are built and tested on saved filings. On December 14 the scheduled run failed on a DNS error. A manual retry drafted seven live filings. A different model passed five on the first review and the remaining two after revision ([PR #99](https://github.com/crzyc98/southcounty-agenda/pull/99)). The December 15 [scheduled run](https://github.com/crzyc98/southcounty-agenda/actions/runs/49514518492) completed without intervention and found no new filings. Confirm one that carries a new board filing through to publication. Board previews release with council publication and need their own independent review. They earn no credit toward the council gate.
- [x] Add “How to weigh in” beside items with explicit notice instructions. Show the channel, registration steps and deadline. Remove expired instructions. Link only when unclear. General comment and livestream links do not establish item-specific participation. #28 covers explicit in-person registration and written delivery to the town clerk with a dated Eastern deadline in the same item. Other formats keep the notice link.
- [x] Add [hearings, bids and road closures](docs/sources.md#dated-public-notices-29) with issuer, area, dates and town link. Expire notices automatically. On failed checks show only the last successful check time and link.
- [x] [Recap gate](docs/sources.md#minutes-recap-gate-30), owner decision, December 13, 2026: each minutes format passes automated tests for discussion, deferral and approval, and an independent model checks every action, amount and vote against the cited passage. Links only on disagreement.
- [x] After the recap gate, show recaps below original previews. Cite minutes for actions, distinguish proposed from approved spending and extract votes directly from minutes. Use verified captions for discussion only. Revert to links on format changes until checks pass again.
- [x] Find posted minutes and publish [recaps](docs/recaps.md) automatically (#110). On December 15 four November recaps were live: two for North Kingstown and one each for Narragansett and South Kingstown.
- [x] Read post-election organizational meeting minutes and officer elections across North Kingstown (December 7), Narragansett (November 30) and South Kingstown (November 30), bringing verified council recaps to nine ([PR #162](https://github.com/crzyc98/southcounty-agenda/pull/162)).
- [x] Publish a short [early recap](docs/recaps.md#early-recaps-from-a-towns-overview) for North Kingstown from the town’s written meeting overview until minutes are ready.
- [x] Record how long after a meeting North Kingstown posts its overview. Checked December 19, 2026 ([timing](docs/sources.md#north-kingstown-meeting-overview-timing--december-19-2026)): PDFs are exported 1–3 days after meetings, while Town Council page links can lag further in batches (4–5 days for December 14; 11+ days for December 7).
- [x] Look for similar official meeting summaries from Narragansett and South Kingstown. Checked December 16, 2026 ([audit](docs/sources.md#meeting-video-and-transcript-audit--december-16-2026-156)): neither town publishes written meeting overviews, and no robots- and terms-compliant automated transcript path exists for YouTube or Granicus (#156).
- [x] Verify board and session before saying minutes are pending. Link to the minutes index when verification fails.
- [x] Count clean live weeks automatically (#32). The council pipeline saves `pilot/accuracy.json` and updates the table on the issue. `content.events` and `content.digest` are on but have no effect until it passes, so both start without an owner step.
- [ ] Gate: four live weeks with no uncorrected errors. Log corrections within 48 hours. The report form first worked on December 28, 2026, partway through a week, so the first week that can count is January 4–10, 2027 and the earliest pass is February 1, 2027.

## 4. Digest and events
- [x] Filter verified [library, recreation and land trust events](docs/sources.md#community-event-feeds-33) by date, town and category. Link to organizers and drop canceled, expired or stale entries.
- [x] Build the Sunday web archive and email from published entries. Name covered towns. Lead with upcoming decisions and open deadlines, then verified outcomes and events. Keep news links deferred pending scope confirmation.
- [x] After town feeds and calendar subscriptions are live, configure signup, delivery and unsubscribe once. Skip stale or over-budget editions and never retry uncertain delivery.
- [x] Trigger Sunday delivery from the Sunday refresh as well as the schedule, and claim each edition with a Git tag so a lost ledger cannot cause a second send.
- [x] Build each Sunday edition from live data and publish its web archive (#126). Until the accuracy gate passes, each Sunday refresh rehearses privately. A December 15 rehearsal on saved data produced 19 upcoming decisions and 12 verified outcomes.
- [ ] Verify a live Sunday rehearsal in the run summary.
- [x] Collect community event feeds (#33) in the council pipeline. They stay off the site until the accuracy gate passes and `content.events` is on.
- [ ] Gate: four consecutive weekly sends without manual edits.

## 5. County rollout
- [x] Measure preview timeliness and errors for the covered towns on each pipeline run (#38). Westerly posting times come from the state filing. Agendas posted before December 14, 2026 are left out.
- [x] Track recurring monthly operating costs against the under-$30/month budget in `config/costs.yaml` and the automated #38 report ([PR #166](https://github.com/crzyc98/southcounty-agenda/pull/166)).
- [ ] Check the #38 numbers once new agendas arrive, and record confirmed domain and email charges in `config/costs.yaml` (owner time is not recorded yet).
- [x] Audit agenda sources for the six other towns and propose a lighter level: town council previews only ([results](docs/sources.md), #37). All four councils without previews can now be read.
- [x] List local bodies whose names carry no town, such as the Chariho Regional School Committee and Block Island Utility District.
- [x] Read Hopkinton and Exeter council agendas correctly and save fixtures (#37).
- [x] Read Chariho Regional School Committee agendas correctly and save a fixture (#37). No previews yet.
- [x] Prepare disabled-by-default per-town rollout switches (`enabled: false`, council-only) and countywide source-failure fallback tests for New Shoreham, Richmond, Hopkinton and Exeter ([PR #165](https://github.com/crzyc98/southcounty-agenda/pull/165)).
- [ ] Decide the lighter level of coverage for the six other towns, then roll it out once the three priority towns are stable. Keep weekly listings wherever deeper coverage fails. Measure 95% preview coverage within 24 hours, error rate, running cost under $30/month and no owner time beyond one-time setup.

## 6. Later features
Choose by reader demand, subject to the [editorial boundaries](docs/content-roadmap.md#editorial-boundaries).
- [ ] Build topic pages after several months of consistent tagging (#39). Module, templates, tests and `content.topics: false` switch are built ([PR #168](https://github.com/crzyc98/southcounty-agenda/pull/168)); awaiting Phase 5, multi-month tag history and reader demand.
- [ ] Track developments by stable application ID (#40) and budgets by dated official version (#41). Show gaps in coverage. Modules, templates and tests are built ([PR #169](https://github.com/crzyc98/southcounty-agenda/pull/169), [PR #170](https://github.com/crzyc98/southcounty-agenda/pull/170)). Budgets are on for North Kingstown by the January 1, 2027 owner decision. `content.developments: false` awaits Phase 5 and reader demand.
- [ ] Publish member histories only when roll calls match dated rosters reliably (#42). Leave missing votes unknown. Module, templates, tests and `content.voting: false` switch are built ([PR #171](https://github.com/crzyc98/southcounty-agenda/pull/171)); awaiting Phase 5, dated rosters and reader demand.
- [ ] Pilot beach passes and parking in one town with structured seasonal data (#43). Show published eligibility, fees, dates and purchase link. Require an end date and retire entries automatically. Module, templates, tests and `content.beach_passes: false` switch are built ([PR #172](https://github.com/crzyc98/southcounty-agenda/pull/172)); awaiting Phase 5, town selection and reader demand.
- [ ] Link beach and shellfishing closures only to live agency status (#44). Never infer that an area is open from a missing notice. Module, templates, tests and `content.closures: false` switch are built ([PR #173](https://github.com/crzyc98/southcounty-agenda/pull/173)); awaiting Phase 5, agency status pages and reader demand.

- Excluded by the no-upkeep rule: accounts, personal alerts, chatbots, sentiment scores, comment sections and moderated submissions.

Decided 2026-12-13: the About page names no owner, the private report form is the only contact channel, plain terms ship without legal review, and the site uses `southcountyagenda.org` (`southcountyagenda.com` and `www.` redirect to it). None of these gate launch. The long-term site generator is still open. Keep Python/Jinja and Cloudflare until a change is justified.
