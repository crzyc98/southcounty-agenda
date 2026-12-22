const reconcile = require('./pipeline-alert.cjs');

const hour = 3600000;
const day = 24 * hour;
const eastern = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
});

// Compare local calendar minutes. All monitored slots are after the DST transition.
function wallTime(instant) {
  const p = Object.fromEntries(eastern.formatToParts(new Date(instant)).map(x => [x.type, x.value]));
  return Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute);
}

function due(now, grace = 3 * hour) {
  const local = wallTime(now);
  const today = Math.floor(local / day) * day;
  const slots = new Map();
  function add(date, time, label, file, steps, mode) {
    const [h, m] = time.split(':').map(Number);
    const start = date + h * hour + m * 60000;
    if (start + grace <= local && !slots.has(label)) {
      slots.set(label, {label, file, steps, mode, start,
        when: new Date(date).toISOString().slice(0, 10) + ' ' + time + ' ET'});
    }
  }
  for (let date = today; date >= today - 7 * day; date -= day) {
    const weekday = new Date(date).getUTCDay();
    const council = ['Discover, extract and screen', 'Commit pipeline state'];
    add(date, '07:13', 'Morning council', 'pilot.yml', council);
    add(date, '12:13', 'Noon council', 'pilot.yml', council);
    add(date, '19:13', 'Evening council', 'pilot.yml', council);
    add(date, weekday === 6 ? '08:17' : '06:41', weekday === 6 ? 'Saturday build' : 'Weekly refresh', 'weekly.yml',
      ['Build weekly digest', 'Commit weekly data', 'Check the live site serves this build'],
      weekday === 6 ? 'weekly' : 'refresh');
    if (weekday === 0) add(date, '08:15', 'Sunday delivery check', 'sunday-digest.yml',
      ['Deliver or simulate Sunday edition', 'Verify scheduled delivery result']);
  }
  return [...slots.values()];
}

// Can this run have done the slot's work?
function covers(slot, run) {
  const created = wallTime(run.created_at);
  if (run.head_branch !== 'main') return false;
  // The Sunday refresh can lead to delivery before or after the scheduled time.
  if (slot.file === 'sunday-digest.yml') return run.event !== 'workflow_dispatch' &&
    Math.floor(created / day) === Math.floor(slot.start / day);
  if (created < slot.start) return false;
  if (slot.file === 'pilot.yml') return true;
  // The run name in weekly.yml carries the mode. Test and publish runs collect nothing.
  return run.display_title === 'Weekly digest (' + slot.mode + ')' &&
    (slot.mode !== 'weekly' || created < weekendEnd(slot));
}

// A Saturday build started on Monday would collect the wrong week.
const weekendEnd = slot => Math.floor(slot.start / day) * day + 2 * day;

// Council runs and both weekly collections are safe to repeat: saved reviews and
// summaries survive. Mail must never repeat, so this never starts an email job.
function startable(now) {
  const local = wallTime(now);
  const slots = due(now, hour / 2);
  return [
    slots.filter(s => s.file === 'pilot.yml').sort((a, b) => b.start - a.start)[0],
    slots.find(s => s.mode === 'weekly' && local < weekendEnd(s)),
    slots.find(s => s.mode === 'refresh' && Math.floor(s.start / day) === Math.floor(local / day))
  ].filter(Boolean);
}

// GitHub can start scheduled runs many hours late or not at all.
async function catchUp({github, context, core, now, installed}) {
  for (const slot of startable(now)) {
    if (slot.start < installed) continue;
    const target = {...context.repo, workflow_id: slot.file};
    const runs = await github.paginate(github.rest.actions.listWorkflowRuns, {
      ...target, branch: 'main', created: '>=' + new Date(now - 2 * day).toISOString(), per_page: 100
    });
    // A failed run is reported, never retried here.
    if (runs.some(r => covers(slot, r))) continue;
    await github.rest.actions.createWorkflowDispatch({
      ...target, ref: 'main', ...(slot.mode && {inputs: {mode: slot.mode}})
    });
    core.info('Started ' + slot.label + ' (' + slot.when + ') because no run had appeared');
  }
}

async function monitor({github, context, core, now = Date.now()}) {
  const api = github.rest.actions;
  // Do not report missed runs from before this workflow was installed.
  const {data} = await api.getWorkflow({...context.repo, workflow_id: 'schedule-monitor.yml'});
  const installed = wallTime(data.created_at);
  const history = new Map();
  const problems = [];
  for (const slot of due(now)) {
    if (slot.start < installed) continue;
    if (!history.has(slot.file)) {
      history.set(slot.file, await github.paginate(api.listWorkflowRuns, {
        ...context.repo, workflow_id: slot.file, branch: 'main',
        created: '>=' + new Date(now - 9 * day).toISOString(), per_page: 100
      }));
    }
    const runs = history.get(slot.file).filter(r => covers(slot, r));
    let run = runs[0];
    let reason = 'No run found';
    if (run) reason = run.conclusion || run.status;
    // A successful run can still have skipped the work, so check each one.
    for (const candidate of runs.filter(r => r.conclusion === 'success')) {
      run = candidate;
      const jobs = await github.paginate(api.listJobsForWorkflowRun, {
        ...context.repo, run_id: run.id, filter: 'latest', per_page: 100
      });
      const missing = slot.steps.filter(name => !jobs.some(job =>
        job.conclusion === 'success' && job.steps?.some(s => s.name === name && s.conclusion === 'success')));
      reason = missing.length ? 'Incomplete steps: ' + missing.join(', ') : null;
      if (!reason) break;
    }
    const line = slot.label + ' (' + slot.when + ')';
    core.info(line + ' — ' + (reason || 'completed'));
    if (reason) problems.push('- ' + line + ' — ' + reason + (run ? ' [Run](' + run.html_url + ')' : ''));
  }
  // Reconcile only after every API read succeeds. Never clear an alert on partial history.
  await reconcile({github, context, env: {...process.env, PIPELINE: 'Pipeline monitor'}, scheduleProblems: problems});
  await catchUp({github, context, core, now, installed});
}
module.exports = Object.assign(monitor, {due});
