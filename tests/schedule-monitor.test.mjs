import assert from 'node:assert/strict';
import test from 'node:test';
import {readFileSync} from 'node:fs';
import monitor from '../scripts/schedule-monitor.cjs';

const now = Date.parse('2026-12-14T21:00Z');
const slots = monitor.due(now);
test('distinct schedules match Eastern deadlines and actual step names', () => {
  assert.equal(slots.length, 5);
  for (const slot of slots) {
    const workflow = readFileSync('.github/workflows/' + slot.file, 'utf8');
    for (const step of slot.steps) assert.ok(workflow.includes('name: ' + step));
  }
  assert.match(slots.find(s => s.label === 'Saturday build').when, /12-12 08:17/);
  const morning = time => monitor.due(Date.parse(time)).find(s => s.label === 'Morning council').when;
  assert.match(morning('2026-03-08T14:12Z'), /03-07/);
  assert.match(morning('2026-03-08T14:13Z'), /03-08/);
  assert.match(morning('2026-11-01T15:13Z'), /11-01/);
});

function scenario() {
  const issues = [];
  const runs = slots.map((slot, id) => ({id, file: slot.file, event: 'schedule',
    head_branch: 'main', conclusion: 'success', html_url: 'https://example.org/' + id,
    created_at: new Date(slot.start + 5 * 3600000).toISOString()}));
  const jobs = slots.map(slot => [{conclusion: 'success',
    steps: slot.steps.map(name => ({name, conclusion: 'success'}))}]);
  const actions = {getWorkflow: async () => ({data: {created_at: '2026-12-01T00:00Z'}}),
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
  const check = () => monitor({github, now, context: {repo: {owner: 'a', repo: 'b'}}, core: {info() {}}});
  return {issues, runs, jobs, check, actions};
}

test('manual runs cannot hide misses, skipped steps and stalled jobs are reported until recovery', async () => {
  const {issues, runs, jobs, check} = scenario();
  await check();
  assert.equal(issues.length, 0);
  runs[0].event = 'workflow_dispatch';
  jobs[2][0].steps.at(-1).conclusion = 'skipped';
  runs[1].conclusion = null;
  runs[1].status = 'in_progress';
  await check();
  assert.match(issues[0].body, /Morning council.*No scheduled run/);
  assert.match(issues[0].body, /Noon council.*in_progress/);
  assert.match(issues[0].body, /Incomplete steps: Check the live site/);
  runs[0].event = 'schedule';
  runs[1].conclusion = 'cancelled';
  await check();
  assert.equal(issues.length, 1);
  assert.match(issues[0].body, /cancelled/);
  assert.doesNotMatch(issues[0].body, /Morning council/);
  runs[1].conclusion = jobs[2][0].steps.at(-1).conclusion = 'success';
  await check();
  assert.equal(issues[0].state, 'closed');
});

test('ignore pre-installation slots and preserve alerts on incomplete API reads', async () => {
  const {actions, issues, runs, check} = scenario();
  runs[0].conclusion = 'failure';
  await check();
  assert.match(issues[0].body, /failure/);
  actions.getWorkflow = async () => { throw new Error('unavailable'); };
  await assert.rejects(check(), /unavailable/);
  assert.notEqual(issues[0].state, 'closed');
  actions.getWorkflow = async () => ({data: {created_at: new Date(now)}});
  await check();
  assert.equal(issues[0].state, 'closed');
});
