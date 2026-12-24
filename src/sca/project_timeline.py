"""Render one private, source-linked state docket example under the ignored archive."""

from datetime import date
from urllib.parse import urlsplit

from jinja2 import Environment

from sca.application_audit import audit
from sca.backfill import ROOT
from sca.developments import normalize_id
from sca.recaps import ACTION_LABELS
from sca.subscription_preview import timeline_catalog
from sca.topics import LABELS

DOCKET = "SB-2026-02"
SUBJECT = (
    "Application of Quonset Development Corporation and GDQ ESS, LLC for a License "
    "to Construct a 208 MW Battery Energy Storage Facility in the Quonset Business Park"
)
TEMPLATE = Environment(autoescape=True).from_string("""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Quonset battery storage proposal · Private timeline</title>
<style>
body{max-width:43rem;margin:6vh auto;padding:1rem;background:#faf9f4;color:#173339;font:1rem/1.6 system-ui}
h1{font:normal clamp(2rem,6vw,3.4rem) Georgia}a,small{color:#126557}
article{border-left:3px solid #126557;padding:1rem 1.5rem;margin:1rem 0;background:white}
textarea,button{font:inherit;padding:.6rem;box-sizing:border-box}textarea{width:100%}button{cursor:pointer}
</style>
<small>PRIVATE PREVIEW · NORTH KINGSTOWN PLANNING COMMISSION</small>
{% if rows %}
<h1>Quonset battery storage proposal</h1>
<p>Energy Facility Siting Board · {{ docket }}</p>
<p>{{ rows[0].subject }}</p>
<h2>Agenda history</h2>
{% for row in rows %}
<article><strong>{{ row.date }}</strong>
<p>Scheduled business · The commission listed the proposal on its agenda.</p>
<a href="{{ row.url }}#page={{ row.page }}">Official agenda · Page {{ row.page }}</a>
<small>Saved version {{ row.version }}</small>
{% if row.outcome %}<p>Verified commission action · {{ row.outcome.label }} · <a href="{{ row.outcome.url }}">Minutes for {{ row.date }}</a></p>
{% else %}<p>No verified minutes for this entry.</p>{% endif %}</article>
{% endfor %}
{% if not rows|selectattr('outcome')|list %}<p>Discussion, votes and the outcome remain unknown.</p>{% endif %}
<p>Coverage is limited to matching agendas. A commission action does not establish a state license decision.</p>
<h2>Follow updates</h2>
<p>Test reader · Topics are simulated. Preferences stay on this device unless you export them. No email is sent.</p>
<form id="prefs">
{% for group,title in [('project','Project'),('town','Town'),('topic','Topics')] %}
<fieldset><legend>{{ title }}</legend>
{% for choice in choices if choice[0]==group %}
<label style="display:block;padding:.5rem"><input type="checkbox" value='{{ choice|tojson }}'> {{ labels.get(choice[-1],choice[-1]) }}</label>
{% endfor %}</fieldset>
{% endfor %}
<button>Save preferences</button>
<button type="button" id="export">Export saved preferences</button>
<button type="button" id="stop">Unsubscribe</button>
<button type="button" id="delete">Delete test data</button>
<p role="status" id="status"></p></form>
<h2>Feedback</h2>
<p>Private test. Requests stay in this browser. No email will be sent. Leave out personal information.</p>
<form id="report" data-page="/projects/north-kingstown/{{ docket }}/">
<label for="message">Report a mistake</label>
<textarea id="message" name="message" required minlength="10" maxlength="2000" rows="3"></textarea>
<input hidden name="website" autocomplete="off">
<button>Save report locally</button>

<button type="button" id="clear">Delete local requests</button>
<p role="status" id="sent"></p></form>
<script>
const form=document.getElementById("report"), note=document.getElementById("sent");
const key="sca-feedback:"+form.dataset.page;
function save(kind,message){
 try {
 const payload={page:form.dataset.page,message,website:form.elements.website.value};
 localStorage.setItem(key+kind,JSON.stringify(payload));
 note.textContent=kind==="follow"?"Follow request saved locally.":"Report saved locally.";
 } catch { note.textContent="Browser storage unavailable. Nothing saved."; }
}
form.onsubmit=e=>{e.preventDefault(); const msg=form.elements.message.value.trim();
 if(msg.length<10){note.textContent="Please give at least 10 characters.";return;}
 save("correction",msg);};
const prefs=document.getElementById("prefs"), statusLine=document.getElementById("status");
const storageKey="sca-test-1:"+form.dataset.page;
const boxes=[...prefs.querySelectorAll("input")];
function restore(){
 const saved=JSON.parse(localStorage.getItem(storageKey)||"null");
 boxes.forEach(box=>box.checked=!!saved?.choices.some(c=>JSON.stringify(c)===JSON.stringify(JSON.parse(box.value))));
}
function safely(fn){try{fn()}catch{statusLine.textContent="Local preferences unavailable."}}
safely(restore);
prefs.onsubmit=e=>{
 e.preventDefault();
 safely(()=>{
 const choices=boxes.filter(box=>box.checked).map(box=>JSON.parse(box.value));
 localStorage.setItem(storageKey,JSON.stringify({reader:"test-1",choices}));
 statusLine.textContent=choices.length+" saved. No email sent.";
 });
};
document.getElementById("export").onclick=()=>safely(()=>{
 const data=localStorage.getItem(storageKey);
 if(!data){statusLine.textContent="Save preferences first.";return;}
 const a=document.createElement("a");
 a.href=URL.createObjectURL(new Blob([data],{type:"application/json"}));
 a.download="test-1.json"; a.click(); setTimeout(()=>URL.revokeObjectURL(a.href),1000);
});
function stop(remove){
 localStorage.removeItem(storageKey);
 localStorage.removeItem(key+"follow");
 if(remove){localStorage.removeItem(key+"correction");form.reset();note.textContent="";}
 restore();
 statusLine.textContent=remove?"Local test data deleted. Exported files are separate.":"Unsubscribed.";
}
document.getElementById("stop").onclick=()=>safely(()=>stop(false));
document.getElementById("delete").onclick=()=>safely(()=>stop(true));

document.getElementById("clear").onclick=()=>{localStorage.removeItem(key+"follow");localStorage.removeItem(key+"correction");form.reset();note.textContent="Local requests deleted.";};
</script>
{% else %}<h1>Timeline unavailable</h1><p>Insufficient matching records in the current archive.</p>{% endif %}
</html>""")


