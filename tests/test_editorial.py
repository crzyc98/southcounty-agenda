import copy
import json
from pathlib import Path

import pytest
import yaml

from sca import editorial
from sca.editorial import BOARD_IDENTIFIER, SENSITIVE, WITHHELD, validate_preview

SETTINGS = yaml.safe_load(Path("config/pilot.yaml").read_text())
ROWS = json.loads(Path("data/2026-12-14/meetings.json").read_text())
TEXT = next(r for r in ROWS if r["source"].endswith("=1097106"))["agenda_text"]
ITEMS = [
    "Resolution Authorizing the Deletion to the Tax Rolls ($19,108.35)",
    "Rules Of Procedure to Govern 2026-2028 Town Council – Discussion and Possible Action",
    "a) 42-25-5(a)(2) Pending Litigation - Updates",
]
RECORD = {
    "town": "Westerly",
    "body": "Westerly Town Council",
    "date": "2026-12-14",
    "time": "18:00",
    "sha256": "abc",
    "text": TEXT,
    "items": ITEMS,
    "document": "https://example.org/agenda",
}
DRAFT = {
    "sha256": "abc",
    "generated_on": "2026-12-12",
    "overview": [
        "The council will discuss its rules of procedure and may act on them.",
        "A proposed resolution would delete $19,108.35 from the tax rolls.",
    ],
    "evidence": [
        "Rules Of Procedure to Govern 2026-2028 Town Council",
        "Deletion to the Tax Rolls ($19,108.35)",
    ],
    "items": [
        {
            "line": "A proposed resolution would delete $19,108.35 from the tax rolls.",
            "evidence": "Deletion to the Tax Rolls ($19,108.35)",
        },
        {
            "line": "The Town Council will discuss its rules of procedure and may act.",
            "evidence": "Rules Of Procedure",
        },
        {"line": ITEMS[2], "evidence": "Pending Litigation"},
    ],
    "terms": {"tax rolls": "The list of taxable property and what each owner owes."},
    "tags": ["taxes"],
}


def change(**fields):
    return {**copy.deepcopy(DRAFT), **fields}


def item(index, line, evidence=None):
    draft = copy.deepcopy(DRAFT)
    if evidence is not None:
        draft["items"][index]["evidence"] = evidence
    draft["items"][index]["line"] = line
    return draft


def overview(line):
    return change(overview=[line, DRAFT["overview"][1]])


def test_valid_preview():
    preview = validate_preview(DRAFT, RECORD, SETTINGS)
    assert [i["kind"] for i in preview["items"]] == ["summary", "summary", "title_only"]
    assert preview["source_version"] == "abc"
    assert preview["document"] == RECORD["document"]
    assert preview["prompt"] == "prompt-v3"
    assert preview["label"].startswith("AI-generated")
    assert "sha256" not in preview


def test_withheld_item():
    preview = validate_preview(item(2, WITHHELD, ""), RECORD, SETTINGS)
    assert preview["items"][2] == {"line": WITHHELD, "evidence": "", "kind": "withheld"}


@pytest.mark.parametrize(
    "draft",
    [
        [],
        {k: v for k, v in DRAFT.items() if k != "tags"},
        change(flags=[]),
        change(sha256="other"),
        change(generated_on="2999-01-01"),
        change(generated_on="yesterday"),
        change(overview=[], evidence=[]),
        change(overview=DRAFT["overview"] * 2, evidence=DRAFT["evidence"] * 2),
        change(evidence=["Rules Of Procedure", "not in the agenda"]),
        change(evidence=["Pending Litigation - Updates", DRAFT["evidence"][1]]),
        overview("The council approved its rules of procedure."),
        overview("The council will hear from Jane Smith."),
        overview("The council will hear from Peter Lewiss."),
        overview("The council may discuss pending litigation."),
        overview("The council will review $90127 in spending."),
        overview("The council said “yes” to its rules."),
        overview("The council will likely discuss its rules."),
        overview("The council will discuss its rules as a routine item."),
        overview("The council will discuss its rules. It may act."),
        overview("The council will discuss its rules"),
        overview("The council will discuss " + "rules " * 40 + "."),
        overview("See https://example.org for the rules."),
        change(items=DRAFT["items"][:2]),
        change(items=DRAFT["items"][::-1]),
        change(items=[{**DRAFT["items"][0], "note": ""}, *DRAFT["items"][1:]]),
        item(0, DRAFT["items"][0]["line"], "Rules Of Procedure"),
        item(0, "A proposed resolution would delete $29,476.11 from the tax rolls."),
        item(2, "The council may get an update on a legal matter."),
        item(2, WITHHELD),
        change(terms={"consent decree": "A court order both sides accept."}),
        change(terms={"tax rolls": "A list worth $5 million."}),
        change(terms=[]),
        change(tags=["gossip"]),
        change(tags=["taxes", "taxes"]),
    ],
)
def test_rejected(draft):
    with pytest.raises(ValueError):
        validate_preview(draft, RECORD, SETTINGS)


