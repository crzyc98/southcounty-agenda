"""Send a test report through the live form and confirm that it arrives.

The accuracy gate records a check only after this passes. It confirms that
a public meeting page offers the form, the deployed function accepts a report,
and the report reaches the private inbox. It then closes its own test report and
waits for it to leave the list of open reports, which the gate reads next.
Output never includes report text or links, because workflow logs are public.
"""

import os
import re
import time
import uuid
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from sca.accuracy import GitHub

ENDPOINT = "/api/feedback"
MESSAGE = "Automated delivery check. No meeting error reported. Check {}."
# The whole message must match, so a reader's report is never closed.
OURS = re.compile(
    r"Page: /council/\S+\n.*\n~~~~\n"
    + re.escape(MESSAGE).replace(r"\{\}", "[0-9a-f]{32}")
    + r"\n~~~~\s*",
    re.DOTALL,
)
PAGES = 5  # meeting pages to try before deciding that the form is missing
ATTEMPTS = 6
CLEAR_ATTEMPTS = 13  # GitHub can list a closed issue as open for a while
WAIT = 5  # seconds between looks at the inbox


def find_form(site):
    """The page value sent by the first meeting page with a working form."""
    index = site.get("/council/")
    index.raise_for_status()
    links = BeautifulSoup(index.text, "html.parser").select("a[href]")
    routes = [urljoin("/council/", a["href"]) for a in links]
    meeting = re.compile(r"/council/[a-z-]+/\d{4}-\d{2}-\d{2}-[^/]+/index\.html")
    routes = [r.removesuffix("index.html") for r in routes if meeting.fullmatch(r)]
    for route in list(dict.fromkeys(routes))[:PAGES]:
        response = site.get(route)
        response.raise_for_status()
        page = BeautifulSoup(response.text, "html.parser")
        form = page.select_one("form#report[data-page]")
        scripts = "".join(s.get_text() for s in page.select("script"))
        if (
            form
            and form["data-page"] == route
            and form.select_one("textarea[name=message]")
            and ENDPOINT in scripts
        ):
            return route
    raise RuntimeError("No meeting page offers the report form")


def close(github, issues):
    for issue in issues:
        github.close_report(issue["number"])


def wait_until_cleared(github, issues, sleep):
    numbers = {issue["number"] for issue in issues}
    for attempt in range(CLEAR_ATTEMPTS):
        if attempt:
            sleep(WAIT)
        if numbers.isdisjoint(i["number"] for i in github.inbox_issues()):
            return
    raise RuntimeError("The closed test report is still listed as open")


def check(site, github, sleep=time.sleep):
    # Clear any test an earlier run could not close. An open one holds the gate.
    stale = [i for i in github.inbox_issues() if OURS.fullmatch(i["body"] or "")]
    close(github, stale)
    page = find_form(site)
    message = MESSAGE.format(uuid.uuid4().hex)
    response = site.post(
        ENDPOINT,
        json={"page": page, "message": message, "website": ""},
        headers={"Origin": str(site.base_url).rstrip("/")},
    )
    if response.status_code != 204:
        raise RuntimeError(f"The form refused a report: HTTP {response.status_code}")
    # The function also answers 204 when it drops spam, so look for the report.
    for attempt in range(ATTEMPTS):
        if attempt:
            sleep(WAIT)
        arrived = [
            i
            for i in github.inbox_issues()
            if OURS.fullmatch(i["body"] or "") and message in i["body"]
        ]
        if arrived:
            close(github, arrived)
            if not arrived[0]["body"].startswith(f"Page: {page}\n"):
                raise RuntimeError("The report arrived with the wrong page")
            wait_until_cleared(github, stale + arrived, sleep)
            return page
    raise RuntimeError("The form accepted a report that never reached the inbox")


def main():
    github = GitHub(
        os.environ["GITHUB_REPOSITORY"],
        os.environ.get("FEEDBACK_REPO"),
        os.environ.get("FEEDBACK_GITHUB_TOKEN"),
    )
    with httpx.Client(base_url=os.environ["SITE_URL"], timeout=30) as site:
        page = check(site, github)
    print(f"The report form on {page} works. The test report arrived and was closed.")


if __name__ == "__main__":
    main()
