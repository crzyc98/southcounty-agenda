import assert from 'node:assert/strict';
import test from 'node:test';
import reconcile from '../scripts/pipeline-alert.cjs';

function scenario() {
  const context = {repo: {owner: 'example', repo: 'agenda'}};
  const issues = [];
  const api = {
    create({title, body}) {
      issues.push({title, body, state: 'open', number: issues.length + 1,
        user: {login: 'github-actions[bot]'}});
    },
    update({issue_number, ...changes}) {
      Object.assign(issues[issue_number - 1], changes);
    },
  };
  const github = {rest: {issues: api}, paginate: async () => issues.filter(i => i.state === 'open')};
  let run = 0;
  function report(RESULT, COUNT, PIPELINE = 'Weekly digest', ACCURACY, FORM) {
    return reconcile({github, context, env: {PIPELINE, RESULT, COUNT, ACCURACY, FORM,
      GITHUB_SERVER_URL: 'https://github.com', GITHUB_RUN_ID: ++run}});
  }
  return {issues, report};
}

test('source issues survive failures and close only on a clean report', async () => {
  const {issues, report} = scenario();
  await report('success', '3');
  await report('success', '2');
  assert.equal(issues.length, 1);
  assert.match(issues[0].body, /runs\/2/);
  await report('failure', '0');
  await report('success', '');
  assert.equal(issues.length, 2);
  assert.match(issues[1].title, /workflow failure/);
  assert.equal(issues[0].state, 'open');
  await report('success', '1');
  assert.equal(issues[1].state, 'closed');
  assert.equal(issues[0].state, 'open');
  await report('success', '0');
  assert.equal(issues[0].state, 'closed');
});

test('only marked bot issues in the same pipeline are updated', async () => {
  const {issues, report} = scenario();
  await report('success', '1');
  issues.push({...issues[0], number: 2, user: {login: 'reader'}});
  issues.push({...issues[0], number: 3, body: 'user report'});
  issues[0].state = 'closed';
  await report('success', '2', 'Council pipeline');
  await report('success', '0');
  assert.deepEqual(issues.map(i => i.state), ['closed', 'open', 'open', 'open']);
  assert.match(issues[3].title, /Council pipeline/);
});

test('a failed accuracy check alerts on its own and clears once it works', async () => {
  const {issues, report} = scenario();
  await report('success', '1', 'Council pipeline', 'failure');
  assert.deepEqual(issues.map(i => i.title), ['Council pipeline · accuracy check', 'Council pipeline · source health']);
  await report('success', '1', 'Council pipeline', 'success');
  assert.deepEqual(issues.map(i => i.state), ['closed', 'open']);
});

test('a broken report form alerts on its own and clears once it works', async () => {
  const {issues, report} = scenario();
  await report('success', '0', 'Council pipeline', 'skipped', 'failure');
  assert.deepEqual(issues.map(i => i.title), ['Council pipeline · report form']);
  await report('failure', '', 'Council pipeline');
  assert.equal(issues[0].state, 'open');
  await report('success', '0', 'Council pipeline', 'success', 'success');
  assert.deepEqual(issues.map(i => i.state), ['closed', 'closed']);
});
