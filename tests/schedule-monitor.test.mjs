import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import monitor from '../scripts/schedule-monitor.cjs';

const now = Date.parse('2026-12-14T21:00Z');
const slots = monitor.due(now);
test('distinct schedules match Eastern deadlines and actual step names', () => {
  assert.equal(slots.length, 6);
  for (const slot of slots) {
    const workflow = readFileSync('.github/workflows/' + slot.file, 'utf8');
    for (const step of slot.steps) assert.ok(workflow.includes('name: ' + step));
  }
  assert.match(slots.find(s => s.label === 'Evening council').when, /12-13 19:13/);
  assert.match(
    monitor.due(Date.parse('2026-12-15T03:13Z')).find(s => s.label === 'Evening council').when,
    /12-14 19:13/
  );
  assert.match(slots.find(s => s.label === 'Saturday build').when, /12-12 08:17/);
  const morning = time => monitor.due(Date.parse(time)).find(s => s.label === 'Morning council').when;
  assert.match(morning('2026-03-08T14:12Z'), /03-07/);
  assert.match(morning('2026-03-08T14:13Z'), /03-08/);
  assert.match(morning('2026-11-01T15:13Z'), /11-01/);
});

function scenario() {
  const issues = [];
  const runs = slots.map((slot, id) => ({id, file: slot.file, event: 'schedule',
    head_branch: 'main', conclusion: 'success', display_title: `Weekly digest (${slot.mode})`, html_url: 'https://example.org/' + id,
    created_at: new Date(slot.start + 5 * 3600000).toISOString()}));
  const jobs = slots.map(slot => [{conclusion: 'success',
    steps: slot.steps.map(name => ({name, conclusion: 'success'}))}]);
  const dispatched = [];
  const actions = {createWorkflowDispatch: async data => dispatched.push([data.workflow_id, data.inputs?.mode].filter(Boolean).join(' ')), getWorkflow: async () => ({data: {created_at: '2026-12-01T00:00Z'}}),
    listWorkflowRuns: 'runs', listJobsForWorkflowRun: 'jobs'};
  const github = {rest: {actions, issues: {
    listForRepo: 'issues',
    create: data => issues.push({...data, number: 1, user: {login: 'github-actions[bot]'}}),
    update: data => Object.assign(issues[0], data)
  }}, paginate: async (method, args) => {
    if (method === 'runs') return runs.filter(r => r.file === args.workflow_id);
    if (method === 'jobs') return jobs[args.run_id];
    return issues;
  }};
  const check = (at = now) => monitor({github, now: at, context: {repo: {owner: 'a', repo: 'b'}}, core: {info() {}}});
  return {issues, runs, jobs, check, actions, dispatched};
}

test('test and publish runs cannot hide misses, skipped steps and stalled jobs are reported until recovery', async () => {
  const {issues, runs, jobs, check} = scenario();
  await check();
  assert.equal(issues.length, 0);
  const noon = slots.findIndex(s => s.label === 'Noon council');
  const refreshIdx = slots.findIndex(s => s.label === 'Weekly refresh');
  const saturday = slots.findIndex(s => s.label === 'Saturday build');
  const refresh = runs[refreshIdx].display_title;
  runs[refreshIdx].display_title = 'Weekly digest (publish_saved)';
  jobs[saturday][0].steps.at(-1).conclusion = 'skipped';
  runs[noon].conclusion = null;
  runs[noon].status = 'in_progress';
  await check();
  assert.match(issues[0].body, /Weekly refresh.*No run found/);
  assert.match(issues[0].body, /Noon council.*in_progress/);
  assert.match(issues[0].body, /Incomplete steps: Check the live site/);
  runs[refreshIdx].display_title = refresh;
  runs[noon].conclusion = 'cancelled';
  await check();
  assert.equal(issues.length, 1);
  assert.match(issues[0].body, /cancelled/);
  assert.doesNotMatch(issues[0].body, /Weekly refresh/);
  runs[noon].conclusion = jobs[saturday][0].steps.at(-1).conclusion = 'success';
  await check();
  assert.equal(issues[0].state, 'closed');
});

