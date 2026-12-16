"""Validate structured preview drafts against one agenda version.

Every check is conservative. A rejected draft publishes nothing beyond the
official agenda text. Passing here is screening only, never editorial approval.
"""

import re
from datetime import date

PROMPT = "prompt-v3"
BOARD_PROMPT = "board-v1"
LABEL = "AI-generated preview. May contain errors."
WITHHELD = "Withheld pending review."
KEYS = {"sha256", "generated_on", "overview", "evidence", "items", "terms", "tags"}
LIMIT = 220

OUTCOME = re.compile(
    r"\b(passed|failed|approved|adopted|rejected|denied|voted|enacted|unanimously"
    r"|carried|awarded|granted|ratified|defeated|decided|tabled)\b",
    re.IGNORECASE,
)
SENSITIVE = re.compile(
    r"\b(personnel(?!\s+(?:administration|rules|regulations|polic(?:y|ies))\b)"
    r"|litigation|lawsuits?"
    r"|(?:executive|closed)[\s‑–-]+sessions?|closed[\s‑–-]+meetings?"
    r"|minors|minor(?!\s+(?:subdivisions?|amendments?|modifications?|repairs?)\b)"
    r"|juveniles?|under[\s‑–-]+18|home[\s‑–-]?school\w*"
    r"|(?:child|student|pupil)(?:[’']s)? "
    r"(?:appeal|hearing|record|expulsion|suspension)s?"
    r"|disciplin\w+|(?:job|employee) performance"
    r"|(?:employee|staff|teacher) (?:suspension|dismissal|termination|evaluation)s?"
    r"|(?:suspension|dismissal|termination|non-?renewal)s? of "
    r"(?:employee|staff|teacher)s?"
    r"|candidates?|campaigns?)\b",
    re.IGNORECASE,
)
BOARD_PRIVATE = re.compile(
    r"\b(?:approval to hire|appointment of personnel|zoning enforcement|notice of violation|violation notice)\b",
    re.IGNORECASE,
)
BOARD_IDENTIFIER = re.compile(
    r"\b(?:\d+[a-z]?(?:-\d+)?\s+(?:[a-z.'’-]+\s+){1,5}"
    r"(?:street|road|lane|court|circle|avenue|drive|way|trail|place|boulevard|highway|extension|st|rd|ln|ave|dr|blvd)\b"
    r"|(?:map|lot|plat|parcel|ap)\s*#?\s*\d+|(?:zbr|za)[:-]+\d+)",
    re.IGNORECASE,
)


def sensitive_item(body, text):
    return SENSITIVE.search(text) or (
        not body.endswith(" Town Council") and BOARD_PRIVATE.search(text)
    )


