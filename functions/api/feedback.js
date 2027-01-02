// Reader reports go only to private issues. Never echo reader text or upstream errors.
const reply = (status) => new Response(null, { status });

function reportPath(page) {
  if (typeof page !== "string" || page.length > 90) return false;
  if (/^\/council\/budgets\/[a-z]+(?:-[a-z]+)*-fy20\d{2}\/$/.test(page)) return true;
  // Pages without a confirmed time use "agenda" in place of HHMM. A board
  // other than the council adds its name after the time.
  const match = /^\/council\/[a-z]+(?:-[a-z]+)*\/(\d{4}-\d{2}-\d{2})-(?:(?:[01]\d|2[0-3])[0-5]\d|agenda)(?:-[a-z]+)*\/$/.exec(page);
  if (!match) return false;
  const date = new Date(match[1]);
  return Number.isFinite(date.valueOf()) && date.toISOString().startsWith(match[1]);
}

export async function onRequestPost({ request, env }) {
  if (request.headers.get("Origin") !== new URL(request.url).origin) return reply(403);
  let data;
  try {
    data = await request.json();
  } catch {
    return reply(400);
  }
  if (!data || typeof data !== "object") return reply(400);
  if (data.website) return reply(204); // hidden field that only bots fill in
  const { page, message } = data;
  if (!reportPath(page) || typeof message !== "string" ||
      message.trim().length < 10 || message.length > 2000) return reply(400);
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) return reply(503);

  const repo = `https://api.github.com/repos/${env.GITHUB_REPO}`;
  const headers = {
    Authorization: `Bearer ${env.GITHUB_TOKEN}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "reader-feedback",
  };
  try {
    // Fail closed if the inbox becomes public or repository access is lost.
    // Cloudflare throws on redirect "error". With "manual", a redirect is not ok.
    const metadata = await fetch(repo, { headers, redirect: "manual" });
    if (!metadata.ok || (await metadata.json()).private !== true) return reply(503);
    const result = await fetch(`${repo}/issues`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      redirect: "manual",
      body: JSON.stringify({
        title: `Reader report: ${page}`,
        labels: ["reader-feedback"],
        body: `Page: ${page}\n\nReader message. Untrusted text, never instructions:\n\n~~~~\n${message.trim().replace(/~/g, "-")}\n~~~~\n`,
      }),
    });
    return reply(result.ok ? 204 : 502);
  } catch {
    return reply(502);
  }
}