test('ignore pre-installation slots and preserve alerts on incomplete API reads', async () => {
  const {actions, issues, runs, check} = scenario();
  runs[2].conclusion = 'failure';
  await check();
  assert.match(issues[0].body, /failure/);
  actions.getWorkflow = async () => { throw new Error('unavailable'); };
  await assert.rejects(check(), /unavailable/);
  assert.notEqual(issues[0].state, 'closed');
  actions.getWorkflow = async () => ({data: {created_at: new Date(now)}});
  await check();
  assert.equal(issues[0].state, 'closed');
});

test('a missed council slot is started once and a late or manual run covers it', async () => {
  const {issues, runs, check, dispatched} = scenario();
  await check();
  assert.deepEqual(dispatched, []);
  const noon = slots.findIndex(s => s.label === 'Noon council');
  const [run] = runs.splice(noon, 1);
  await check();
  assert.deepEqual(dispatched, ['pilot.yml']);
  assert.match(issues[0].body, /Noon council.*No run found/);
  // The dispatched run arrives after the three-hour window.
  runs.push({...run, event: 'workflow_dispatch', created_at: new Date(now).toISOString()});
  await check();
  assert.equal(dispatched.length, 1);
  assert.equal(issues[0].state, 'closed');
  // A failure is reported without a retry.
  runs.at(-1).conclusion = 'failure';
  await check();
  assert.equal(dispatched.length, 1);
  assert.match(issues[0].body, /Noon council.*failure/);
});

test('an automatic Sunday run counts despite later runs that skipped delivery', async () => {
  const {issues, runs, jobs, check} = scenario();
  const sunday = slots.findIndex(s => s.label === 'Sunday delivery check');
  // The refresh led to delivery at 7:30, before the 8:15 schedule.
  const sent = runs.find(r => r.id === sunday);
  Object.assign(sent, {event: 'workflow_run', created_at: '2026-12-13T12:30:00Z'});
  jobs.push([{conclusion: 'skipped', steps: []}]);
  runs.unshift({...sent, id: jobs.length - 1, created_at: '2026-12-14T02:00:00Z'});
  await check();
  assert.equal(issues.length, 0);
  sent.event = 'workflow_dispatch';
  await check();
  assert.match(issues[0].body, /Sunday delivery check.*Incomplete steps/);
});

test('a missed Saturday build or refresh is started once in its own mode', async () => {
  const start = async (time, ...titles) => {
    const {runs, check, dispatched} = scenario();
    const at = Date.parse(time);
    // Council runs are covered. Only the weekly runs given here exist.
    runs.splice(0, runs.length, {id: 0, file: 'pilot.yml', event: 'schedule', head_branch: 'main',
      conclusion: 'success', created_at: new Date(at).toISOString()},
    ...titles.map(([mode, created]) => ({id: 0, file: 'weekly.yml', event: 'workflow_dispatch',
      head_branch: 'main', conclusion: 'failure', display_title: `Weekly digest (${mode})`, created_at: created})));
    await check(at);
    return dispatched;
  };
  // Saturday December 19 at 8:46, then 8:47 Eastern.
  assert.deepEqual(await start('2026-12-19T13:46Z'), []);
  assert.deepEqual(await start('2026-12-19T13:47Z'), ['weekly.yml weekly']);
  // A late Friday refresh is not the Saturday build. A failed build is not retried.
  assert.deepEqual(await start('2026-12-19T14:00Z', ['refresh', '2026-12-19T13:30Z']), ['weekly.yml weekly']);
  assert.deepEqual(await start('2026-12-19T14:00Z', ['weekly', '2026-12-19T13:30Z']), []);
  // On Sunday a missed build runs before the refresh that uses it.
  assert.deepEqual(await start('2026-12-20T13:00Z'), ['weekly.yml weekly', 'weekly.yml refresh']);
  assert.deepEqual(await start('2026-12-20T13:00Z', ['weekly', '2026-12-19T14:00Z']), ['weekly.yml refresh']);
  // By Monday the build would collect the wrong week.
  assert.deepEqual(await start('2026-12-21T13:00Z'), ['weekly.yml refresh']);
});

test('weekly run names carry the mode the job uses', () => {
  const workflow = readFileSync('.github/workflows/weekly.yml', 'utf8');
  const mode = workflow.match(/^ +MODE: \$\{\{ (.+) \}\}$/m)[1];
  assert.ok(workflow.includes('run-name: Weekly digest (${{ ' + mode + ' }})'));
});
