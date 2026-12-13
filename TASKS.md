# South County Agenda implementation plan

[Product requirements](South%20County%20Agenda%20PRD.md) · [Previous weekly build checklist](docs/weekly-plan.md)

Owner decision, December 12, 2026: nothing in this project may depend on the owner doing anything. No manual reviews, approvals or publishing steps. Reader feedback is the only human input. Gates that needed people are replaced by automated checks and pass or fail on their own.

Owner decision, December 12, 2026: the pilot is public. Keep the repository private and the existing nine-town site running. Upgrade three councils first. The current weekly digest does not establish that any new quality gate has passed. Preserve subscription-based editorial work without a paid model key. Do not start a later phase until the preceding gate passes.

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
- [ ] Store the one-time `FEEDBACK_GITHUB_TOKEN` Actions secret (issues only, this repository). Until then the form answers that it could not send.
- [x] The five-outside-readers gate is dropped by owner decision. Reader feedback replaces it.

## 3. Expanded pilot
- [ ] Add school, planning and zoning coverage. Add minutes-first recaps, verified caption fallback, notices and data-only vote extraction.
- [ ] Gate: four live weeks with no uncorrected errors. Log corrections within 48 hours.

## 4. Digest and events
- [ ] Select a newsletter service, connect signup, send Sunday digest, add calendar filters and town and county feeds. Decide on headline-only news links.
- [ ] Gate: four consecutive weekly sends without manual edits.

## 5. County rollout
- [ ] Upgrade remaining six towns once stable. Measure 95% preview coverage within 24 hours, error rate, running cost under $30/month and owner time under one hour/week.

## 6. Later features
- [ ] Prioritize search, alerts, member votes, topic pages, event submissions and board follows based on reader demand.

Open decisions include the corrections address, owner attribution, domain, legal review and long-term site generator. Keep Python/Jinja and Cloudflare until a change is justified.
