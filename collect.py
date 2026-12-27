"""Collects headlines, picks the ones that matter and writes the page.

Runs on GitHub about every 20 to 25 minutes. Uses only what comes with Python, so there is
nothing to update. To add or remove a news source, edit sources.json.
"""
import concurrent.futures as cf, email.utils, gzip, html, json, math, os, re, struct, sys, time
import urllib.parse, urllib.request, urllib.robotparser
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent
OUT = Path(os.environ.get("OUT_DIR", ROOT / "site"))
SITE_URL = os.environ.get("SITE_URL", "").rstrip("/")
NOW = time.time()
UA = "Mozilla/5.0 (compatible; my-front-page/1.0; personal news reader; +https://github.com/rzeitouny/my-front-page)"

# Left out: sport, celebrity, lifestyle, quizzes, live TV and routine notices.
SKIP_URL = re.compile(r"/(sports?|football|soccer|cricket|tennis|entertainment|celebrit\w*|lifestyle|life-?style|style|fashion|beauty|food|recipes?|travel|horoscopes?|games?|puzzles?|tv-and-radio|tv-radio|music|film|movies?|culture|archaeology|arts?|obituar\w*|podcasts?|audio|gallery|galleries|picture-show|weather|shopping|deals|variety|odd-news)(/|$)", re.I)
SKIP_EN = re.compile(r"\b(horoscope|quiz|crossword|wordle|recipe|red carpet|box office|premier league|world cup|nfl|nba|mlb|nhl|celebrity|reality tv|love island|strictly|bake off|transfer news|gift guide|best deals|full transcript|in pictures|the papers|photos? of the|week in pictures|lottery|evening news$|your pictures|oscars?|hollywood|grammys?|raves?|actor|actress|singer|movie star)\b", re.I)
SKIP_AR = re.compile(r"(أبراج|الأبراج|برجك|فنان|الفنانة|مسلسل|ملكة جمال|كأس العالم|الدوري|مباراة|كرة القدم|كرة السلة|وصفة|إطلالة|طقس|بث مباشر|مواكبة مباشرة|نشرة الأخبار|نشرة الاخبار|النشرة المسائية|مقدمة النشرة|مقدمات نشرات|أسعار المحروقات|تدابير سير|حركة المرور|لوتو|يانصيب|عناوين الصحف|أسرار الصحف)")
WEIGHTY = re.compile(r"\b(war|ceasefire|truce|strikes?|missiles?|nuclear|sanctions?|election|parliament|congress|senate|supreme court|president|prime minister|government|budget|economy|inflation|interest rates?|bank of england|nhs|killed|dead|deaths|invasion|treaty|summit|protests?|resigns?|indicted|charged|verdict|ruling|emergency|earthquake|hurricane|flood|attack|troops|army|police|court|bill|tax|energy|strike)\b", re.I)
WEIGHTY_AR = re.compile(r"(الحوثي|البرلمان|وزير|محكمة|هدنة|نفط|انفجار|زلزال|مقتل|قصف|اتفاق|قمة|رئيس|الرئيس|حكومة|الحكومة|مجلس النواب|مجلس الوزراء|الجيش|غارة|غارات|إسرائيل|حزب الله|اليونيفيل|وقف إطلاق النار|انسحاب|المرفأ|القرار الاتهامي|القضاء|المجلس العدلي|موازنة|مصرف لبنان|المصارف|الودائع|انتخابات|صندوق النقد|سلاح|قتيل|شهيد|جرحى|توقيف|عقوبات|الجنوب)")
EXCL = re.compile(r"^\W*(exclusive|خاص|حصري)\b|\bexclusive:|معلومات ?[\"“«]?(mtv|النهار|lbci|الجديد)|\bخاص (موقع )?[\"“«]?(mtv|النهار|lbci|الجديد|الأخبار|نداء الوطن)", re.I)
OPINION = re.compile(r"/(opinions?|commentisfree|voices|columnists?|رأي|آراء|كتاب-النهار)(/|$)", re.I)
LIVE = re.compile(r"^\W*live\b|\blive( updates?| blog)?:|^[^:]{0,30}\blatest:|\bas it happened\b|\bnews bulletin\b|^\W*(مباشر|تغطية مباشرة)", re.I)
LIVE_URL = re.compile(r"/(live|live-?blogs?|live-news|live-updates)(/|$)|[/-]live-(updates|blog)", re.I)
ALIKE_ENOUGH = 0.3  # tried on the stories of 23 and 24 December 2026
STOP = set("the a an of to in on for and or as at by with from is are was were be been has have had it its his her their he she they after before over into amid says say said will would could may new more than up out about who what why how not no but against us uk".split())
STOP |= set("في من على إلى الى عن مع بعد قبل هل ما ماذا هذا هذه ذلك التي الذي أن ان إن لا لم لن قد كل بين حتى أو ثم عند خلال اليوم غدا أمس بالفيديو".split())


BLANK = re.compile(r"default-document-picture|placeholder|no-?image|default[-_]?(share|image|og)", re.I)