def outcome(row, verified):
    """Only accept upstream verified, docket-specific final minutes for this revision."""
    if not row.get("sha256") or not row.get("meeting"):
        return None
    record = verified.get((row["meeting"], row["sha256"]), {})
    url = record.get("minutes_url", "")
    if (
        record.get("status") != "verified"
        or record.get("draft_minutes") is not False
        or record.get("date") != row["date"]
        or record.get("body") != "North Kingstown Planning Commission"
        or record.get("docket") != DOCKET
        or record.get("action") not in ACTION_LABELS
        or urlsplit(url).scheme != "https"
        or urlsplit(url).hostname
        not in {"www.northkingstownri.gov", "opengov.sos.ri.gov"}
    ):
        return None
    return {"label": ACTION_LABELS[record["action"]], "url": url}


def render(report, *, verified=None):
    rows = report["repeated_state_dockets"].get(DOCKET, [])
    rows = sorted(rows, key=lambda r: r["date"])
    if (
        len({r["date"] for r in rows}) != len(rows)
        or len(rows) < 2
        or any(
            normalize_id(r.get("value", DOCKET)) != DOCKET
            or date.fromisoformat(r["date"]).isoformat() != r["date"]
            or r["subject"] != SUBJECT
            or not r["page"]
            or not r["url"].startswith("https://www.northkingstownri.gov/AgendaCenter/")
            for r in rows
        )
    ):
        rows = []
    rows = [{**row, "outcome": outcome(row, verified or {})} for row in rows]
    return TEMPLATE.render(
        rows=rows,
        docket=DOCKET,
        choices=sorted(timeline_catalog(DOCKET).allowed) if rows else [],
        labels=LABELS,
    )


if __name__ == "__main__":
    target = ROOT / "quonset.html"
    target.write_text(render(audit()))
    print(target)
