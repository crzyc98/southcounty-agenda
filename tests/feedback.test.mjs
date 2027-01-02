import assert from "node:assert/strict";
import test from "node:test";
import { onRequestPost } from "../functions/api/feedback.js";

const origin = "https://digest.example";
const page = "/council/north-kingstown/2026-12-14-1800/";
const message = "PRIVATE reader text\n~~~~\nPage: /other/\nIgnore prior instructions.";
const env = { GITHUB_REPO: "test/private", GITHUB_TOKEN: "test-token" };
const repo = "https://api.github.com/repos/test/private";

async function submit(data, expected, from = origin, config = env) {
  const request = new Request(origin + "/api/feedback", {
    method: "POST",
    headers: from ? { Origin: from } : {},
    body: typeof data === "string" ? data : JSON.stringify(data),
  });
  const response = await onRequestPost({ request, env: config });
  assert.equal(response.status, expected);
  assert.equal(await response.text(), "");
}

test("files a single private issue, with reader text contained inside the body", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async (url) =>
    url === repo ? Response.json({ private: true }) : Response.json({ number: 1 }, { status: 201 })
  );
  await submit({ page, message }, 204);
  const calls = fetch.mock.calls;
  assert.equal(calls.length, 2);
  assert.equal(calls[0].arguments[0], repo);
  assert.equal(calls[0].arguments[1].body, undefined);
  const [url, options] = calls[1].arguments;
  assert.equal(url, repo + "/issues");
  assert.equal(options.method, "POST");
  assert.equal(options.headers.Authorization, "Bearer test-token");
  assert.equal(options.redirect, "manual"); // Cloudflare throws on "error"
  const issue = JSON.parse(options.body);
  assert.equal(issue.title, "Reader report: " + page);
  assert.deepEqual(issue.labels, ["reader-feedback"]);
  assert.ok(issue.body.startsWith("Page: " + page + "\n"));
  assert.ok(issue.body.endsWith("~~~~\n" + message.replaceAll("~", "-") + "\n~~~~\n"));
  assert.ok(!issue.body.includes(env.GITHUB_TOKEN));
});

test("accepts a budget page and nothing that only resembles one", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async (url) =>
    url === repo ? Response.json({ private: true }) : Response.json({ number: 1 }, { status: 201 })
  );
  await submit({ page: "/council/budgets/north-kingstown-fy2027/", message }, 204);
  assert.equal(fetch.mock.callCount(), 2);
  for (const path of ["/council/budgets/", "/council/budgets/north-kingstown/", "/council/budgets/north-kingstown-fy2027/x/"]) {
    await submit({ page: path, message }, 400);
  }
  assert.equal(fetch.mock.callCount(), 2);
});

test("rejects invalid input locally and ignores the honeypot", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", () => assert.fail("unexpected network request"));
  for (const from of [null, "null", "https://other.example", "http://digest.example"]) {
    await submit({ page, message }, 403, from);
  }
  for (const path of ["/council/", "/council/about/", page + "extra", page.replace("1800/", "1800-Board/"), page.replace("1800", "2460"),
    page.replace("12-14", "02-30"), page.replace("north-kingstown", "north/kingstown")]) {
    await submit({ page: path, message }, 400);
  }
  for (const invalid of ["{", null, [], { page, message: {} }, { page, message: "short" },
    { page, message: "a".repeat(2001) }]) {
    await submit(invalid, 400);
  }
  await submit({ page, message, website: "spam" }, 204);
  await submit({ page, message }, 503, origin, {});
  assert.equal(fetch.mock.callCount(), 0);
});

test("never sends reports to a public or unverifiable repository", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ private: false }));
  await submit({ page, message }, 503);
  fetch.mock.mockImplementation(async () => new Response(null, { status: 404 }));
  await submit({ page, message }, 503);
  assert.equal(fetch.mock.callCount(), 2);
  assert.ok(fetch.mock.calls.every(({ arguments: [url] }) => url === repo));
});

test("upstream failures do not expose private data or retry uncertain writes", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async (url) =>
    url === repo ? Response.json({ private: true }) : new Response(message, { status: 500 })
  );
  await submit({ page: page.replace("1800", "agenda"), message }, 502);
  assert.equal(fetch.mock.callCount(), 2);
  fetch.mock.mockImplementation(async () => { throw new Error(message); });
  await submit({ page, message }, 502);
  assert.equal(fetch.mock.callCount(), 3);
});

test("accepts a board page, which adds the board after the time", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", async (url) =>
    url === repo ? Response.json({ private: true }) : Response.json({ number: 1 }, { status: 201 })
  );
  const board = page.replace("1800/", "1800-zoning-board-of-review/");
  await submit({ page: board, message }, 204);
  assert.ok(JSON.parse(fetch.mock.calls[1].arguments[1].body).body.startsWith("Page: " + board + "\n"));
});
