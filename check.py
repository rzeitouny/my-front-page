"""Tests the published page the way a reader would meet it. Only reports; changes nothing."""
import concurrent.futures as cf, html, json, re, time, urllib.error, urllib.request
from pathlib import Path
import collect as k

SITE = "https://rzeitouny.github.io/my-front-page/"
page = k.fetch(f"{SITE}?{int(time.time())}").decode()
stamp = int(re.search(r'data-stamp="(\d+)"', page)[1])
print(f"AGE {round((time.time() - stamp) / 60)} minutes since the last update")
links, titles, pics = [], [], []
for sec in re.findall(r'<section id="(\w+)".*?</section>', page, re.S):
    body = re.search(rf'<section id="{sec}".*?</section>', page, re.S)[0]
    main = body.split("</div></div></div>")[-1] if 'class="now"' in body else body
    items = re.findall(r'<a href="([^"]+)"><span><h3>(.*?)</h3>', main)
    ages = sorted(round((time.time() - int(t)) / 3600, 1) for t in re.findall(r'data-t="(\d+)"', main))
    news = re.findall(r'<li><a href="([^"]+)">.*?class="t" title="([^"]*)"', body)
    p = re.findall(r'class="pic" src="([^"]+)"', main)
    print(f"SECTION {sec}: {len(items)} stories, {len(p)} photos, hours old {ages}" + (f", latest box {len(news)} lines" if news else ""))
    links += [(sec, html.unescape(u), html.unescape(t)) for u, t in items]
    pics += [html.unescape(u) for u in p]
for a in range(len(links)):
    for b in range(a):
        if k.same(k.words(links[a][2]), k.words(links[b][2])):
            print("REPEAT", links[a][0], links[a][2], "||", links[b][0], links[b][2])


def status(x):
    try:
        with urllib.request.urlopen(urllib.request.Request(k.ascii_url(x[1]), headers={"User-Agent": k.UA}), timeout=20) as r:
            return r.status, x
    except urllib.error.HTTPError as e:
        return e.code, x
    except Exception as e:
        return type(e).__name__, x


with cf.ThreadPoolExecutor(8) as ex:
    res = list(ex.map(status, links))
    wide = list(ex.map(k.width, pics))
print("LINKS", {str(c): sum(1 for s, _ in res if s == c) for c in {s for s, _ in res}})
for s, x in res:
    if s not in (200, 401, 402, 403, 429):  # these only mean the site turns programs away
        print("BAD LINK", s, x)
print("PHOTOS", len(wide), "smallest", min(wide, default=0), "unreadable", wide.count(0))
conf = json.loads((Path(__file__).parent / "sources.json").read_text("utf-8"))
for s in conf["sections"]:
    for x in s["sources"]:
        if x.get("channel"):
            c = x["feeds"][0].rsplit("/", 1)[-1]
            try:
                t = [k.when(d) for d in re.findall(r'datetime="([^"]+)"', k.fetch(conf["helper"] + "?c=" + c).decode())]
                print(f"HELPER {c}: works, newest post {round((time.time() - max(t)) / 60)} minutes ago")
            except Exception as e:
                print(f"HELPER {c}: PROBLEM {type(e).__name__} {e}")
print("SOURCES NOT ANSWERING", [html.unescape(re.sub("<[^>]+>", "", x)) for x in re.findall(r"<li>(<bdi>.*?)</li>", page) if "not answering" in x])
