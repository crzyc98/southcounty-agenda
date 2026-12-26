#!/usr/bin/env bash
# Only called on main after the workflow has selected its generated files.
set -euo pipefail
title=${1:?Missing PR title}
if git diff --cached --quiet; then
  echo "No generated changes."
  exit 0
fi
test "$GITHUB_REF" = refs/heads/main
test "$(git rev-parse HEAD)" = "$GITHUB_SHA"
branch="automation/${GITHUB_RUN_ID}-${GITHUB_RUN_ATTEMPT}"
repo="repos/$GITHUB_REPOSITORY"
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
# The branch is merged and deleted before a pull request run can load, so GitHub
# would record a failed run with no jobs. The calling workflow tests instead.
git commit -m "$title" -m "[skip ci]"
sha=$(git rev-parse HEAD)
git push origin "HEAD:refs/heads/$branch"
run="$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID"
number=$(gh api "$repo/pulls" -f base=main -f head="$branch" -f title="$title" \
  -f body="Generated files from [workflow run]($run)." --jq .number)
echo "Generated data PR #$number" | tee -a "$GITHUB_STEP_SUMMARY"
# Pin the exact generated commit. Never approve a review or bypass a rule.
result=$(gh api --method PUT "$repo/pulls/$number/merge" -f sha="$sha" \
  -f merge_method=squash -f commit_title="$title (#$number)" \
  -f commit_message="Generated files from $run" --jq .merged)
if [[ "$result" != true ]]; then
  echo "::error::PR #$number did not merge. Check the branch rules before publishing."
  exit 1
fi
# Automatic branch deletion may already have removed it.
git push --force-with-lease="refs/heads/$branch:$sha" origin ":refs/heads/$branch" || echo "::warning::Could not remove $branch"
