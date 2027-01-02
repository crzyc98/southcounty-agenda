# Washington County source audit · December 12, 2026

Council sources are listed first. State [Open Meetings](https://opengov.sos.ri.gov/openmeetings) is the cross-check and fallback for every town. A calendar link is a discovery lead, not permission to crawl. This inventory distinguishes published links from downloads tested during the audit. No video transcript or vote data was inferred.

| Town | Agendas and minutes | Video | Calendar |
|---|---|---|---|
| Charlestown | [Town index](https://charlestownri.gov/agendasandminutes) → [IQM2](https://charlestownri.iqm2.com/Citizens/default.aspx), public PDF and minutes entries | [Webex streams](https://charlestownri.gov/streamtownmeetings), [town YouTube](https://www.youtube.com/channel/UC0os_Zm660uFE8oF-edgzog/featured). Check archive per meeting. | [IQM2 calendar](https://charlestownri.iqm2.com/Services/RSS.aspx?Feed=Calendar) returned HTML from an RSS endpoint. Match date, time and board. |
| Exeter | [Meetings](https://www.exeterri.gov/meetings) → [ClerkBase](https://clerkshq.com/exeter-ri). Council folder returned 500 during the weekly build. | No town recording host verified on the [council page](https://www.exeterri.gov/towncouncil). Use posted minutes. | [Calendar](https://www.exeterri.gov/calendar) links [RSS](https://www.exeterri.gov/calendar/rss) and [ICS](https://www.exeterri.gov/calendar/ical/calendar.ics). Both returned 403. Do not bypass. |
| Hopkinton | [CivicPlus Agenda Center](https://www.hopkintonri.gov/AgendaCenter) has separate agenda, packet and minutes links | [Town YouTube](https://www.youtube.com/@HopkintonRI/streams) | [Council ICS 23](https://www.hopkintonri.gov/common/modules/iCalendar/iCalendar.aspx?catID=23&feed=calendar) |
| Narragansett | [Clerk index](https://narragansettri.gov/674/Agendas-and-Minutes) → [Granicus](https://narragansettri.gov/673/Agenda-Granicus). Legacy ClerkBase is stale. | [Town YouTube](https://www.youtube.com/channel/UCaXrjLKjolyaFtqVXBLwEfg) | [Council ICS 21](https://www.narragansettri.gov/common/modules/iCalendar/iCalendar.aspx?catID=21&feed=calendar) |
| New Shoreham | [Clerk index](https://www.newshorehamri.gov/251/Agendas-Minutes) → [ClerkBase](https://clerkshq.com/NewShoreham-RI) | [Town YouTube](https://www.youtube.com/@Town-NewShoreham/streams) | [Council ICS 47](https://www.newshorehamri.gov/common/modules/iCalendar/iCalendar.aspx?catID=47&feed=calendar) |
| North Kingstown | [CivicPlus council](https://www.northkingstownri.gov/AgendaCenter/Town-Council-16/) and [agenda RSS](https://www.northkingstownri.gov/RSSFeed.aspx?ModID=65&CID=All-0). Match IDs to the meeting date, not the publication date. | [Granicus archive](https://northkingstownri.gov/505/Live-Streaming-and-Meeting-Archives). Its robots file bars unnamed robots, so no video or captions are read. Written [meeting overviews](recaps.md#early-recaps-from-a-towns-overview) are used instead. Link to [OpenRhodeIsland](https://northkingstown.openrhodeisland.org/) for existing transcripts. | [Council ICS 34](https://www.northkingstownri.gov/common/modules/iCalendar/iCalendar.aspx?catID=34&feed=calendar) |
| Richmond | [Council](https://www.richmondri.gov/191/Town-Council) → [ClerkBase](https://clerkshq.com/Richmond-RI). Other boards use [Agenda Center](https://www.richmondri.gov/AgendaCenter). | [Council YouTube](https://www.youtube.com/@richmondtowncouncil4066/streams) | [Council ICS 36](https://www.richmondri.gov/common/modules/iCalendar/iCalendar.aspx?catID=36&feed=calendar) |
| South Kingstown | [Town index](https://www.southkingstownri.gov/1435/Agendas-and-Minutes) → [CivicClerk](https://southkingstownri.portal.civicclerk.com/). ClerkBase has historical material. | [Council YouTube](https://www.youtube.com/@sktowncouncil/streams) ([town redirect](https://www.southkingstownri.gov/youtube) goes to `@TownOfSouthKingstown`) | [Main ICS 14](https://www.southkingstownri.gov/common/modules/iCalendar/iCalendar.aspx?catID=14&feed=calendar) |
| Westerly | [Town clerk](https://www.westerlyri.gov/208/Agendas-Minutes-Ordinances-Resolutions) → [ClerkBase](https://clerkshq.com/Westerly-RI), HTML docket and minutes folders | [Council YouTube](https://www.youtube.com/@WesterlyTownCouncil) | [Community events ICS 25](https://www.westerlyri.gov/common/modules/iCalendar/iCalendar.aspx?catID=25&feed=calendar), not a council index |

The seven CivicPlus calendar links were read from each town's iCalendar.aspx directory. Payloads and event reuse terms are unverified. Skip disallowed paths including RSS directories and Granicus publisher pages. Review robots again before adding any connector. Exeter's unavailable feeds and unconfirmed video are explicit gaps. Check those with the clerk before rollout. Use state filings while the existing Narragansett and South Kingstown legacy adapters are replaced.

## Priority town council sources · December 13, 2026

Narragansett: `narragansettri.granicus.com/robots.txt` disallows everything for unnamed robots, so the council pipeline reads the agenda the town files with the state. South Kingstown: the CivicClerk portal and its API allow fetching. Their robots file carries content signals of `search=yes, ai-train=no, use=reference` and sets none for AI input. The site links back to each agenda and trains nothing on it. Recheck both files before adding any other board.

## North Kingstown boards · December 13, 2026

| Board, as filed with the state | Agendas read from | Notes |
|---|---|---|
| North Kingstown School Committee (entity 2290) | State filing | The school department links to `nksd.granicus.com`, whose robots file disallows everything. No request was made to it. Subcommittees file as separate bodies and are not covered. |
| North Kingstown Planning Commission (entity 2287) | Agenda Center category “Planning Commission” | The index gives dates only. The time comes from the state filing. |
| North Kingstown Zoning Board of Review (entity 2303) | Agenda Center category “Zoning Board” | The town heading is shorter than the filed name. |

The town’s robots file sets a 10-second crawl delay, which the fetcher follows. Sample filings are saved in `tests/fixtures/nk_boards/`: planning 1097013 (Dec. 15, 6:30 p.m.), zoning 1096498 (Dec. 8, 6 p.m.) and school 1097180 (Dec. 15, 7 p.m.). Planning and zoning agendas name private applicants with addresses. School agendas list executive sessions, personnel items and homeschooling requests. These stay on the linked agenda.

Sources are set in `config/towns.yaml` under `boards`. `coverage` in `config/pilot.yaml` switches each board’s previews on. A board missing from `coverage`, a failed index or an unmatched state filing leaves the agenda link alone.

## Narragansett boards · December 13, 2026

| Board, as filed with the state | Agendas read from | Sample filing |
|---|---|---|
| Narragansett School Committee (entity 2101) | State filing | 1096612, Dec. 16, 7 p.m. |
| Narragansett Planning Board (entity 2097) | State filing | 1096956, Dec. 15, 6 p.m. |
| Narragansett Zoning Board (entity 2107) | State filing | 1096940, Dec. 17, 6:30 p.m. |

`narragansettri.granicus.com` disallows all robots, so no request was made to it. The town site’s Agenda Center is empty. Its Archive Center carries current School Committee agendas, but planning and zoning there stopped in April 2026, and the pipeline has no connector for it. The school department’s robots file redirects to plain http, so that host was not read. The samples are saved in `tests/fixtures/narragansett_boards/`.

Planning and zoning agendas name private applicants with addresses, and zoning lists appeals of violation notices. The school agenda has four executive-session items. These stay on the linked agenda.

## South Kingstown boards · December 13, 2026

The council continues to use CivicClerk. The three boards use copies filed
with the state. Check the exact body and entity before fetching an agenda.

| Board | State entity | Meeting (Eastern) | Extraction |
|---|---|---|---|
| School Committee | 3349 | [1096839](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1096839), Dec 8, 5 p.m. | 21 items. Ignore the BoardDocs export timestamp. The 6 p.m. session is a reconvening. |
| Planning Board | 3343 | [1096646](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1096646), Dec 8, 6:30 p.m. | 9 items. Stop at adjournment before the streaming link. |
| Zoning Board of Review | 3356 | [1096915](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1096915), Dec 16, 7 p.m. | 8 items. The scan has three separate cases under one heading. |

The fixtures in `tests/fixtures/sk_boards/` contain state PDFs and
trimmed detail pages. The replay reconstructs the expired December 8 index
rows from state records and uses the saved December 16 row. CI replays
saved OCR text for the scan. Production uses Tesseract with the existing
confidence checks. Missing, canceled or unreadable filings earn no preview.
Use [the board instructions](../pilot/board-v1.md) for drafting and review.

## The other six towns · December 15, 2026

Every council, school committee, planning board and zoning board in these towns files agendas with the state as PDFs. The existing `State` connector reads them, so no new town connector is needed. The audit opened up to four recent filings for each body and ran them through `sca.extraction`. Regular agendas were first filed at least 48 hours before the meeting, usually four days or more. That leaves room for a preview within 24 hours of posting.

Ratings come from comparing the split items with the agenda text. Ready still means a first live draft has to pass the panel.

| Town | Council | School | Planning | Zoning |
|---|---|---|---|---|
| Charlestown | Live (IQM2) | Chariho (455): ready. All 12 filings since April split correctly. | Not ready. Three of four state filings (486) were a cover line with no agenda. Check IQM2. | Not ready (499). One scan gave no items. |
| Westerly | Live (ClerkBase) | Ready (3972) | Not ready (3967), items lost | Ready (3999) |
| New Shoreham | Ready (2160) | Likely ready (2153) | Not ready (2150). Two of three gave no items. | Likely ready (2165). Read the meeting agenda, not the separate legal notice. |
| Richmond | Ready (3138) | Chariho, as above | Partly (3127). Site-walk notices give no items. | Likely ready (3140) |
| Hopkinton | Ready (1479). All nine filings from August 17 to December 7 split correctly. | Chariho, as above | Not ready (1476) | Not ready (1480), no items |
| Exeter | Ready (1182). Eleven of 12 filings since June split correctly, including five scans. The August 24 scan has 29 pages, over the 25-page limit, so it is not read. | Exeter-West Greenwich (1188): not ready, items merged | Partly (1175), lettered items only | Not ready (1186). New business is lost. |

### Proposed lighter coverage

- Every town keeps the weekly list, agenda links, feeds and calendars.
- Each town adds previews for its **town council only**. No board previews, recaps or notices. Charlestown and Westerly already have this.
- Order: New Shoreham and Richmond first, with the state filing as the source. Then Hopkinton and Exeter.
- Exeter sections are numbered. If a scan loses a heading, the numbers skip and the agenda is rejected, so no item appears under the wrong section.
- Chariho is the best next step after councils, because one agenda serves three towns. Its agendas can now be read, but previews are not proposed yet. Its “Recognition” section names students, so only that heading is kept as an item.
- Each town has its own `enabled` switch in `config/pilot.yaml`. An unread agenda or failed source leaves the agenda link in the weekly list.

This starts after four consecutive automated Sunday sends (#36).

### Bodies without a town in their name

The weekly list matches town names, so these local bodies were missing until December 15, 2026. They are now listed by state entity in `config/towns.yaml`: Chariho’s regional school committee and active committees (Richmond), Block Island Utility District (New Shoreham), Misquamicut Fire Department (Westerly), Willett Free Library (North Kingstown) and Kingston Hill Academy (South Kingstown). Each was placed by the address on its state filings. Chariho also serves Charlestown and Hopkinton, but appears once, under Richmond, where its campus is. The check covered the state’s upcoming list that day, so a body with no meeting on file then could still be missing.

## Pilot choice

Charlestown, North Kingstown and Westerly each supplied current council documents in the December 14 issue. They exercise IQM2, CivicPlus and ClerkBase respectively. Westerly had two sessions on one date, a useful check against attaching the wrong document. All three have minutes indexes and video leads. Confirm captions and permissions separately before recap work.

### Narragansett verification, December 13, 2026

The [state index](https://opengov.sos.ri.gov/openmeetings) returned one
Narragansett council filing in the December 13–January 3 discovery window.
[1097051](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1097051)
was the January 1 annual calendar. Discovery correctly returned no agendas.
No Granicus requests were made.

For a historical check, the [December 7 meeting](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1096781)
at 7 p.m. Eastern had two state PDFs. Both were retrieved from the state.
The revised file matched the existing fixture byte for byte.

| Filing time (Eastern) | PDF | SHA-256 |
| --- | --- | --- |
| Dec 3, 5:13 p.m. | 573108.pdf | `6d90ecdcde34e6d171c31e82a83869595ceb0417a17ff397658d8cdf4dbb3503` |
| Dec 4, 3:22 p.m. | 573220.pdf | `4293cd0ce5fe1505a53f950db9422074742e11448b8becfd7da2b78881e2982b` |

Run `uv run pytest tests/test_priority_towns.py -k narragansett_revision`
to replay the reconstructed listing and detail pages against the actual PDFs.
Both versions yielded 41 items using PDF text. The revision kept MeetingID
1096781, withdrew the old preview and queued the new hash. The test uses
synthetic draft and review records in a temporary directory. It earns no
gate credit. Issue #20 still needs an upcoming agenda with a real draft and
independent review.

### Narragansett live run, December 17–19, 2026

The first real council agendas were two filings for Monday, December 21.
Both came from the state. No Granicus request was made, and the annual
calendar stayed out of discovery.

| | Work session | Regular meeting |
| --- | --- | --- |
| State filing | [1097441](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1097441) | [1097461](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1097461) |
| Time on the notice and in saved state | 6 p.m. | 7 p.m. |
| Filed (Eastern) | Dec 17, 1:01 p.m. | Dec 17, 6:52 p.m. |
| PDF | 574477.pdf | 574520.pdf |
| SHA-256 | `95403c071bec76f7533ffa7be7c7080e0ac33fd8f257e165f24ca7bccf8fac6d` | `22a18dd7cd5e5c5d10a188985909627a385378a51a8af8429b3a1493fcf55e68` |
| Collected | Dec 18, 8:13 a.m. | Dec 18, 8:13 a.m. |
| Extraction | PDF text, 2 items | PDF text, 24 items |
| Panel (Astra, Neon, Fable) | 10, 10, 10 | 7, 7, 9 rejected; redraft 8, 9, 9 |
| Review merged | Dec 18, 12:55 p.m. | Dec 18, 12:55 p.m. |
| Live | Dec 19, 8:40 a.m. | Dec 19, 8:40 a.m. |

On December 19 both PDFs were downloaded again from the state and matched
the saved hashes. Each state notice still listed one agenda file, so no
revision has been filed and the new-address check has no live evidence yet.
The saved December 7 replay above remains the only proof of it.

Two gaps showed up.

- The work session has one item, `A.1`, under `A. WORK SESSION`. The splitter
  for this format wanted three items, so another format read it as two items
  with the wrong heading and counted the adjournment. The live preview's
  summary line is correct, but the page reports one omitted item that is only
  the adjournment. A section letter directly above its own item is now enough.
  `tests/test_priority_towns.py -k single_item_work_session` replays the
  actual PDF.
- The reviews merged 42 minutes after the midday council run, and nothing
  published them until the next morning. Posting to live took about 44 and 38
  hours against a 24-hour target. A merge that changes `pilot/reviews.json` or
  `pilot/recaps.json` now starts publication by itself.

## Dated public notices (#29)

The twice-daily council run checks each town’s CivicPlus News Flash RSS feed and open bid listings separately. The links below are the reader-facing pages.

| Town | Hearings and closures | Bids |
| --- | --- | --- |
| North Kingstown | [Town notices](https://www.northkingstownri.gov/CivicAlerts.aspx) | [Town bids](https://www.northkingstownri.gov/Bids.aspx) |
| Narragansett | [Town notices](https://www.narragansettri.gov/CivicAlerts.aspx) | [Town bids](https://www.narragansettri.gov/Bids.aspx) |
| South Kingstown | [Town notices](https://www.southkingstownri.gov/CivicAlerts.aspx) | [Town bids](https://www.southkingstownri.gov/Bids.aspx) |

Coverage is selective. The feed must explicitly name the hearing body, affected road or townwide scope and hearing time. A venue alone does not identify the affected area. A road closure needs the road and both times on the same day. Bids need a recognized public site or townwide scope in the title, an open detail page and matching closing times. The town is the issuer for its bid listings and closure announcements. Times use Rhode Island local time. Readers follow the town link for full terms and changes.

The run replaces each source’s records in `pilot/notices.json`. A failed check drops that source’s details and keeps its previous successful check time, if any. The build and browser hide hearings at their start, bids at their deadline and closures at their end. Details also disappear after 24 hours without a successful check, covering a missed pipeline run. The source links remain available without JavaScript. Publication follows the council gate and a reset hides the entire notices section.

The December 13, 2026 samples in `tests/fixtures/bids/` and `tests/fixtures/notices/` include one qualifying North Kingstown clubhouse bid. No saved hearing or closure met all requirements. Synthetic feed entries exercise those positive cases.

## Minutes recap gate (#30)

`src/sca/recaps.py` qualifies each council minutes format privately before any recap facts can be released. Each registered body pairs a dedicated parser under `src/sca/minutes/` with three verbatim, source-backed control passages (`discussion`, `deferral`, `approval`) under `tests/fixtures/minutes/`.

| Body | Source of approved minutes controls | Control fixture |
| --- | --- | --- |
| North Kingstown Town Council | State filing [1096248](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1096248) (Nov. 23, 2026 regular meeting) | `tests/fixtures/minutes/north_kingstown_council.json` |
| Narragansett Town Council | State filings [1094808](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1094808) (Oct. 19, 2026) and [1095326](https://opengov.sos.ri.gov/OpenMeetingsPublic/ViewMeetingDetailByID?MeetingID=1095326) (Nov. 2, 2026); no Granicus requests were made | `tests/fixtures/minutes/narragansett_council.json` |
| South Kingstown Town Council | CivicClerk approved minutes files 7042 (July 13, 2026), 8386 (Oct. 26, 2026) and 8438 (Nov. 9, 2026). Headings changed from capitals to title case on Nov. 23, 2026. Both are read | `tests/fixtures/minutes/south_kingstown_council.json` |

Qualification hashes the parser source and its three controls into `pilot/recap-gate.json`. During evaluation, every passage in the source document must classify cleanly under that format, sensitive passages are rejected, every claimed amount and vote must match its cited passage with strict boundaries, and a different automated model must confirm every claim. A reviewer disagreement withholds that meeting's recap. A signature change or unrecognized passage layout revokes qualification for the whole format until it is requalified and re-reviewed.

When `content.recap` is enabled in `config/pilot.yaml`, `sca.build.council` reads `pilot/recaps.json` and renders a separate **What happened** section below the original preview without rewriting preview copy (#31). “Minutes not yet posted” appears only when `check` confirms the exact board, date and session (state filing ID or local clock); uncertain or failed checks link to the minutes index alone. Verified actions cite the posted minutes link, keep proposed costs separate from approved spending (rejecting approved-spending claims on non-approval actions), extract vote tallies and individual dissents/recusals directly from minutes parsers rather than AI prose, and limit verified captions to discussion notes only.

### Staging verified recaps (#31)

[Recaps](recaps.md) describes the automatic process for councils the collector covers. The steps below remain for manual checks. The private minutes workflow uses the state filing ID. It runs separately from preview review and never changes an agenda preview.

1. On initial qualification or after a format reset, run `uv run python -m sca.recaps qualify "North Kingstown Town Council"` with the exact registered body. Requalification invalidates all previous reviews for that body.
2. For posted minutes, run `uv run python -m sca.recaps check source.json draft.json`. The source contains `body`, ISO `date`, `meeting_id`, official minutes `url` and ordered full decision `passages`. The draft contains `drafter` and `items`. Each item names a zero-based `passage` and an `action` (discussion, deferral, approval or first_reading). Use explicit `proposed_amount` and `approved_amount` fields. A generic amount has no public spending label. Keep votes and money out of summary prose.
3. A different automated model checks the packet against the minutes, including each summary and the parser’s complete vote record. It returns the packet `id`, its exact model ID followed by ` (automated)` as `reviewer`, and ordered copies of all claims in `checks`, each with a boolean `confirmed`. Run the same check with `--review review.json`. Never copy confirmations from a different packet.
4. Run `uv run python -m sca.recaps stage FILING_ID record.json` for each check, including failures. The record contains `check` with `ok`, `body`, `date` and `meeting_id`, plus `status` of `pending` or `posted`. Posted records include the same `source` and `draft` objects used for review. A failed check can use `{"check":{"ok":false}}`. Staging replaces the saved entry and removes old details on failure. The builder rechecks the saved approval, session and qualification before displaying any claims.

Optional verified YouTube captions may supply a discussion topic while minutes are pending. Each note pairs its evidence with a line such as “Members discussed drainage repairs.” The topic must match the evidence. Omit decisions, votes, dollar amounts and sensitive matters. If the session is uncertain or the format loses qualification, only the configured index link survives.

### Meeting video and transcript audit · December 16, 2026 (#156)

No permitted, automated path exists to collect council meeting transcripts or video captions without bypassing `robots.txt` or platform terms:

- **YouTube (`youtube.com/robots.txt`, Data API v3, Terms of Service):** `robots.txt` disallows `/api/` (blocking `/api/timedtext`), `/timedtext_video`, `/youtubei/`, `/feeds/videos.xml`, `/results`, `/get_video`, `/get_video_info` and `/file_download` for `*`. The official YouTube Data API v3 can list public channel videos and caption metadata, but `captions.download` requires OAuth 2.0 authorization from the video owner (`youtube.force-ssl` or `youtubepartner`) and returns `403 Forbidden` for third-party videos. YouTube's Terms of Service and API Developer Policies also prohibit scraping and prohibit downloading or separating audio for local transcription.
- **South Kingstown:** Checked `southkingstownri.api.civicclerk.com/v1/Events` (robots-allowed) across past 2026 Town Council meetings (`categoryId eq 28`), plus `www.southkingstownri.gov/412/Town-Council`, `/1435/Agendas-and-Minutes`, `/CivicMedia.aspx`, `/Archive.aspx` and `/CivicAlerts.aspx`. CivicClerk stores only the static channel link `https://youtube.com/@sktowncouncil/streams` in `externalMediaUrl` with no uploaded media or caption files; `publishedFiles` carries agendas, packets and minutes only. `CivicMedia.aspx` holds a single October 2026 ballot-item clip, not council meeting archives. No written meeting overviews exist.
- **Narragansett:** Checked `www.narragansettri.gov/704/Town-Council`, `/674/Agendas-and-Minutes`, `/673/Agenda-Granicus`, `/Faq.aspx?QID=117` and `/Archive.aspx`. FAQ 117 directs residents to YouTube for council meeting video. The Granicus archive (`narragansettri.granicus.com/robots.txt`) disallows all unnamed robots (`Disallow: /`). The Archive Center's Town Council category holds agendas only (none after February 2, 2026) and no written meeting overviews.
- **North Kingstown:** `/505/Live-Streaming-and-Meeting-Archives` hosts Town Council video only on `northkingstown.granicus.com` (YouTube is linked only for the School Committee). `northkingstown.granicus.com/robots.txt` disallows all unnamed robots (`Disallow: /`). Written [meeting overviews](recaps.md#early-recaps-from-a-towns-overview) via `src/sca/overview.py` remain the permitted early-recap source, without bypassing `robots.txt` or duplicating OpenRhodeIsland.

Automated video-transcript recaps (#155) should stay closed unless a town grants written permission / API access or publishes recordings or transcripts on a robots-allowed host. Two narrow exceptions exist in [TASKS.md](../TASKS.md): a video the owner chooses to download by hand (December 31, 2026), and first-party YouTube video discussion context via the official YouTube Data API v3 plus Gemini REST API (`src/sca/video_context.py`, January 2, 2027) for public South Kingstown (`UCOz_gL-w5KrVcyoMxojLVmw`) and Narragansett (`UCaXrjLKjolyaFtqVXBLwEfg`) Town Council recordings without downloading or scraping. North Kingstown's Granicus host remains excluded.

### North Kingstown meeting overview timing · December 19, 2026

Observed across five fall 2026 Town Council meetings on [`/457/Town-Council`](https://www.northkingstownri.gov/457/Town-Council):

| Meeting | Overview file | PDF `CreationDate` (ET) | PDF lag | Linked on Town Council page |
| --- | --- | --- | --- | --- |
| Oct. 19, 2026 | `/DocumentCenter/View/14809` | Oct. 22, 2026 08:43 | ~2.5 days | Before Dec. 15 audit |
| Nov. 9, 2026 | `/DocumentCenter/View/14857` | Nov. 10, 2026 11:31 | ~16.5 hours | Before Dec. 15 audit |
| Nov. 23, 2026 | `/DocumentCenter/View/14904` | Nov. 24, 2026 12:03 | ~17 hours | Before Dec. 15 audit |
| Dec. 7, 2026 | `/DocumentCenter/View/14942` | Dec. 8, 2026 13:44 | ~20 hours | Between Dec. 18 12:42 PM and Dec. 19 8:34 AM ET (11+ days; after final minutes) |
| Dec. 14, 2026 | `/DocumentCenter/View/14960` | Dec. 16, 2026 14:50 | ~45 hours | Between Dec. 18 12:42 PM and Dec. 19 8:34 AM ET (4–5 days) |

PDFs are typically exported within 1–3 days of the meeting, while the links on `/457/Town-Council` can lag several additional days when added in batches. The council pipeline collected the December 14 overview on December 19 (`pilot/overviews.json`, #192).

## Community event feeds (#33)

`src/sca/events.py` ingests verified ICS and CivicPlus calendar RSS feeds audited against `robots.txt`. Every listing links directly to its organizer’s HTTPS domain.

| Organizer | Town | Category | Verified feed |
| --- | --- | --- | --- |
| South Kingstown Public Library (Peace Dale) | South Kingstown | Library | `https://skpl.libcal.com/ical_subscribe.php?src=p&cid=18616` (`Crawl-delay: 10`) |
| Town of North Kingstown / Recreation | North Kingstown | Recreation | `https://www.northkingstownri.gov/RSSFeed.aspx?ModID=58&CID=Events-68` and `CID=Recreation-31` |
| Narragansett Parks & Recreation | Narragansett | Recreation | `https://www.narragansettri.gov/RSSFeed.aspx?ModID=58&CID=Parks-Recreation-33` |
| South Kingstown Recreation Center | South Kingstown | Recreation | `https://www.southkingstownri.gov/RSSFeed.aspx?ModID=58&CID=Recreation-Center-58` |
| Rhode Island Land Trust Council | Washington County | Land trust | `https://rilandtrusts.org/events/?ical=1` |

Excluded during the December 13, 2026 audit: `northkingstown-ri.whofi.com` disallows all crawlers in `robots.txt` (`Disallow: /`), `westerlylandtrust.org` returned an anti-bot interstitial, and `narlib.org` and `sklt.org` did not expose a structured ICS or calendar RSS feed. No requests were made past disallowed paths.

The council pipeline collects these feeds into `pilot/events.json` on every run, keeping the next 30 days. It skips public body meetings, which have their own listings. A failed feed adds a warning. Private Sunday rehearsals count the events before publication is on.

On December 15, 2026 all six feeds responded. The library, North Kingstown and land trust feeds had events. Both other recreation feeds and the North Kingstown recreation feed were empty. Their towns’ combined calendars held only government meetings, courts and closures apart from the same North Kingstown event.

Canceled items (`STATUS:CANCELLED` or canceled wording in titles), expired listings (`ends <= now`) and stale or failed feeds (not refreshed within 48 hours) are dropped automatically at collection, build and browser render time. Saved real feed fixtures live in `tests/fixtures/events/`. Publication is gated behind `content.events` in `config/pilot.yaml` until the Phase 3 live gate (#32) passes.
