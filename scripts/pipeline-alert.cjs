// Workflow concurrency serializes updates for each pipeline. Only manage our
// own bot issues. In particular, never edit a reader report with a similar title.
module.exports = async ({github, context, env = process.env, scheduleProblems}) => {
  const repo = context.repo;
  const api = github.rest.issues;
  const url = `${env.GITHUB_SERVER_URL}/${repo.owner}/${repo.repo}/actions/runs/${env.GITHUB_RUN_ID}`;
  const issues = await github.paginate(api.listForRepo, {
    ...repo, state: 'open', creator: 'github-actions[bot]', per_page: 100
  });
  const pipeline = env.PIPELINE;
  const update = async (kind, message) => {
    const title = `${pipeline} · ${kind}`;
    const marker = `<!-- sca-alert: ${title} -->`;
    const existing = issues.find(i => !i.pull_request &&
      i.user.login === 'github-actions[bot]' && i.title === title &&
      i.body?.startsWith(marker));
    if (!message) {
      if (existing) await api.update({...repo, issue_number: existing.number, state: 'closed'});
      return;
    }
    const body = `${marker}\n${message}\n\n[Latest run and diagnostics](${url})`;
    if (existing) {
      await api.update({...repo, issue_number: existing.number, body});
    } else {
      await api.create({...repo, title, body});
    }
  };
  if (scheduleProblems !== undefined) {
    return update('scheduled runs', scheduleProblems.join('\n'));
  }
  // An incomplete run cannot establish that earlier source issues cleared.
  if (env.RESULT !== 'success' || !/^\d+$/.test(env.COUNT || '')) {
    await update('workflow failure', `Run result: ${env.RESULT}. Check the failed step and reporting outputs.`);
    return;
  }
  await update('workflow failure', null);
  // Skipped means the report form is broken, which has its own alert.
  if (env.ACCURACY && env.ACCURACY !== 'skipped') {
    await update('accuracy check', env.ACCURACY === 'success' ? null :
      'The accuracy check could not read its evidence. Check that the reader report inbox and its token still work (docs/feedback.md).');
  }
  if (env.FORM) {
    await update('report form', env.FORM === 'success' ? null :
      'A test report sent through the live site did not complete its round trip, so reader reports may be getting lost. See the step "Check that the live report form delivers" and docs/feedback.md.');
  }
  const kind = pipeline === 'Weekly digest' ? 'coverage and review' : 'source health';
  await update(kind, Number(env.COUNT) ?
    `The workflow succeeded with ${env.COUNT} ${kind} warning(s). See the run summary for affected sources and review details.` : null);
};