def test_sensitive_title_with_a_name_must_be_withheld():
    title = "Litigation - strategy with Marisa Desautel, Esq."
    record = {**RECORD, "items": [*ITEMS[:2], title], "text": TEXT + "\n" + title}
    with pytest.raises(ValueError, match="Withhold"):
        validate_preview(item(2, title, "Litigation"), record, SETTINGS)
    validate_preview(item(2, WITHHELD, ""), record, SETTINGS)


def test_personnel_administration_is_a_department_not_a_personnel_matter():
    assert not SENSITIVE.search(
        "funding through the Personnel\nAdministration's account"
    )
    assert SENSITIVE.search("Personnel matter")
    assert SENSITIVE.search("Personnel: administration of discipline")


def test_kill_switches():
    for path in (("content", "preview"), ("towns", "Westerly", "enabled")):
        settings = copy.deepcopy(SETTINGS)
        target = settings
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = False
        with pytest.raises(ValueError, match="disabled"):
            validate_preview(DRAFT, RECORD, settings)
    with pytest.raises(ValueError, match="disabled"):
        validate_preview(DRAFT, {**RECORD, "town": "Exeter"}, SETTINGS)


def test_plain_dates_streets_and_agenda_speak():
    record = {
        **RECORD,
        "text": TEXT + " Stop Signs (Esker Lane) Public Hearing on 1/11/27",
        "items": [*ITEMS, "Stop Signs (Esker Lane) Public Hearing on 1/11/27"],
    }

    def last(line):
        row = {"line": line, "evidence": "Stop Signs (Esker Lane)"}
        draft = {**copy.deepcopy(DRAFT), "items": [*DRAFT["items"], row]}
        return validate_preview(draft, record, SETTINGS)["items"][-1]["line"]

    good = "A public hearing on stop signs for Esker Lane is set for Jan. 11, 2027."
    assert last(good) == good
    for bad in (
        "A public hearing on stop signs is set for 1/11/27.",  # raw date
        "A public hearing on stop signs is set for Jan. 12, 2027.",  # wrong date
        "A public hearing on stop signs for Kettle Court is planned.",  # not in source
        "Stop signs are covered under a rule cited on the agenda.",  # agenda-speak
    ):
        with pytest.raises(ValueError):
            last(bad)


@pytest.mark.parametrize(
    "title",
    [
        "Closed-session minutes",
        "EXECUTIVE SESSIONS",
        "Closed meeting on contract negotiations",
        "Employee suspension",
        "Employee performance evaluation",
        "Student expulsion hearing",
        "Pupil’s suspension",
        "Disciplinary appeal",
        "A hearing involving minors",
        "Petition for a resident under 18",
    ],
)
def test_sensitive_items_stay_out_of_summaries_and_overviews(title):
    title += " — case update"
    record = {**RECORD, "items": [*ITEMS[:2], title], "text": TEXT + "\n" + title}
    with pytest.raises(ValueError, match="Sensitive items"):
        validate_preview(
            item(2, "The council will hear an update.", "case update"), record, SETTINGS
        )
    private = item(2, title, "case update")
    assert (
        validate_preview(private, record, SETTINGS)["items"][2]["kind"] == "title_only"
    )
    private["evidence"][0] = "case update"
    with pytest.raises(ValueError, match="sensitive item"):
        validate_preview(private, record, SETTINGS)
    validate_preview(item(2, WITHHELD, ""), record, SETTINGS)


@pytest.mark.parametrize(
    "title",
    [
        "Minor subdivision application",
        "Minor repairs to the library",
        "Road closed for construction",
        "Suspension of a liquor license",
        "Executive director report",
        "Modification of a school bus contract",
    ],
)
def test_ordinary_business_does_not_trigger_sensitive_handling(title):
    assert not SENSITIVE.search(title)


@pytest.mark.parametrize("prefix", ["Ordering Advertised for ", "Schedule a ", ""])
def test_hearing_tag_checks_full_item_even_with_cropped_evidence(prefix):
    title = prefix + "Public Hearing on the tax rolls"
    record = {**RECORD, "items": [*ITEMS, title], "text": TEXT + "\n" + title}
    draft = copy.deepcopy(DRAFT)
    draft["tags"] = ["hearing"]
    draft["items"].append(
        {
            "line": "A public hearing concerns the tax rolls.",
            "evidence": "Public Hearing",
        }
    )
    if prefix:
        with pytest.raises(ValueError, match="Omit hearing tag"):
            validate_preview(draft, record, SETTINGS)
    else:
        assert validate_preview(draft, record, SETTINGS)["tags"] == ["hearing"]


def screened(title, line, evidence, body="Westerly Town Council"):
    record = {**RECORD, "body": body, "text": title, "items": [title]}
    draft = change(
        overview=[line],
        evidence=[evidence],
        items=[{"line": line, "evidence": evidence}],
        terms={},
        tags=[],
    )
    return validate_preview(draft, record, SETTINGS)


