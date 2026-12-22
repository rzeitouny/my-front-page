// Small helper on Cloudflare (front-page-news). It lets My front page read a fixed
// list of public Telegram news channels at the moment the page is opened.
// It keeps nothing, needs no password, and answers for these channels only.
const CHANNELS = ["lebanondebate", "mtvlebanonews", "LBCI_NEWS", "aljadeed_news", "lebanon_24", "alarabiya"];
const PAGE = "https://rzeitouny.github.io";

export default {
  async fetch(request) {
    const name = new URL(request.url).searchParams.get("c");
    const headers = { "Access-Control-Allow-Origin": PAGE, "Vary": "Origin", "X-Content-Type-Options": "nosniff" };
    if (request.method !== "GET" || !CHANNELS.includes(name)) return new Response("Not found", { status: 404, headers });
    const answer = await fetch("https://t.me/s/" + name, { cf: { cacheTtl: 45, cacheEverything: true } });
    headers["Content-Type"] = "text/plain; charset=utf-8";
    headers["Cache-Control"] = "public, max-age=30";
    return new Response(answer.body, { status: answer.ok ? 200 : 502, headers });
  }
};