TONE = re.compile(
    r"\b(controversial|contentious|embattled|heated|shocking|slams?|blasts?|likely"
    r"|probably|presumably|apparently|reportedly|rumou?rs?|allegedly)\b",
    re.IGNORECASE,
)
ROUTINE = re.compile(r"\broutine(ly)?\b", re.IGNORECASE)
MARKUP = re.compile(r"[<>\"“”`*_\[\]{}@\\]|https?:|www\.", re.IGNORECASE)
# A sensitive title carrying any of these is withheld, never shown as a title.
PERSON = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr|Esq|Jr|Sr)\b\.?|\bvs?\.\s|\b[A-Z][a-z]+ [A-Z]\. [A-Z][a-z]+"
)
# Reviewers read excerpts too. These catch the private details that slipped through.
TITLED = re.compile(
    r"\b(?:Mr|Mrs|Ms|Dr)\.? ([A-Z][a-z]+(?: [A-Z][a-z]+)?)|\b([A-Z][a-z]+), Esq"
)
PRIVATE_ROLE = re.compile(
    r"\b(?:interviews? (?:of|with)|(?:re)?appointment of|resignation of"
    r"|application of|petition of|claim of|request of|submitted by"
    r"|applicants?:?|owners?:?)\s+((?:[A-Z][a-z]+\s?){2,3})"
    r"|((?:[A-Z][a-z]+ ){2,3})(?:interview|resignation|appointment|application)\b"
)
PARCEL = re.compile(r"\b(?:map|lots?|plat|parcel|ap)\s*#?\s*\d+", re.IGNORECASE)
ENTITY = re.compile(r"\b(?:LLC|L\.L\.C|Inc|Corp|LLP|L\.P)\b")
MONEY = re.compile(r"\$\d[\d,]*(?:\.\d+)?")
CAPPED = re.compile(
    r"\b(?:not[\s-]+(?:to[\s-]+)?exceed|up to|maximum of|no more than)\b[^$]{0,120}$",
    re.IGNORECASE,
)
CAP_WORDS = re.compile(
    r"\b(?:up to|cap(?:ped)?|at most|no more than|maximum|not to exceed|limit(?:ed)?"
    r"|ceiling)\b",
    re.IGNORECASE,
)
TOKEN = re.compile(r"[A-Z][A-Za-z]*(?:[-'’][A-Za-z]+)*|\$?\d(?:[\d,.:/]*\d)?")
STARTERS = {
    "a", "an", "the", "this", "these", "it", "one", "two", "three", "four", "no",
    "also", "on", "in", "at", "for", "if", "when", "before", "after", "up", "both",
    "each", "some", "several", "members", "councilors", "residents", "drivers",
    "homeowners", "people", "businesses", "staff", "changes", "proposed",
    "new", "older", "public",
}  # fmt: skip
MONTHS = [
    "january", "february", "march", "april", "may", "june", "july", "august",
    "september", "october", "november", "december",
]  # fmt: skip
CALENDAR = {
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
    *MONTHS,
}
# Dates may be rewritten in plain style, such as Jan. 11, 2027 for 1/11/27.
PLAIN_DATE = re.compile(
    r"\b(Jan|Feb|Aug|Sept|Oct|Nov|Dec)\. (\d{1,2})(?:, (\d{4}))?"
    r"|\b(March|April|May|June|July) (\d{1,2})(?:, (\d{4}))?"
)
SOURCE_DATE = re.compile(
    rf"\b({'|'.join(MONTHS)})\.? (\d{{1,2}})(?:st|nd|rd|th)?(?:,? (\d{{4}}))?"
    r"|\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b",
    re.IGNORECASE,
)
RAW_DATE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{2,4}\b")
# Phrases that talk about the agenda instead of the business on it.
META = re.compile(
    r"\b(cited|listed|noted|stated|shown) (on|in) the agenda\b"
    r"|\bthe agenda (says|notes|lists|states|cites)\b",
    re.IGNORECASE,
)
# A street named in the agenda may be used as written, without a names entry.
STREET = re.compile(
    r"\b(?:[A-Z][a-z]+ ){1,3}(?:Road|Street|Lane|Court|Circle|Avenue|Drive|Way|Trail"
    r"|Place|Boulevard|Highway)\b"
)


def _source_dates(text):
    found = set()
    for month, day, year, m, d, y in SOURCE_DATE.findall(text):
        if month:
            found.add((MONTHS.index(month.lower()) + 1, int(day), int(year or 0)))
        else:
            found.add((int(m), int(d), int(y) + 2000 * (len(y) == 2)))
    return found


def _clean(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected non-empty text")
    return " ".join(value.split())


def _words(text):
    return {w.lower() for w in re.findall(r"[A-Za-z]+|\$?\d(?:[\d,.:/]*\d)?", text)}


def _names(record, settings):
    """Local spellings a draft may use: every listed name for the town."""
    town = settings["towns"][record["town"]]
    listed = [record["town"], record["body"], *settings.get("shared_names", [])]
    for value in town.values():
        if isinstance(value, list):
            listed.extend(value)
    return _words(" ".join(listed)) | CALENDAR


def _prose(line, scope, names):
    """Screen one AI-written sentence against the text it may draw from."""
    if len(line) > LIMIT or not line.endswith("."):
        raise ValueError("Expected one sentence within the length limit")
    body = re.sub(r"\b([ap])\.m\.", r"\1m", PLAIN_DATE.sub("the date", line)[:-1])
    if re.search(r"[.!?;]\s", body) or body.endswith(("!", "?")):
        raise ValueError("Expected one sentence")
    for pattern, reason in (
        (RAW_DATE, "Write dates in words, such as Jan. 11, 2027"),
        (META, "Describe the business, not the agenda"),
        (MARKUP, "Quotation or markup"),
        (OUTCOME, "Outcome language on a preview"),
        (TONE, "Characterizing or speculative language"),
        (
            ROUTINE,
            "Do not call items routine. Say where they sit, such as on the consent agenda",
        ),
        (SENSITIVE, "Requires title-only handling"),
    ):
        if pattern.search(line):
            raise ValueError(reason)
    known = _source_dates(scope)
    for abbreviated, day, year, full, day2, year2 in PLAIN_DATE.findall(line):
        month = (abbreviated or full).lower()[:3]
        number = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(month))
        wanted = (number, int(day or day2), int(year or year2 or 0))
        if not any(
            wanted == date or (not wanted[2] or not date[2]) and wanted[:2] == date[:2]
            for date in known
        ):
            raise ValueError(f"Date missing from source: {wanted}")
    line = PLAIN_DATE.sub("the date", line)
    source = _words(scope)
    names = names | _words(" ".join(STREET.findall(scope)))
    for index, match in enumerate(TOKEN.finditer(line)):
        token = re.sub(r"[’']s$", "", match.group())
        parts = [p.lower() for p in re.split(r"[-'’]", token)]
        if match.start() == 0 and index == 0 and parts[0] in STARTERS:
            continue
        if any(p not in source for p in parts):
            raise ValueError(f"Unmatched source term: {token}")
        if token[0].isalpha() and any(p not in names for p in parts):
            raise ValueError(f"Name missing from local list: {token}")


