# South County Agenda implementation plan

[Product requirements](South%20County%20Agenda%20PRD.md) · [Previous weekly build checklist](docs/weekly-plan.md)

Owner decision, December 12, 2026: nothing in this project may depend on the owner doing anything. No manual reviews, approvals or publishing steps. Reader feedback is the only human input. Gates that needed people are replaced by automated checks and pass or fail on their own.

Owner decision, December 12, 2026: the pilot is public. Keep the repository private and the existing nine-town site running. Upgrade three councils first. The current weekly digest does not establish that any new quality gate has passed. Preserve subscription-based editorial work without a paid model key. Do not start a later phase until the preceding gate passes.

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
- [ ] Gate: 20 consecutive council agendas with zero violations on independent automated review. Evidence for each document, including failures, is kept in `pilot/reviews.json`. No credit for duplicates or repeated builds. Progress is in `pilot/status.json`. The earlier one-week replay drafts do not count.

## 2. Public site pilot
- [x] Build home, town, meeting and methodology pages from reviewed pipeline state with `uv run python -m sca.build.council`. Dated AI labels, source version, agenda wording, source links, corrections history and limitations. No project traces. Output goes to `site-council/`, which is not deployed.
- [x] Publish automatically. Once the Phase 1 gate passes, each pipeline run republishes the site with council pages under `/council/`. No approval step.
- [x] Reader feedback: a Spot a mistake form on every published meeting page files a private issue through `functions/api/feedback.js`. The scheduled agent follows [docs/feedback.md](docs/feedback.md): an independent re-review, and a confirmed error is withdrawn, logged on the page and redrafted.
- [x] Store the one-time `FEEDBACK_GITHUB_TOKEN` Actions secret (issues only, this repository).
- [x] The five-outside-readers gate is dropped by owner decision. Reader feedback replaces it.

## 1a. Priority town connectors
- [ ] Narragansett Town Council: discover agendas from the clerk index and Granicus. Check robots first; the [source inventory](docs/sources.md) notes that Granicus publisher pages are disallowed. Use the state filing if the town source cannot be fetched politely.
- [ ] South Kingstown Town Council: discover agendas from CivicClerk, replacing the legacy adapter.
- [ ] Add both towns' local names lists to `config/pilot.yaml` and saved fixtures for their agenda formats.

## 2a. Weekly list improvements
Owner decision, December 13, 2026: these use data the weekly site already holds and do not wait for the Phase 1 gate. The [content roadmap](docs/content-roadmap.md) gives the publication rule for each. No links to other local sites.
- [ ] Shorter board names, joint sessions grouped into one row with both filings kept, and topic labels from saved flags.
- [ ] Add-to-calendar file per meeting.
- [ ] A page and an RSS feed per town.
- [ ] Town and county calendar subscriptions.
- [ ] Archive search from a static index built at publish time.

## 3. Expanded pilot
- [ ] Add school, planning and zoning coverage, starting with North Kingstown, then Narragansett, then South Kingstown.
- [ ] Add "How to weigh in" from the linked notice, then dated notices.
- [ ] Recap gate, owner decision, December 13, 2026: each minutes format passes automated tests for discussion, deferral and approval, and an independent model checks every action, amount and vote against the cited passage. Links only on disagreement.
- [ ] After the recap gate: minutes-first recaps, verified caption fallback and data-only vote extraction.
- [ ] Gate: four live weeks with no uncorrected errors. Log corrections within 48 hours.

## 4. Digest and events
- [ ] Add the events list with date, town and category filters. Then select a newsletter service (one-time setup), connect signup and send the Sunday digest. Decide on headline-only news links.
- [ ] Gate: four consecutive weekly sends without manual edits.

## 5. County rollout
- [ ] Decide the lighter level of coverage for the six other towns, then roll it out once the three priority towns are stable. Measure 95% preview coverage within 24 hours, error rate, running cost under $30/month and owner time under one hour/week.

## 6. Later features
- [ ] Prioritize topic pages, development and budget tracking and member votes based on reader demand. Try beach passes and parking in one town with structured seasonal data and automatic expiry.
- Excluded by the no-upkeep rule: accounts, personal alerts, chatbots, sentiment scores, comment sections and moderated submissions.

Open decisions include the corrections address, owner attribution, domain, legal review and long-term site generator. Keep Python/Jinja and Cloudflare until a change is justified.
