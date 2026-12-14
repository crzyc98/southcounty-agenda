from sca import daily, panel


def ballots(doc, scores=(9, 8, 7)):
    return {
        model: {
            "token": panel.token(panel.subject(doc)),
            "scores": [min(2, max(0, total - 2 * i)) for i in range(5)],
            "violations": [],
            "notes": [],
        }
        for model, total in zip(panel.MODELS, scores, strict=True)
    }


def approve(root, prefix, minutes, now):
    docs = daily.load(root / "state.json", {})["documents"]
    doc = next(d for d in docs.values() if d["sha256"].startswith(prefix))
    return daily.review(root, prefix, minutes, [], now, ballots=ballots(doc))


def evidence(root, doc):
    doc.setdefault("drafter", "fixture-author")
    entry = panel.subject(doc)
    votes = ballots(doc)
    totals, failures = panel.evaluate(entry, votes)
    reviews = daily.load(root / "reviews.json", [])
    reviews.append(dict(entry, panel=votes, totals=totals, violations=failures))
    daily.save(root / "reviews.json", reviews)