# An appointment item alone does not say whether a seat is empty.
VACANCY = re.compile(
    r"\b(?:seats?|positions?|posts?|spots?)\b.{0,90}\b(?:is|are) (?:now |currently )?open\b"
    r"|\bopen (?:[a-z-]+ ){0,3}(?:seats?|positions?)\b|\b(?:vacan(?:t|cy|cies)|unfilled)\b"
    r"|\b(?:board|commission|committee|council|authority) needs\b.{0,30}\bmembers?\b",
    re.IGNORECASE,
)
VACANCY_SOURCE = re.compile(
    r"\b(?:vacan(?:t|cy|cies)|unfilled|open (?:seats?|positions?))\b", re.IGNORECASE
)
ONE_MOTION = re.compile(r"\b(?:one|a single) (?:motion|vote)\b", re.IGNORECASE)
SEPARATED = re.compile(r"\b(?:unless|pulled|removed?|separate(?:ly)?)\b", re.IGNORECASE)


def _stage_claims(line, scope):
    """Check procedural claims against the cited excerpt or individual item."""
    source = scope.casefold()
    claim = re.search(
        r"\bno (?:final )?(?:decision|action|vote)(?: on (?:it|them|this))? "
        r"(?:is possible|can be (?:made|taken)|will be (?:made|taken))\b",
        line.casefold(),
    )
    if claim and claim.group() not in source:
        raise ValueError(
            "Describe the scheduled step or cite the exact restriction on a decision"
        )
    revised = r"\brevised (?:(?!notice\b)[a-z-]+ ){0,6}application\b"
    if (
        "revised notice" in source
        and re.search(revised, line.casefold())
        and not re.search(revised, source)
    ):
        raise ValueError("A revised notice does not establish a revised application")
    if VACANCY.search(line) and not VACANCY_SOURCE.search(scope):
        raise ValueError(
            "The item does not say a seat is open. Say councilors may make an appointment"
        )
    if ONE_MOTION.search(line) and not SEPARATED.search(line):
        raise ValueError(
            "Say an item can be pulled for separate discussion, or drop the one motion"
        )


def _caps(line, scope):
    """A figure the agenda caps must not read as a fixed price."""
    for figure in MONEY.finditer(line):
        amount = figure.group()
        capped = any(
            CAPPED.search(scope[max(0, found.start() - 140) : found.start()])
            for found in re.finditer(re.escape(amount) + r"(?!,?\d)", scope)
        )
        near = line[max(0, figure.start() - 40) : figure.end() + 25]
        if capped and not CAP_WORDS.search(near):
            raise ValueError(
                f"{amount} is a spending cap in the agenda. Write up to or no more than"
            )


def _excerpt(quote, scope, names=None, board=False):
    quote = _clean(quote)
    if quote not in scope:
        raise ValueError("Excerpt missing from source")
    if names is None:
        return quote
    people = [
        next(filter(None, m.groups()))
        for pattern in (TITLED, PRIVATE_ROLE)
        for m in pattern.finditer(quote)
    ]
    if (
        ENTITY.search(quote)
        or any(_words(person) - names for person in people)
        or (board and PARCEL.search(quote))
    ):
        raise ValueError(
            "Excerpt may identify a private party or parcel. "
            "Choose another excerpt or withhold the item"
        )
    return quote