def test_spending_caps_cannot_read_as_fixed_prices():
    title = "Award of contract for aerial photography at an amount not to exceed $80,079.12, and a fee of $25.00"
    evidence = "aerial photography"
    with pytest.raises(ValueError, match="spending cap"):
        screened(
            title,
            "A contract of $80,079.12 for aerial photography is proposed.",
            evidence,
        )
    screened(
        title,
        "A contract of up to $80,079.12 for aerial photography is proposed.",
        evidence,
    )
    screened(title, "A fee of $25.00 is proposed.", "a fee of $25.00")


@pytest.mark.parametrize(
    "title,evidence,body",
    [
        (
            "Sarah Schofield interview for appointment to a commission",
            "Sarah Schofield interview",
            "Westerly Town Council",
        ),
        (
            "Application of GDQ ESS, LLC for a license to construct storage",
            "GDQ ESS, LLC",
            "Westerly Town Council",
        ),
        (
            "A project located at AP 177 Lots 29 & 30 for review",
            "AP 177 Lots 29",
            "Westerly Planning Board",
        ),
    ],
)
def test_excerpts_cannot_identify_private_parties_or_parcels(title, evidence, body):
    with pytest.raises(ValueError, match="private party or parcel"):
        screened(title, "A project is set for review.", evidence, body)
    screened(title, "A project is set for review.", title.split()[-1], body)


@pytest.mark.parametrize(
    "line,private",
    [
        ("a License to Construct a 208 MW Battery Energy Storage", False),
        ("2. Approval of 2027-2028 Program of Studies", False),
        ("A.5 2027 Meeting Schedule Draft: For Action", False),
        ("a deck at 14 Ocean View Dr", True),
        ("relief for 120 Boston Neck Road", True),
    ],
)
def test_board_identifier_matches_addresses_not_word_prefixes(line, private):
    assert bool(BOARD_IDENTIFIER.search(line)) == private


def test_charlestown_first_reading_does_not_establish_a_ban_on_action():
    # December 14 panel history. Keep these excerpts independent of live state.
    title = "Introduction and First Reading of Ordinance #438, an Ordinance Amending Chapter 218 – Zoning (Battery Energy Storage Systems)"
    line = "Proposed zoning changes for battery energy storage systems get a first reading, so no final decision on them is possible at this meeting."
    with pytest.raises(ValueError, match="decision"):
        screened(title, line, "First Reading")
    screened(title, "The zoning changes get a first reading.", "First Reading")
    explicit = title + " — No final action will be taken."
    screened(
        explicit, "No final action will be taken.", "No final action will be taken"
    )


@pytest.mark.parametrize(
    "line",
    [
        "An at-large alternate seat on the technology advisory committee is open, with a term to March 1, 2029.",
        "The technology advisory committee needs two alternate members.",
        "There is a vacancy on the technology advisory committee.",
    ],
)
def test_appointment_item_does_not_establish_an_open_seat(line):
    title = "Appointment of two alternate members at large to the technology advisory committee, term to March 1, 2029"
    with pytest.raises(ValueError, match="does not say a seat is open"):
        editorial._stage_claims(line, title)
    editorial._stage_claims(line, title + " (vacant)")
    editorial._stage_claims(
        "Councilors may make an appointment to the technology advisory committee.",
        title,
    )
    editorial._stage_claims("Councilors receive an email about open space.", title)


def test_one_motion_claim_needs_the_separate_discussion_exception():
    title = "Consent agenda: tax abatements"
    line = "Tax abatements are on the consent agenda, a group of items handled in one motion"
    with pytest.raises(ValueError, match="separate discussion"):
        editorial._stage_claims(line + ".", title)
    editorial._stage_claims(line + " unless an item is pulled.", title)


def test_north_kingstown_revised_notice_keeps_modifier_on_notice():
    title = "Coastal Resources Management Council Application Number 2026-07-017 (revised notice) to replace and improve the existing timber pier"
    evidence = "replace and improve the existing timber pier"
    with pytest.raises(ValueError, match="revised notice"):
        screened(
            title, "Councilors take up a revised application for a pier.", evidence
        )
    screened(
        title, "Councilors take up a revised notice about the application.", evidence
    )
    screened(
        title.replace("Application", "Revised Application"),
        "Councilors take up a revised application for a pier.",
        evidence,
    )


def test_revised_application_checked_against_item_even_with_short_excerpt():
    title = "Coastal Resources Management Council Application Number 2026-07-017 (revised notice) to replace and improve the existing timber pier"
    record = {
        **RECORD,
        "town": "North Kingstown",
        "body": "North Kingstown Town Council",
        "text": title,
        "items": [title],
    }
    excerpt = "replace and improve the existing timber pier"
    draft = change(
        overview=["The proposal would replace a timber pier."],
        evidence=[excerpt],
        items=[
            {
                "line": "Councilors take up a revised Coastal Resources Management Council application for a pier.",
                "evidence": excerpt,
            }
        ],
        terms={},
        tags=[],
    )
    with pytest.raises(ValueError, match="revised notice"):
        validate_preview(draft, record, SETTINGS)