def fetch(url, limit=6_000_000, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/rss+xml,application/xml,text/xml,text/html;q=0.8,*/*;q=0.5", "Accept-Language": "en,ar;q=0.9"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit)
    return gzip.decompress(data) if data[:2] == b"\x1f\x8b" else data


def local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def clean(s):
    s = html.unescape(html.unescape(s or ""))
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", re.sub(r"[\u200b-\u200f\u202a-\u202e\ufeff]", "", s)).strip()


def when(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return email.utils.parsedate_to_datetime(s).timestamp()
    except Exception:
        pass
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
    except Exception:
        return None


def web(u, base=""):
    u = urllib.parse.urljoin(base, html.unescape((u or "").strip()))
    return u if re.match(r"https?://[^/\s]+", u) else ""


def shorten(s, title, n=300):
    """The site's own description, cut at the end of a sentence."""
    s = re.sub(r"\s*(Continue reading\.*|Read more\.*|The post .* appeared first on .*|\[(…|\.\.\.|&#8230;)\])\s*$", "", clean(s), flags=re.I)
    if len(s) < 40 or norm(s) == norm(title):
        return ""
    if len(s) <= n:
        return s
    cut = s[:n]
    end = max(cut.rfind(c) for c in (". ", "! ", "? ", "؟ ", "。"))
    return cut[: end + 1] if end > 90 else cut.rsplit(" ", 1)[0].rstrip(",;:،؛ ") + "…"


def norm(s):
    s = s.lower()
    s = re.sub(r"[\u064b-\u0652\u0640]", "", s)
    s = re.sub("[أإآ]", "ا", s).replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"[^\w\s]", " ", s)


STOP_N = {norm(w).strip() for w in STOP}


ALIKE = {"mudslide": "landslide", "dead": "kill", "death": "kill", "die": "kill", "di": "kill", "killed": "kill"}


def words(title):
    out = set()
    for w in norm(title).split():
        if w in STOP_N or len(w) < 3 and not w.isdigit():
            continue
        if re.match(r"[\u0600-\u06ff]", w):
            w = re.sub(r"^(وال|بال|كال|فال|لل|ال)(?=.{3})", "", w)
        else:
            w = re.sub(r"(?<=.{3})(ing|ed|es|s)$", "", w)
        out.add(ALIKE.get(w, w))
    return out


def read_feed(url, depth=0):
    """Reads RSS, Atom, news sitemaps and sitemap indexes."""
    root = ET.fromstring(fetch(url).lstrip())
    kind = local(root.tag)
    if kind == "sitemapindex":
        if depth > 1:
            return []
        maps = []
        for sm in root:
            d = {local(c.tag): (c.text or "").strip() for c in sm}
            if web(d.get("loc")):
                maps.append((("news" in d["loc"].lower()), when(d.get("lastmod")) or 0, d["loc"]))
        maps.sort(reverse=True)
        items = []
        for _, _, loc in maps[:2]:
            try:
                items += read_feed(loc, depth + 1)
            except Exception as e:
                print("   ", loc, "->", e)
            if items:
                break
        return items
    items = []
    nodes = [n for n in root.iter() if local(n.tag) in (("url",) if kind == "urlset" else ("item", "entry"))]
    for n in nodes[:1500 if kind == "urlset" else 80]:
        it = {"title": "", "link": "", "desc": "", "img": "", "time": None}
        best = 0
        for c in n.iter():
            t, x = local(c.tag), (c.text or "").strip()
            parent_image = "image" in c.tag and "sitemap" in c.tag
            if t == "title" and x and not it["title"] and not parent_image:
                it["title"] = re.sub(r"^(بالفيديو|بالصور|فيديو)\s*[-:.]+\s*", "", clean(x))
            elif t == "link" and not it["link"]:
                it["link"] = web(x or (c.get("href") if c.get("rel", "alternate") == "alternate" else ""), url)
            elif t == "loc" and parent_image:
                it["img"] = it["img"] or web(x)
            elif t == "loc" and not it["link"]:
                it["link"] = web(x, url)
            elif t in ("description", "summary", "encoded", "content") and x and (not it["desc"] or t in ("description", "summary")) and not c.get("url"):
                it["desc"] = x
                m = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)', html.unescape(x))
                if m and not it["img"]:
                    it["img"] = web(m[1])
            elif t in ("pubdate", "published", "updated", "date", "publication_date", "lastmod") and x and (it["time"] is None or t in ("pubdate", "published", "publication_date")):
                it["time"] = when(x) or it["time"]
            elif t == "image" and x.startswith("http"):
                it["img"] = web(x)
            if t in ("thumbnail", "content", "enclosure") and c.get("url"):
                typ, w = c.get("type", "") + c.get("medium", ""), int(re.sub(r"\D", "", c.get("width") or "") or 1)
                if (t == "thumbnail" or "image" in typ or re.search(r"\.(jpe?g|png|webp)", c.get("url"), re.I)) and w > best:
                    # A picture around 460 wide is plenty for a phone.
                    if best == 0 or w <= 700:
                        it["img"], best = web(c.get("url")), w
        if BLANK.search(it["img"]):
            it["img"] = ""
        it["title"] = re.sub(r"\s+\|\s+[^|]{3,25}$", "", it["title"])
        if it["link"] and (it["title"] or kind == "urlset"):
            items.append(it)
    return items


AVATARS = {}


def tidy(t):
    """Turns a channel post into one plain headline."""
    t = re.sub(r"<i class=.emoji.*?</i>", " ", t, flags=re.S)
    t = re.sub(r"<a\b[^>]*>\s*#(.*?)</a>", r" #\1 ", t, flags=re.S)
    t = re.sub(r"<a\b[^>]*>\s*(?:https?:|@|x\.com|t\.co).*?</a>", " ", t, flags=re.S)
    lines = [clean(x) for x in re.split(r"<br\s*/?>", t)]
    t = next((x for x in lines if len(x) >= 25), " ".join(lines))
    t = re.sub(r"#(LBCINews|LBCI_News|lebanon24|aljadeed\w*|mtv\w*|news)(https?)?", " ", t, flags=re.I).replace("#", "")
    t = re.sub(r"\S*://\S+|[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0f]|\bvia\b|(January|February|March|April|May|June|July|August|September|October|November|December) \d+, \d{4}", " ", t)
    t = re.sub(r"\s+", " ", t).replace("_", " ").strip(" |-:")
    t = re.sub(r"\s*(الجديد )?أخبار الجديد( لبنان)?$|(?<=لبنان) لبنان$", "", t)
    if t.count('"') == 1:
        t = t.replace('"', "").strip()
    return t if len(t) <= 150 else t[:150].rsplit(" ", 1)[0] + "…"


def read_channel(url, name, prev):
    """Reads the public web page of a Telegram channel, and keeps what it said earlier today."""
    items, page = {i["link"]: {**i, "title": tidy(i["title"])} for i in prev if i["time"] and NOW - i["time"] < 14 * 3600}, url
    for _ in range(3):
        doc = fetch(page).decode("utf-8", "replace")
        m = re.search(r'tgme_page_photo_image[^>]*>\s*<img src="(https://[^"]+)"', doc)
        if m:
            AVATARS[name] = m[1]
        ids = []
        for block in doc.split('<div class="tgme_widget_message_wrap')[1:]:
            post = re.search(r'data-post="([^"]+)/(\d+)"', block)
            text = re.search(r'<div class="tgme_widget_message_text[^>]*>(.*?)</div>', block, re.S)
            stamp = re.findall(r'<time[^>]*datetime="([^"]+)"', block)
            if not post:
                continue
            ids.append(int(post[2]))
            if not text or not stamp:
                continue
            links = [html.unescape(u) for u in re.findall(r'href="(https?://[^"]+)"', text[1])]
            links = [u for u in links if not re.match(r"https?://(t\.me|telegram\.me|chat\.whatsapp|whatsapp)", u)]
            best = next((u for u in links if "x.com/" not in u and "twitter.com/" not in u), links[0] if links else f"https://t.me/{post[1]}/{post[2]}")
            t = tidy(text[1])
            if t:
                items[best] = {"title": t, "link": best, "desc": "", "img": "", "time": when(stamp[-1])}
        if not ids or min(ids) < 2:
            break
        page = f"{url}?before={min(ids)}"
    return sorted(items.values(), key=lambda i: -(i["time"] or 0))


def collect(sec, src, prev=()):
    err = "no stories found"
    for url in src["feeds"]:
        try:
            if not allowed(url):
                err = "the site asks programs not to read this address"
                continue
            got = read_channel(url, src["name"], prev) if src.get("channel") else read_feed(url)
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            continue
        if src.get("titles_from_page"):  # this site lists only addresses, so ask each new article for its title
            known = {i["link"]: i for i in prev}
            got = [g for g in got if re.search(src.get("only", "."), urllib.parse.unquote(g["link"]))][: src["titles_from_page"]]
            for g in got:
                if g["link"] in known:
                    g.update({k: known[g["link"]][k] for k in ("title", "desc", "img", "time")})
                else:
                    fill(g, src["name"])
                    g["time"] = g["time"] or NOW
            got = [g for g in got if g["title"]]
        out = []
        for pos, it in enumerate(sorted(got, key=lambda i: -(i["time"] or 0)) if "sitemap" in url else got):
            link = urllib.parse.unquote(it["link"])
            if src.get("only") and not re.search(src["only"], link):
                continue
            if src.get("must") and not re.search(src["must"], it["title"]):
                continue
            if sec["lang"] == "ar" and not re.search(r"[\u0600-\u06ff]{3}", it["title"]):
                continue
            it.update(src=src["name"], sec=sec["id"], pos=len(out), tag=src.get("tag", ""), channel=bool(src.get("channel")), anchor=bool(src.get("anchor")), max_age=src.get("max_age_hours"))
            out.append(it)
            if len(out) >= (250 if src.get("channel") else 60):
                break
        if out:
            return out, ""
    return [], err


def useful(it, sec):
    t, link = it["title"], urllib.parse.unquote(it["link"])
    if SKIP_URL.search(urllib.parse.urlparse(link).path) or SKIP_EN.search(t) or SKIP_AR.search(t):
        return False
    # World leaves out the countries that have a section of their own.
    if sec.get("exclude") and (re.search(sec["exclude"], t) or re.search(sec["exclude_link"], link)):
        return False
    # The Lebanese outlets also carry foreign news, which belongs elsewhere.
    if sec.get("foreign") and (it.get("channel") or re.search(sec["foreign"], t)) and not re.search(sec["home"], t.replace("كتائب حزب الله", "")):
        return False
    if len(t) < 18 or re.search(r"/(video|videos|watch|live-tv)/", link):
        return False
    age = NOW - (it["time"] or NOW - 6 * 3600)
    return -7200 < age < (it.get("max_age") or sec.get("max_age_hours", 30)) * 3600


def same(a, b):
    n = len(a & b)
    return n >= 4 and n / min(len(a), len(b)) >= 0.4 or n >= 3 and n / min(len(a), len(b)) >= 0.5 or n >= 2 and n / len(a | b) >= 0.45


# The same people and things under another name, so outlets that word an event differently still meet.
KIN = {"truce": "ceasefire", "russian": "russia", "ukrainian": "ukraine", "american": "america", "chinese": "china", "israeli": "israel", "lebanese": "lebanon",
       "syrian": "syria", "iranian": "iran", "iraqi": "iraq", "yemeni": "yemen", "british": "britain", "french": "france", "german": "germany", "turkish": "turkey"}
MAIN = 12 * 3600    # how long an event may stay among the main stories
BURST = 3 * 3600    # five new words within this time are a development
APART = 6 * 3600    # and the next development of the same event comes at least this much later
ALIVE = 72 * 3600   # how long an event is remembered after it was last reported


def terms(text):
    return {KIN.get(w, w) for w in words(text)}


def remember(old, items):
    """Puts every article with the event it reports, among those of the last three days. An event keeps the time it was first
    reported, whoever writes about it later. When something new happens in it, "update" says when."""
    events = [ev for ev in old if NOW - ev["last"] < ALIVE]
    home = {link: ev for ev in events for link in ev["links"]}
    texts = [(terms(i["title"]), terms((i["desc"] or "")[:300])) for i in items]
    count = {}
    for t, d in texts + [(set(p["t"]), set(p["d"])) for ev in events for p in ev["parts"]]:
        for w in t | d:
            count[w] = count.get(w, 0) + 1
    total = len(texts) + sum(len(ev["parts"]) for ev in events) + 1
    rare = lambda w: math.log(total / count.get(w, 1))

    def vector(t, d):
        v = {w: ((w in t) + 0.5 * (w in d)) * rare(w) for w in t | d}
        size = math.sqrt(sum(x * x for x in v.values())) or 1
        return {w: x / size for w, x in v.items()}

    for ev in events:
        ev["v"] = [vector(set(p["t"]), set(p["d"])) for p in ev["parts"]]
    for i, (t, d) in sorted(zip(items, texts), key=lambda x: (x[0]["time"] or NOW, x[0]["link"])):
        at, ar = min(i["time"] or NOW, NOW), bool(re.search(r"[\u0600-\u06ff]", i["title"]))
        ev = home.get(i["link"])
        if ev is None:
            v, best = vector(t, d), 0
            for x in events:
                if x["ar"] != ar:
                    continue
                near = [sum(n * u.get(w, 0) for w, n in v.items()) for u in x["v"]]
                # Close to the first report, or to half of the others: one odd article must not pull a second event in.
                if (near[0] >= ALIKE_ENOUGH or max(near) >= 0.5 or 2 * sum(n >= ALIKE_ENOUGH for n in near) >= len(near) > 1) and max(near) > best:
                    ev, best = x, max(near)
            if ev is None:
                ev = {"first": at, "last": at, "ar": ar, "links": [], "parts": [], "said": {}, "v": []}
                events.append(ev)
            ev["first"], ev["last"] = min(ev["first"], at), max(ev["last"], at)
            ev["links"].append(i["link"])
            for w in t | d:
                first, who = ev["said"].get(w, (at, []))
                ev["said"][w] = (min(first, at), sorted({*who, i["src"]}))
            if len(ev["parts"]) < 6:
                ev["parts"].append({"t": sorted(t), "d": sorted(d)})
                ev["v"].append(v)
            home[i["link"]] = ev
        i["ev"] = ev
    for ev in events:
        ev.pop("v")
        # A burst of new words that outlets share means something happened. One outlet alone may only be choosing other words.
        new = sorted(at for w, (at, who) in ev["said"].items() if len(who) > 1 and rare(w) > 3.5)
        for n, at in enumerate(new[4:]):
            if at - new[n] < BURST and new[n] - ev.get("update", ev["first"]) > APART:
                ev["update"] = new[n]
    return events


def homes(sections, pools):
    """The section where most outlets carry an event is the one that shows it."""
    seen = {}
    for sec in sections:
        for i in pools.get(sec["id"], []):
            if "ev" in i and useful(i, sec):
                seen.setdefault(id(i["ev"]), {}).setdefault(sec["id"], set()).add(i["src"])
    return {ev: {sec for sec, who in by.items() if len(who) == max(map(len, by.values()))} for ev, by in seen.items()}


def pick(sec, items, taken, home):
    """Ranks the events of the last twelve hours, then takes a different one per outlet."""
    groups = {}
    for i in sorted(items, key=lambda i: i["pos"]):
        ev, link = i.get("ev"), urllib.parse.unquote(i["link"])
        # Telegram channels only feed the running list. Columns and live pages are not news stories.
        if not ev or not useful(i, sec) or OPINION.search(link) or LIVE_URL.search(link) or LIVE.search(i["title"]):
            continue
        start = ev.get("update", ev["first"])
        # After a development only the reports that came with it count, not the ones from before.
        if NOW - start > MAIN or "update" in ev and (i["time"] or 0) < start or id(ev) in taken or sec["id"] not in home[id(ev)]:
            continue
        groups.setdefault(id(ev), []).append(i)

    def score(i, g):
        hours = (NOW - i["ev"].get("update", i["ev"]["first"])) / 3600
        weighty = (WEIGHTY_AR if sec["lang"] == "ar" else WEIGHTY).findall(i["title"])
        several = len({j["src"] for j in g}) - 1
        return (3.2 * min(several, 3)                         # several outlets carry it
                + max(0, 3 - i["pos"] * 0.25)                 # how high the outlet placed it
                + min(3, 1.3 * len(set(weighty)))             # hard news
                + 6 * 0.5 ** (hours / 4)                      # a new event
                + 2 * 0.5 ** ((NOW - (i["time"] or NOW)) / 10800)  # and its latest headline
                + (1.5 if EXCL.search(i["title"]) else 0) + (0.8 if i["anchor"] else 0)
                - (0 if weighty or several else 3)             # soft, and nobody else has it
                - (3 if sec.get("about") and not re.search(sec["about"], i["title"], re.I) else 0))

    ranked = sorted(((score(i, g), n, i, g) for n, g in groups.items() for i in g), key=lambda x: (-x[0], x[2]["link"]))
    # The outlets marked "anchor" in sources.json always get their best story in.
    ranked = [r for r in ranked if r[2] is next((x[2] for x in ranked if x[2]["src"] == r[2]["src"]), None) and r[2]["anchor"]] + ranked
    chosen, count = [], {}
    for cap in range(1, sec.get("per_source", 2) + 1):
        for s, n, i, g in ranked:
            if len(chosen) >= sec["max"]:
                break
            if n in taken or count.get(i["src"], 0) >= cap:
                continue
            taken.add(n)
            count[i["src"]] = count.get(i["src"], 0) + 1
            ev = i["ev"]
            chosen.append({**{k: i[k] for k in ("title", "link", "desc", "img", "src", "tag")}, "time": ev.get("update", ev["first"]), "update": "update" in ev, "score": s,
                           "also": sorted({j["src"] for j in g} - {i["src"]}), "excl": bool(EXCL.search(i["title"])) and len({j["src"] for j in g}) == 1})
    chosen.sort(key=lambda c: -c["score"])
    return chosen


def speaker(t):
    """Who a "Name: quote" headline quotes, or nothing."""
    m = re.match(r"([^:]{3,40}):", t)
    who = re.sub(r"[^\w\s]", " ", m[1]).split() if m else []
    return "" if not who or re.search(r"معلومات|مراسل|مصدر|مصادر|لبنان|الجديد|MTV|LBCI|الوكالة|ديبايت|نيوز|عاجل|بيان|الجيش", m[1]) else re.sub("^و?ال", "", who[0])


def latest(sec, items, stories):
    """The running list: newest first, only what matters and is not already a main story."""
    conf = sec.get("latest")
    if not conf:
        return []
    out, seen, count, guests, quoted = [], [words(s["title"]) for s in stories], {}, set(), {}
    for i in sorted((i for i in items if i["time"] and useful(i, sec)), key=lambda i: -i["time"]):
        w = words(i["title"])
        weighty = (WEIGHTY_AR if sec["lang"] == "ar" else WEIGHTY).search(i["title"])
        if NOW - i["time"] > conf["hours"] * 3600 or not weighty or OPINION.search(urllib.parse.unquote(i["link"])):
            continue
        guest = re.match(r'[^:]*?(\S+) لـ ?["“«A-Z]?[^:]{0,20}:', i["title"])  # one line per interview
        if guest and guest[1] in guests:
            continue
        if guest:
            guests.add(guest[1])
        who = speaker(i["title"])
        if who and quoted.get(who, 0) >= 2:  # two lines from one speech are enough
            continue
        if count.get(i["src"], 0) >= conf["per_source"] or any(same(w, x) for x in seen):
            continue
        seen.append(w)
        if who:
            quoted[who] = quoted.get(who, 0) + 1
        count[i["src"]] = count.get(i["src"], 0) + 1
        out.append({k: i[k] for k in ("title", "link", "time", "src")})
        out[-1]["title"] = re.sub(r"^" + re.escape(i["src"]) + r"\s*[:：-]\s*", "", i["title"])  # the logo already says who
        if len(out) == conf["max"]:
            break
    return out


ROBOTS = {}


def allowed(url):
    p = urllib.parse.urlparse(url)
    if p.netloc not in ROBOTS:
        rp = urllib.robotparser.RobotFileParser()
        try:
            rp.parse(fetch(f"{p.scheme}://{p.netloc}/robots.txt", 200_000, 10).decode("utf-8", "replace").splitlines())
        except Exception:
            rp.allow_all = True
        ROBOTS[p.netloc] = rp
    return ROBOTS[p.netloc].can_fetch("my-front-page", url)


def ascii_url(u):
    return urllib.parse.quote(u, safe=":/?#[]@!$&'()*+,;=%~-._")


def fill(story, name=""):
    """Asks the article page for its own photo and description when the feed has none."""
    if story["title"] and story["img"] and len(clean(story["desc"])) >= 40:
        return
    try:
        url = ascii_url(story["link"])
        if not allowed(url):
            return
        page = fetch(url, 400_000, 12).decode("utf-8", "replace")
    except Exception as e:
        print("   page", story.get("src", name), type(e).__name__, e)
        return
    meta = {}
    for tag in re.findall(r"<meta\b[^>]*>", page, re.I):
        k = re.search(r'(?:property|name)\s*=\s*["\']([^"\']+)', tag, re.I)
        v = re.search(r'content\s*=\s*"([^"]*)"|content\s*=\s*\'([^\']*)\'', tag, re.I)
        if k and v:
            meta.setdefault(k[1].lower(), v[1] or v[2] or "")
    pic = web(meta.get("og:image") or meta.get("twitter:image"), url)
    story["img"] = story["img"] or ("" if BLANK.search(pic) else pic)
    story["title"] = re.sub(r"\s+\|\s+[^|]{3,25}$", "", story["title"] or clean(meta.get("og:title", "")))
    story["time"] = story["time"] or when(meta.get("article:published_time"))
    if len(clean(story["desc"])) < 40:
        story["desc"] = meta.get("og:description") or meta.get("description") or ""


def width(url):
    """How wide a picture really is, read from the start of the file. 0 if it cannot be opened."""
    try:
        b = fetch(ascii_url(url), 400_000, 12)
    except Exception:
        return 0
    try:
        if b[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">I", b[16:20])[0]
        if b[:3] == b"GIF":
            return struct.unpack("<H", b[6:8])[0]
        if b[:4] == b"\0\0\1\0":
            return max(b[6 + 16 * i] or 256 for i in range(b[4]))
        if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
            if b[12:16] == b"VP8X":
                return int.from_bytes(b[24:27], "little") + 1
            if b[12:16] == b"VP8L":
                return (int.from_bytes(b[21:25], "little") & 0x3FFF) + 1
            return struct.unpack("<H", b[26:28])[0] & 0x3FFF
        if b[4:8] == b"ftyp" and b"ispe" in b:
            return struct.unpack(">I", b[b.index(b"ispe") + 8 : b.index(b"ispe") + 12])[0]
        if b[:2] == b"\xff\xd8":
            i = 2
            while i < len(b) - 9:
                if b[i] != 0xFF:
                    i += 1
                elif 0xC0 <= b[i + 1] <= 0xCF and b[i + 1] not in (0xC4, 0xC8, 0xCC):
                    return struct.unpack(">H", b[i + 7 : i + 9])[0]
                elif b[i + 1] == 0xFF or 0xD0 <= b[i + 1] <= 0xD9:
                    i += 1 if b[i + 1] == 0xFF else 2
                else:
                    i += 2 + struct.unpack(">H", b[i + 2 : i + 4])[0]
        if b.lstrip()[:5] in (b"<svg ", b"<?xml"):
            return 512
    except Exception:
        pass
    return 0


def larger(url):
    """Asks the same picture address for a bigger size, where the address names a size."""
    w = re.search(r"([?&](?:width|w)=)(\d+)", url)
    if w and int(w[2]) < 900:
        k = 1000 / int(w[2])
        return re.sub(r"([?&](?:height|h)=)(\d+)", lambda m: m[1] + str(round(int(m[2]) * k)), url.replace(w[0], w[1] + "1000"))
    return re.sub(r"(ichef\.bbci\.co\.uk/(?:ace|news)/(?:standard|ws)?/?)\d{2,3}/", r"\g<1>800/", url)


SHARP, LEAD = 276, 640  # small photos are 92 wide and phones draw 3 dots per point; the big photo needs more


def sharpen(story):
    """Keeps the sharpest photo available, and none at all rather than a blurry one."""
    good = lambda w: LEAD <= w <= 2200
    tried = {}
    for u in dict.fromkeys(x for x in (larger(story["img"]) if story["img"] else "", story["img"]) if x):
        tried[u] = width(u)
        if good(tried[u]):
            break
    if not any(map(good, tried.values())):
        probe = {**story, "img": "", "desc": story["desc"]}
        fill(probe, story["src"])
        if probe["img"] and probe["img"] not in tried:
            tried[probe["img"]] = width(probe["img"])
        story["desc"] = story["desc"] or probe["desc"]
    best = max(tried, key=lambda u: (good(tried[u]), tried[u]), default="")
    story["w"] = tried.get(best, 0)
    story["img"] = best if story["w"] >= SHARP else ""


def logo(items):
    """The site's own icon, in the sharpest version that can be found."""
    p = urllib.parse.urlparse(items[0]["link"])
    home = f"{p.scheme}://{p.netloc}/"
    urls = []
    try:
        if allowed(home):
            page = fetch(home, 600_000, 12).decode("utf-8", "replace")
            for tag in re.findall(r"<link\b[^>]*>", page, re.I):
                a = {k.lower(): x or y or z for k, x, y, z in re.findall(r'([\w-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', tag)}
                rel = a.get("rel", "").lower()
                if "icon" in rel and "mask" not in rel and a.get("href"):
                    urls.append((("apple" in rel), web(a["href"], home)))
                if rel == "manifest" and a.get("href"):
                    m = web(a["href"], home)
                    icons = [i for i in json.loads(fetch(m, 200_000, 10)).get("icons", []) if "monochrome" not in i.get("purpose", "")]
                    urls += [(True, web(i.get("src"), m)) for i in icons if int((re.findall(r"\d+", i.get("sizes", "")) or [0])[0]) >= 96][:2]
    except Exception as e:
        print("   logo", home, type(e).__name__, e)
    urls = [u for _, u in sorted(urls, key=lambda x: -x[0]) if u][:6] + [home + "apple-touch-icon.png"]
    urls += [f"https://www.google.com/s2/favicons?domain={p.netloc}&sz=128", f"https://icons.duckduckgo.com/ip3/{p.netloc}.ico"]
    best = (0, "")
    for u in dict.fromkeys(urls):
        w = width(u)
        if w > best[0]:
            best = (w, u)
        if w >= 120:
            break
    return best


def key_of(sec, src):
    return f'{sec["id"]}/{src["name"]}' + (" channel" if src.get("channel") else "")


def gather(sec, src, prev):
    """Channels are read every time. Websites are read at most every 13 minutes, to go easy on them."""
    if not src.get("channel") and prev.get("items") and NOW - prev.get("ok", 0) < 13 * 60:
        return [dict(i) for i in prev["items"]], "", prev["ok"]
    items, err = collect(sec, src, prev.get("items", []))
    return items, err, NOW if items else prev.get("ok", 0)


def live_rules(conf, shown):
    """What the page needs in order to add new posts by itself: the channels and the same filters."""
    sec = next((s for s in conf["sections"] if s.get("latest")), None)
    if not sec or not conf.get("helper"):
        return {}
    js = lambda p: re.sub(r"\\w", r"[\\p{L}\\p{N}_]", p)  # Arabic letters count as letters in the browser too
    return {"url": conf["helper"], "section": sec["id"], "hours": sec["latest"]["hours"], "max": sec["latest"]["max"],
            "home": js(sec["home"]), "weighty": js(WEIGHTY_AR.pattern), "skip": js(SKIP_AR.pattern), "stop": sorted(w for w in STOP_N if w),
            "channels": [{"src": x["name"], "c": x["feeds"][0].rsplit("/", 1)[-1], "must": js(x.get("must", "")), "logo": shown.get(x["name"], "")}
                         for x in sec["sources"] if x.get("channel")]}


def trends(old):
    """The five most searched trends of the last day in each country, from Google Trends' own feed. A feed that is down keeps its last list."""
    out = {}
    for c in ("LB", "GB"):
        try:
            items = []
            for n in ET.fromstring(fetch(f"https://trends.google.com/trending/rss?geo={c}").lstrip()).iter("item"):
                d = {local(x.tag): clean(x.text) for x in n}
                if d.get("title"):
                    items.append({"title": d["title"][:120], "searches": int(re.sub(r"\D", "", d.get("approx_traffic", "")) or 0), "time": when(d.get("pubdate")) or 0})
            if not items:
                raise ValueError("empty")
            items.sort(key=lambda i: (-i["searches"], -i["time"]))
            out[c] = {"at": int(NOW), "items": items[:5]}
            print("ok  ", "trends", c, len(items))
        except Exception as e:
            print("FAIL", "trends", c, type(e).__name__, e)
            if c in old:
                out[c] = old[c]
    return out


# Popular funds on the London Stock Exchange. The page picks which of them it shows.
FUNDS = ("VUAG", "VUSA", "VWRP", "VWRL", "CSP1", "EQQQ", "ISF", "VMID", "VFEM", "SGLN", "SSLN")


def prices(old):
    """The last price, five days in steps of five minutes and a year of closes, in pounds, from Yahoo Finance. The page uses this when
    the private address can't bring newer prices. A fund that fails keeps what it had."""
    def chart(fund, query):
        c = json.loads(fetch(f"https://query1.finance.yahoo.com/v8/finance/chart/{fund}?{query}"))["chart"]["result"][0]
        last, pence = c["meta"]["regularMarketPrice"], 100 if c["meta"]["currency"] == "GBp" else 1
        # Quiet moments have no price, and one in the wrong unit is left out
        line = [[t, round(x / pence, 4)] for t, x in zip(c["timestamp"], c["indicators"]["quote"][0]["close"]) if x and last / 4 < x < last * 4]
        return c["meta"]["regularMarketTime"], round(last / pence, 4), line

    def in_pounds(days):
        """Yahoo's silver prices from before 30 March 2026 are dollars marked as pounds. If they still match ISLN, the same fund in dollars, they are changed into pounds."""
        day, switch = lambda t: (t + 3600) // 86400, 1774828800
        dollars, rate = ({day(t): x for t, x in chart(s, "range=1y&interval=1d")[2]} for s in ("ISLN.L", "GBPUSD=X"))
        gaps = sorted(x / dollars[day(t)] for t, x in days if t < switch and day(t) in dollars)
        if not gaps or abs(gaps[len(gaps) // 2] - 1) > 0.08:
            return days
        near = lambda d: next(rate[d - i] for i in range(-5, 6) if d - i in rate)
        return [[t, round(x / near(day(t)), 4) if t < switch else x] for t, x in days]

    def one(f):
        try:
            at, price, mins = chart(f + ".L", "range=5d&interval=5m")
            days = chart(f + ".L", "range=1y&interval=1d")[2]
            if f == "SSLN":
                days = in_pounds(days)
            if len(days) < 30:
                raise ValueError("too few days")
            return f, {"at": at, "price": price, "mins": mins, "days": days}
        except Exception as e:
            print("FAIL", "prices", f, type(e).__name__, e)
            return f, old.get(f)

    with cf.ThreadPoolExecutor(4) as ex:
        out = {f: d for f, d in ex.map(one, FUNDS) if d}
    print("ok  ", "prices", len(out))
    return out


def main():
    conf = json.loads((ROOT / "sources.json").read_text("utf-8"))
    try:  # what the page showed last time, so a site that is down keeps its stories
        old = json.loads(fetch(SITE_URL + f"/state.json?{int(NOW)}").decode()) if SITE_URL else json.loads((OUT / "state.json").read_text("utf-8"))
    except Exception:
        old = {}
    jobs = [(s, x) for s in conf["sections"] for x in s["sources"]]
    with cf.ThreadPoolExecutor(12) as ex:
        results = list(ex.map(lambda j: gather(*j, old.get("sources", {}).get(key_of(*j), {})), jobs))
    status, pools, state = [], {}, {"sources": {}}
    for (sec, src), (items, err, ok_at) in zip(jobs, results):
        key = key_of(sec, src)
        prev = old.get("sources", {}).get(key, {})
        if not items:
            items = prev.get("items", [])
        slim = [{k: i.get(k) for k in ("title", "link", "desc", "img", "time", "src", "sec", "pos", "tag", "anchor", "max_age", "channel")} for i in items[: 250 if src.get("channel") else 60]]
        for i in slim:
            i["desc"] = shorten(i["desc"] or "", i["title"], 600)
        state["sources"][key] = {"ok": ok_at, "items": slim}
        pools.setdefault(sec["id"], []).extend(items)
        status.append({"sec": sec["id"], "src": src["name"] + (" (Telegram)" if src.get("channel") else ""), "ok": ok_at, "err": err, "n": len(items)})
        print(("ok  " if not err else "FAIL"), key, len(items), err)
    # Logos hardly ever change, so each one is looked up once a week.
    logos, want = old.get("icons2", {}), {}
    for (sec, src), (items, *_) in zip(jobs, results):
        if src.get("logo"):
            logos[src["name"]] = {"url": src["logo"], "at": NOW, "w": 180}
        elif src.get("channel"):
            continue
        elif items and NOW - logos.get(src["name"], {}).get("at", 0) > 7 * 86400:
            want.setdefault(src["name"], items)
    with cf.ThreadPoolExecutor(8) as ex:
        for name, (w, u) in zip(want, ex.map(logo, want.values())):
            print("logo", name, w, u)
            if u or name not in logos:
                logos[name] = {"url": u, "at": NOW if w >= 78 else NOW - 6 * 86400, "w": w}
    shown = {k: v["url"] for k, v in logos.items() if v["w"] >= 32}
    for name, u in AVATARS.items():  # the channel's picture, when the site offers nothing sharp
        if logos.get(name, {}).get("w", 0) < 78:
            shown[name] = u
    state["icons2"] = logos
    taken, data = set(), []
    # Lebanon and Israel choose first, so World does not use up their stories.
    order = sorted(conf["sections"], key=lambda s: ["israel", "lebanon", "uk", "us", "arab", "world"].index(s["id"]) if s["id"] in ("israel", "lebanon", "uk", "us", "arab", "world") else 9)
    events = remember(old.get("events", []), [i for v in pools.values() for i in v if not i.get("channel")])
    home = homes(conf["sections"], pools)
    chosen = {s["id"]: pick(s, pools.get(s["id"], []), taken, home) for s in order}
    for ev in events:
        ev["first"], ev["last"] = int(ev["first"]), int(ev["last"])
    state["events"] = events
    everything = [c for v in chosen.values() for c in v]
    if len(everything) < 5:
        sys.exit("Almost nothing could be read, so the page was left as it was.")
    known = old.get("photos", {})  # each article is looked at once, not on every update
    for c in everything:
        c["w"] = 0
        if c["link"] in known:
            c.update(known[c["link"]])

    def prepare(c):
        sharpen(c)
        fill(c) if len(clean(c["desc"])) < 40 and c["img"] else None

    with cf.ThreadPoolExecutor(8) as ex:
        list(ex.map(prepare, [c for c in everything if c["link"] not in known]))
    state["photos"] = {c["link"]: {"img": c["img"], "w": c["w"], "desc": shorten(c["desc"] or "", c["title"], 600)} for c in everything}
    for v in chosen.values():  # the big story at the top of a section needs a photo
        n = next((n for n, c in enumerate(v) if c["img"] and c["w"] >= LEAD), next((n for n, c in enumerate(v) if c["img"]), 0))
        v.insert(0, v.pop(n)) if v else None
    for sec in conf["sections"]:
        data.append({**sec, "stories": chosen[sec["id"]], "news": latest(sec, pools.get(sec["id"], []), chosen[sec["id"]])})
    # The daily quiz asks only about stories that were on the page, so the last eight days of them are kept.
    week = {k: v for k, v in old.get("week", {}).items() if NOW - v["last"] < 8 * 86400}
    for sec, stories in chosen.items():
        for c in stories:
            w = week.setdefault(c["link"], {"first": int(NOW), "updates": 0})
            w.update(sec=sec, src=c["src"], title=c["title"], desc=shorten(c["desc"] or "", c["title"], 240), last=int(NOW), updates=w["updates"] + 1)
            if c["img"] and c["w"] >= LEAD:
                w["img"] = c["img"]  # one of the day's photos fills the quiz box
    state["week"] = week
    state["trends"] = trends(old.get("trends", {}))
    state["prices"] = prices(old.get("prices", {}))
    from good import good  # here, because good.py uses this file's feed reader
    try:
        state["good"] = good(old.get("good", {}))
    except Exception as e:  # the news must go out even when this box fails
        print("good FAIL", e)
        state["good"] = old.get("good", {})
    from page import render
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "index.html").write_text(render(data, status, NOW, shorten, shown, live_rules(conf, shown)), "utf-8")
    (OUT / "state.json").write_text(json.dumps(state, ensure_ascii=False), "utf-8")
    (OUT / "version.txt").write_text(str(int(NOW)))
    (OUT / "trends.json").write_text(json.dumps(state["trends"], ensure_ascii=False), "utf-8")
    (OUT / "prices.json").write_text(json.dumps(state["prices"], separators=(",", ":")), "utf-8")
    for f in (ROOT / "static").iterdir():
        (OUT / f.name).write_bytes(f.read_bytes())
    cards = state["good"].get("list")
    if cards:  # this hour's stories replace the file in static, which is only a fallback
        out = {"day": state["good"]["hour"][:10], **cards[0], "more": cards[1:]}
        (OUT / "good.json").write_text(json.dumps(out, ensure_ascii=False), "utf-8")
    for d in data:
        print(f'\n== {d["id"]}')
        for c in d["stories"]:
            print("story", c["src"], "|", c["title"][:110], "|", f'photo {c["w"]}' if c["img"] else "no photo", "| also", *c["also"])
        for c in d["news"]:
            print("news", c["src"], "|", c["title"][:110])
    pics = sum(bool(c["img"]) for c in everything)
    print(f"\n{len(everything)} stories, {pics} with a photo")


if __name__ == "__main__":
    main()
