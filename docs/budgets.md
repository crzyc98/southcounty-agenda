# Town budget pages

The owner allowed budget pages on January 1, 2027. `content.budgets` in `config/pilot.yaml` turns them all on or off.

- `/council/budgets/` lists dated budget versions from `pilot/budgets.json`. Proposals and adopted budgets stay separate, and missing versions and towns are named.
- `/council/budgets/<slug>/` explains one town's budget, from `pilot/budget-guides.json`. The town's council page links to it.

Nothing waits for a budget page. A town without one is listed as not covered.

## What a page may say

- Take figures only from the town's budget books. Take the vote, dates and later changes only from minutes or the town overviews that [recaps](recaps.md) allows. Link every source.
- Never mix a proposed figure with an adopted one. If sources disagree, say so on the page and give both figures.
- Use flat wording. Don't praise, criticize or predict, and name no private residents.
- Store only figures copied from a document. `sca.budget_guides` computes changes, shares and sums, and refuses figures that don't add up.

## Adding or changing a page

1. Fetch the documents with `sca.pilot_http.Fetcher`. Keep them outside the checkout.
2. Add both versions to `pilot/budgets.json`, each with its date and source link. Write the page in `pilot/budget-guides.json`, following the existing entry. Set `drafter` to your exact model ID and `checked` to the day you read the sources.
3. Print the numbered claims with `uv run python -m sca.budget_guides packet <slug>`.
4. Give the claims and the source documents to an independent reviewer, a different model from the drafter. It must check every claim against the documents and recompute the arithmetic. It returns this JSON, which stays outside the checkout:

   ```json
   {
     "sha256": "<from the packet>",
     "reviewer": "<exact model ID> (automated)",
     "date": "YYYY-MM-DD",
     "claims": [{"id": 1, "supported": true}],
     "problems": []
   }
   ```

5. Fix anything it does not support and start again from step 3. Never change a verdict. When every claim is confirmed, run `uv run python -m sca.budget_guides accept <slug> --review <file>`.

The review covers that exact content. Any later edit, even to one word, hides the page until a new review is accepted. Merging a change to `pilot/budget-guides.json` deploys the site at once.

## Correcting a page

Have an independent reviewer check the report against the page's sources. If it confirms an error, fix the entry, add `{"date": "YYYY-MM-DD", "text": "..."}` to `corrections` describing what changed without any reader text, and repeat the review. If the fix can't be reviewed within 48 hours, delete the entry's `review` and merge that, which takes the page down.

## When a new budget appears

Add the proposal and the adopted budget as new versions, and a new page with its own slug. Keep the old page: its dates and labels name the budget year, so it stays accurate.
