# South County Agenda content roadmap

Help a resident answer three questions in order. **What’s coming up? Can I weigh in? What happened?**

The [weekly page](https://southcountyagenda.org/) covers all boards listed on Rhode Island’s Open Meetings portal across nine towns. The December 14–20, 2026 edition has 48 listings with times, venues where known and official links. Of those, 44 have one to four AI preview bullets. Readers can filter by town, jump to a day, scan hearing badges, topic labels and AI picks under “Worth watching,” open a town page, search past weeks, add a meeting to their calendar, or follow a town or the county by RSS or calendar subscription.

Make it easy to compare meetings and comment deadlines across town lines. Link to the town and state records, not to other local sites.

## Town priority

North Kingstown comes first, Narragansett second and South Kingstown third. Deeper coverage goes to these three before anywhere else. The other six towns keep the weekly list, with a lighter level of coverage to be settled later. Charlestown and Westerly council previews keep running because their connectors already work.

## The weekly list

There is no launch gate. Each council or board preview publishes once it passes independent scoring by Astra, Neon and Fable. It needs a median of at least 8/10, no score below 7 and no editorial violation found by two or more reviewers. One reviewer's lone objection lowers its score without blocking. A failure affects only that preview. The weekly list continues independently. Use private builds and simulated delivery for later phases until their release conditions are met.

Everything in this table went live on December 13, 2026. The rules still govern it.

| Live on the weekly list | Publication rule |
| --- | --- |
| Shorter board names | Trim repetition only where the board remains distinct. Keep the full filing name available. |
| Joint sessions | Group filings only when both agendas confirm a joint session at the same time and place, as in Westerly’s pre-budget meeting. Keep both IDs and links. Otherwise show separate rows. |
| Topic labels | Use budget, money and vote flags to suggest “Budget,” “Proposed spending” or “Possible vote.” Require explicit agenda support. Keep “Public hearing” for a hearing at this meeting. Omit uncertain labels. |
| Add to calendar | Offer an ICS file with confirmed local start, venue if known and notice link. Skip uncertain times. Notices give no end time, so events run one hour and say that the length is a placeholder. Warn that saved copies won’t update. |
| Town pages | Give each town a page with its meetings for the week and its past weeks. A town with nothing listed says so and links to the portal. |
| Town feeds | Add an RSS feed per town beside the county feed. Update entries by filing ID. |
| Calendar subscriptions | Offer a town calendar and a county calendar to subscribe to. Update by filing ID. Refresh every morning from Sunday to Friday. Mark a meeting canceled only when the state notice says so. A meeting filed or revised mid-week shows its agenda link with no preview until its version-matched draft passes validation. |
| Archive search | Index published text at build time with no server. Show the dates covered. Fall back to browsing past weeks if indexing fails. |

## Open the council pages with the first qualifying live council preview

The Charlestown, North Kingstown and Westerly council pages are built but unpublished. Phase 2 publishes them automatically. The Narragansett and South Kingstown connectors were built on December 13, 2026, so their council pages publish with the others. Narragansett still needs confirming on its first real agenda, expected in January. Add the venue from the notice beside the time. Link from the weekly row only when the state meeting ID matches a published page.

Give an overview, one line per covered item and short definitions for terms like *variance*. Explain the method and omissions. Withdraw outdated previews immediately. Show the revised agenda alone pending [independent review](reviewing.md). After three failures, keep just the source.

Keep “Report a mistake” private. The [automated correction process](feedback.md) rechecks the record, withdraws confirmed errors, posts a dated explanation within 48 hours and retries the draft. Never publish the reader’s message.

## Expand in the three priority towns

After council publication, extend reviewed coverage to school committees, planning boards and zoning boards in North Kingstown, Narragansett and South Kingstown, in that order. Apply the same fallback to each [town source](sources.md). Then add the following in order.

1. **How to weigh in.** Beside each item, give only the channel, registration steps and deadline in the linked notice. General comment or a livestream alone cannot establish a right to speak on that item. Remove expired instructions. If unclear, link to the notice alone.
2. **Dated notices.** For hearings, bids and road closures, require issuer, area, dates and town link. Remove expired notices. If a check fails, show only the last successful check and link.
3. **What happened.** Recaps have their own gate. Each minutes format must pass automated tests for discussion, deferral and approval. A different AI model checks every action, amount and vote against the cited passage. On disagreement or a format change, publish links only until checks pass again. Then add a separate recap below the original preview. Show “Minutes not yet posted” only after checking the correct board and session. If the check fails, link to the minutes index. Verified captions may support discussion only. Cite the minutes for each action and distinguish proposed costs from approved spending. Extract tallies and individual votes directly from minutes, never from AI prose.

**Public events and Sunday delivery wait for four live weeks with no uncorrected errors.** Log corrections within 48 hours.

`src/sca/accuracy.py` decides this from saved evidence on each council pipeline run. A week runs Monday to Sunday and counts when all of these hold:
- At least one council or board preview was approved by its meeting date.
- A site check passed on the live site after the first approval.
- The report form and its private inbox worked before the week began and never went more than a day during it without a passing check. Each check sends a test report through the live form.
- No reader report from that week is still open.
- Every correction reported that week was on the live site within 48 hours of the report.

A week that falls short does not count, and the weeks need not be consecutive. The gate also waits while any earlier report or correction is unresolved. Once passed, it stays passed. It covers council and board pages, which have the report form.

## Send the Sunday digest

- Filter events by date, town and category. Start with verified library, recreation and land trust feeds. Link to the organizer. Drop canceled, expired or stale listings.
- Publish Sunday’s web edition and email from linked, published entries. Name the towns covered. Lead with upcoming decisions and open deadlines, then verified outcomes and events. Limit news to linked headlines from current feeds.
- Email comes after the town feeds and calendar subscriptions, which need no outside service. Set up a provider once to handle signup, delivery and unsubscribe. Skip stale or over-budget editions. Never resend on uncertain delivery. Keep the dated web archive.

`src/sca/quality.py` already measures the covered towns on each council pipeline run and posts the result on [#38](https://github.com/crzyc98/southcounty-agenda/issues/38): agendas live within 24 hours of posting, confirmed errors per 100 previews and corrections later than 48 hours, over the last four weeks. A missing posting time counts as a miss. It is a baseline and holds nothing back.

Four consecutive weekly sends without manual edits unlock phase 5. Then settle the lighter coverage for the other six towns, keeping weekly listings wherever deeper coverage fails. Track errors and aim to preview 95% of agendas within 24 hours of posting.

## What waits and what stays out

Let reader demand guide phase 6. Topic pages need months of consistent tags. Track developments by stable application IDs and budgets by dated official versions. Leave gaps visible. Defer member histories until roll calls reliably match dated rosters. Missing votes stay unknown.

Later, try beach passes and parking in one town with structured seasonal data. Show published eligibility, fees, dates and purchase link. Require an end date and retire automatically. For beach and shellfishing closures, link only to the agency’s live status. Silence never means open.

## Editorial boundaries

Stay unofficial. Label AI copy with its date, source version and a warning that it can be wrong. Link every claim. Never invent details, report outcomes in previews, quote speakers or identify private residents. For personnel, discipline, litigation, executive sessions and minors, write no summary and leave the item to the linked agenda. Agenda titles can name private residents, so count unsummarized items without printing their titles.

Exclude AI news stories, police logs, crime roundups, candidate profiles, endorsements, opinion, obituaries and business reviews. Limit elections to current official notices. No accounts, personalized alerts, chatbots, sentiment scores, public comments or moderated submissions.

Keep costs under $30 a month. The repository is public, so reader reports, raw documents and subscriber data stay out of it. Scheduled agents on the owner’s Mac use existing subscriptions without a paid model key. GitHub Actions collects records and deploys to Cloudflare Pages. If drafting stalls, publish listings with official links. Only email needs one-time setup. Reader reports are the only human input. Nothing waits for owner review, approval or upkeep.