def validate_preview(draft, record, settings):
    """Return a sanitized preview for independent review, or raise ValueError."""
    town = settings.get("towns", {}).get(record["town"])
    if not settings.get("content", {}).get("preview") or not (town or {}).get(
        "enabled"
    ):
        raise ValueError("Summaries disabled")
    if not isinstance(draft, dict) or set(draft) != KEYS:
        raise ValueError("Unexpected draft keys")
    if draft["sha256"] != record["sha256"]:
        raise ValueError("Document changed. Review a new draft.")
    generated = date.fromisoformat(str(draft["generated_on"]))
    if generated > date.today():
        raise ValueError("Future generation date")

    text = " ".join(record["text"].split())
    titles = [_clean(item) for item in record["items"]]
    names = _names(record, settings)
    closed = [t for t in titles if sensitive_item(record["body"], t)]

    overview, evidence = draft["overview"], draft["evidence"]
    if (
        not isinstance(overview, list)
        or not isinstance(evidence, list)
        or not 1 <= len(overview) <= 4
        or len(evidence) != len(overview)
    ):
        raise ValueError("Expected 1–4 overview sentences with matching excerpts")
    overview = [_clean(line) for line in overview]
    board = not record["body"].endswith(" Town Council")
    evidence = [_excerpt(quote, text, names, board) for quote in evidence]
    if len(set(overview)) != len(overview):
        raise ValueError("Repeated overview sentence")
    for line, quote in zip(overview, evidence, strict=True):
        if SENSITIVE.search(quote) or any(quote in t or t in quote for t in closed):
            raise ValueError("Overview draws on a sensitive item")
        _prose(line, text, names)
        _stage_claims(line, quote)
        _caps(line, text)

    rows = draft["items"]
    if not isinstance(rows, list) or len(rows) != len(titles):
        raise ValueError("Expected exactly one line per agenda item")
    items = []
    for row, title in zip(rows, titles, strict=True):
        if not isinstance(row, dict) or set(row) != {"line", "evidence"}:
            raise ValueError("Unexpected item keys")
        line = _clean(row["line"])
        if line == WITHHELD:
            if row["evidence"] != "":
                raise ValueError("Withheld items carry no excerpt")
            items.append({"line": WITHHELD, "evidence": "", "kind": "withheld"})
            continue
        quote = _excerpt(row["evidence"], title, names, board)
        if sensitive_item(record["body"], title):
            if PERSON.search(title):
                raise ValueError("Sensitive title may name a person. Withhold it.")
            if line != title:
                raise ValueError("Sensitive items are title only")
        if line == title:
            items.append({"line": title, "evidence": quote, "kind": "title_only"})
            continue
        _prose(line, title, names)
        _stage_claims(line, title)
        _caps(line, title)
        items.append({"line": line, "evidence": quote, "kind": "summary"})

    terms = draft["terms"]
    if not isinstance(terms, dict) or len(terms) > 8:
        raise ValueError("Expected at most eight terms")
    written = " ".join(
        overview + [i["line"] for i in items if i["kind"] == "summary"]
    ).lower()
    glossary = {}
    for term, meaning in terms.items():
        term, meaning = _clean(term), _clean(meaning)
        if (
            len(term) > 60
            or term.lower() not in text.lower()
            or term.lower() not in written
        ):
            raise ValueError(f"Term absent from the agenda or the preview: {term}")
        if re.search(r"\d", meaning):
            raise ValueError("Definitions carry no figures")
        _prose(meaning, term + " " + meaning.lower(), names)
        glossary[term] = meaning

    if not record["body"].endswith(" Town Council"):
        public = [
            *overview,
            *(i["line"] for i in items if i["kind"] == "summary"),
            *glossary,
            *glossary.values(),
        ]
        if any(
            BOARD_IDENTIFIER.search(line) or BOARD_PRIVATE.search(line)
            for line in public
        ):
            raise ValueError("Private board detail in preview")

    tags = draft["tags"]
    allowed = settings.get("tags", [])
    if (
        not isinstance(tags, list)
        or len(tags) > 5
        or len(set(map(str, tags))) != len(tags)
        or any(tag not in allowed for tag in tags)
    ):
        raise ValueError("Invalid tags")
    if (
        "hearing" in tags
        and record["body"].endswith(" Town Council")
        # Check the full item as well as the excerpt. A cropped excerpt can
        # hide the fact that this meeting only schedules a future hearing.
        and not any(
            item["kind"] == "summary"
            and re.search(r"\bpublic hearings?\b", item["evidence"], re.IGNORECASE)
            and not re.search(
                r"advertis|schedul|order(?:ing)? publication|public hearings?\W+none\b",
                title,
                re.IGNORECASE,
            )
            for item, title in zip(items, titles, strict=True)
        )
    ):
        raise ValueError(
            "Omit hearing tag unless a summarized item cites a public hearing "
            "at this meeting, without scheduling or advertising language"
        )

    return {
        "overview": overview,
        "evidence": evidence,
        "items": items,
        "terms": glossary,
        "tags": list(tags),
        "generated_on": generated.isoformat(),
        "source_version": record["sha256"],
        "document": record["document"],
        "label": LABEL,
        "prompt": PROMPT if record["body"].endswith(" Town Council") else BOARD_PROMPT,
    }
