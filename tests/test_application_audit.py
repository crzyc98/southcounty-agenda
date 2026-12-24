from sca.application_audit import candidates


def test_application_and_external_docket_are_distinct():
    assert list(candidates("Application No. PL-26-17 and Docket No. SB-2026-02")) == [
        ("application", "PL-26-17"),
        ("docket", "SB-2026-02"),
    ]


def test_names_addresses_and_plats_are_not_identifiers():
    for record in (
        "Old Name, 100 Post Road",
        "New Name, 100 Post Road",
        "New Name, 101 Post Road",
        "Plat 157, Lot 74",
        "RIGL 42-46-6(c)",
    ):
        assert not list(candidates(record))


def test_reused_number_or_unknown_authority_cannot_link():
    from sca.application_audit import repeated_dockets

    first = {
        "date": "2026-12-01",
        "meeting": "a",
        "label": "docket",
        "value": "SB-2026-02",
        "subject": "Company A, 208 MW",
    }
    second = {**first, "date": "2026-12-15", "meeting": "b"}
    assert repeated_dockets([second, first]) == {"SB-2026-02": [first, second]}
    for subject in (None, "Company A, 209 MW", "Company B, 208 MW"):
        assert not repeated_dockets([first, {**second, "subject": subject}])
    assert not repeated_dockets([first, first])
    assert not repeated_dockets([first, {**second, "label": "application"}])


def test_full_subject_keeps_capacity_and_excludes_next_item():
    from sca.application_audit import DOCKET

    text = "Energy Facility Siting Board Docket No. SB-2026-02, Application of A for 208 MW storage 3.f Other business"
    assert DOCKET.findall(text) == [
        ("SB-2026-02", "Application of A for 208 MW storage")
    ]
