"""Collects headlines, picks the ones that matter and writes the page.

Runs on GitHub every 30 minutes. Uses only what comes with Python, so there is
nothing to update. To add or remove a news source, edit sources.json.
"""
import concurrent.futures as cf, email.utils, gzip, html, json, os, re, sys, time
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
SKIP_EN = re.compile(r"\b(horoscope|quiz|crossword|wordle|recipe|red carpet|box office|premier league|world cup|nfl|nba|celebrity|reality tv|love island|strictly|bake off|transfer news|gift guide|best deals|full transcript|in pictures|the papers|photos? of the|week in pictures|lottery|evening news$|your pictures)\b", re.I)
SKIP_AR = re.compile(r"(أبراج|الأبراج|برجك|فنان|الفنانة|مسلسل|ملكة جمال|كأس العالم|الدوري|مباراة|كرة القدم|كرة السلة|وصفة|إطلالة|حالة الطقس|الطقس|بث مباشر|مواكبة مباشرة|نشرة الأخبار|نشرة الاخبار|النشرة المسائية|مقدمة النشرة|مقدمات نشرات|أسعار المحروقات|تدابير سير|حركة المرور|لوتو|يانصيب|عناوين الصحف|أسرار الصحف)")
WEIGHTY = re.compile(r"\b(war|ceasefire|truce|strikes?|missiles?|nuclear|sanctions?|election|parliament|congress|senate|supreme court|president|prime minister|government|budget|economy|inflation|interest rates?|bank of england|nhs|killed|dead|deaths|invasion|treaty|summit|protests?|resigns?|indicted|charged|verdict|ruling|emergency|earthquake|hurricane|flood|attack|troops|army|police|court|bill|tax|energy|strike)\b", re.I)
WEIGHTY_AR = re.compile(r"(الحوثي|البرلمان|وزير|محكمة|هدنة|نفط|انفجار|زلزال|مقتل|قصف|اتفاق|قمة|رئيس|الرئيس|حكومة|الحكومة|مجلس النواب|مجلس الوزراء|الجيش|غارة|غارات|إسرائيل|حزب الله|اليونيفيل|وقف إطلاق النار|انسحاب|المرفأ|القرار الاتهامي|القضاء|المجلس العدلي|موازنة|مصرف لبنان|المصارف|الودائع|انتخابات|صندوق النقد|سلاح|قتيل|شهيد|جرحى|توقيف|عقوبات|الجنوب)")
EXCL = re.compile(r"^\W*(exclusive|خاص|حصري)\b|\bexclusive:|معلومات ?[\"“«]?(mtv|النهار|lbci|الجديد)|\bخاص (موقع )?[\"“«]?(mtv|النهار|lbci|الجديد|الأخبار|نداء الوطن)", re.I)
OPINION = re.compile(r"/(opinions?|commentisfree|voices|columnists?|رأي|آراء|كتاب-النهار)(/|$)", re.I)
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


def pick(sec, items, taken):
    """Groups repeats, ranks the groups, then takes a different story per outlet."""
    items = [i for i in items if useful(i, sec) and not i.get("channel")]  # channels only feed the running list
    for i in items:
        i["w"] = words(i["title"])
    groups = []
    for i in sorted(items, key=lambda i: i["pos"]):
        if not i["w"]:
            continue
        g = next((g for g in groups if any(same(i["w"], j["w"]) for j in g)), None)
        g.append(i) if g else groups.append([i])

    def score(i, g):
        hours = max(0, (NOW - (i["time"] or NOW - 6 * 3600)) / 3600)
        weighty = (WEIGHTY_AR if sec["lang"] == "ar" else WEIGHTY).findall(i["title"])
        return (3.2 * (len({j["src"] for j in g}) - 1)       # several outlets carry it
                + max(0, 3 - i["pos"] * 0.25)                 # how high the outlet placed it
                + min(3, 1.3 * len(set(weighty)))             # hard news
                + 3 * 0.5 ** (hours / (72 if (i.get("max_age") or 0) > 48 else 7))
                + (1.5 if EXCL.search(i["title"]) else 0) + (0.8 if i["anchor"] else 0)
                - (2 if OPINION.search(urllib.parse.unquote(i["link"])) else 0))

    ranked = sorted(((score(i, g), n, i, g) for n, g in enumerate(groups) for i in g), key=lambda x: (-x[0], x[2]["link"]))
    # The outlets marked "anchor" in sources.json always get their best story in.
    ranked = [r for r in ranked if r[2] is next((x[2] for x in ranked if x[2]["src"] == r[2]["src"]), None) and r[2]["anchor"]] + ranked
    chosen, used, count = [], set(), {}
    for cap in range(1, sec.get("per_source", 2) + 1):
        for s, n, i, g in ranked:
            if len(chosen) >= sec["max"]:
                break
            if n in used or count.get(i["src"], 0) >= cap or any(same(i["w"], t) for t in taken):
                continue
            used.add(n)
            taken.append(i["w"])
            count[i["src"]] = count.get(i["src"], 0) + 1
            chosen.append({**{k: i[k] for k in ("title", "link", "desc", "img", "time", "src", "tag")}, "score": s,
                           "also": sorted({j["src"] for j in g} - {i["src"]}), "excl": bool(EXCL.search(i["title"])) and len({j["src"] for j in g}) == 1,
                           "opinion": bool(OPINION.search(urllib.parse.unquote(i["link"])))})
    chosen.sort(key=lambda c: -c["score"])
    return chosen


def latest(sec, items, stories):
    """The running list: newest first, only what matters and is not already a main story."""
    conf = sec.get("latest")
    if not conf:
        return []
    out, seen, count, guests = [], [words(s["title"]) for s in stories], {}, set()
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
        if count.get(i["src"], 0) >= conf["per_source"] or any(same(w, x) for x in seen):
            continue
        seen.append(w)
        count[i["src"]] = count.get(i["src"], 0) + 1
        out.append({k: i[k] for k in ("title", "link", "time", "src")})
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
    story["title"] = story["title"] or clean(meta.get("og:title", ""))
    story["time"] = story["time"] or when(meta.get("article:published_time"))
    if len(clean(story["desc"])) < 40:
        story["desc"] = meta.get("og:description") or meta.get("description") or ""


def logo(items):
    """The site's own icon, the one a phone uses when you save the site to its Home Screen."""
    p = urllib.parse.urlparse(items[0]["link"])
    home = f"{p.scheme}://{p.netloc}/"
    best = (0, "")
    try:
        if allowed(home):
            page = fetch(home, 600_000, 12).decode("utf-8", "replace")
            for tag in re.findall(r"<link\b[^>]*>", page, re.I):
                a = {k.lower(): x or y or z for k, x, y, z in re.findall(r'([\w-]+)\s*=\s*(?:"([^"]*)"|\'([^\']*)\'|([^\s>]+))', tag)}
                rel = a.get("rel", "").lower()
                if "icon" not in rel or "mask" in rel or not a.get("href"):
                    continue
                size = int((re.findall(r"\d+", a.get("sizes", "")) or [0])[0])
                rank = (1000 if "apple" in rel else 0) + min(size, 200) + (150 if ".svg" in a["href"] else 0)
                if rank >= best[0]:
                    best = (rank, web(a["href"], home))
    except Exception as e:
        print("   logo", home, type(e).__name__, e)
        return home + "favicon.ico"  # the phone tries this one and shows the name if it is missing
    if best[1]:
        return best[1]
    for name in ("apple-touch-icon.png", "favicon.ico"):
        try:
            if fetch(home + name, 2000, 8)[:4] in (b"\x89PNG", b"\0\0\1\0"):
                return home + name
        except Exception:
            pass
    return ""


def key_of(sec, src):
    return f'{sec["id"]}/{src["name"]}' + (" channel" if src.get("channel") else "")


def gather(sec, src, prev):
    """Channels are read every time. Websites are read at most every 13 minutes, to go easy on them."""
    if not src.get("channel") and prev.get("items") and NOW - prev.get("ok", 0) < 13 * 60:
        return [dict(i) for i in prev["items"]], "", prev["ok"]
    items, err = collect(sec, src, prev.get("items", []))
    return items, err, NOW if items else prev.get("ok", 0)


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
    logos, want = old.get("logos", {}), {}
    for (sec, src), (items, *_) in zip(jobs, results):
        if src.get("logo"):
            logos[src["name"]] = {"url": src["logo"], "at": NOW}
        elif src.get("channel"):
            if src["name"] in AVATARS and not any(x["name"] == src["name"] and not x.get("channel") for x in sec["sources"]):
                logos[src["name"]] = {"url": AVATARS[src["name"]], "at": 0}
        elif items and NOW - logos.get(src["name"], {}).get("at", 0) > 7 * 86400:
            want.setdefault(src["name"], items)
    with cf.ThreadPoolExecutor(8) as ex:
        for name, u in zip(want, ex.map(logo, want.values())):
            print("logo", name, u or "none, the name is shown instead")
            if u or name not in logos:
                logos[name] = {"url": u, "at": NOW if u else 0}
    state["logos"] = logos
    taken, data = [], []
    # Lebanon and Israel choose first, so World does not use up their stories.
    order = sorted(conf["sections"], key=lambda s: ["israel", "lebanon", "uk", "us", "arab", "world"].index(s["id"]) if s["id"] in ("israel", "lebanon", "uk", "us", "arab", "world") else 9)
    chosen = {s["id"]: pick(s, pools.get(s["id"], []), taken) for s in order}
    everything = [c for v in chosen.values() for c in v]
    if len(everything) < 5:
        sys.exit("Almost nothing could be read, so the page was left as it was.")
    known = old.get("pages", {})  # each article page is opened once, not on every update
    for c in everything:
        if c["link"] in known:
            c.update(known[c["link"]])
    with cf.ThreadPoolExecutor(8) as ex:
        list(ex.map(fill, [c for c in everything if c["link"] not in known]))
    state["pages"] = {c["link"]: {"img": c["img"], "desc": shorten(c["desc"] or "", c["title"], 600)} for c in everything}
    for v in chosen.values():  # the big story at the top of a section needs a photo
        n = next((n for n, c in enumerate(v) if c["img"]), 0)
        v.insert(0, v.pop(n)) if v else None
    for sec in conf["sections"]:
        data.append({**sec, "stories": chosen[sec["id"]], "news": latest(sec, pools.get(sec["id"], []), chosen[sec["id"]])})
    from page import render
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "index.html").write_text(render(data, status, NOW, shorten, {k: v["url"] for k, v in logos.items()}), "utf-8")
    (OUT / "state.json").write_text(json.dumps(state, ensure_ascii=False), "utf-8")
    (OUT / "version.txt").write_text(str(int(NOW)))
    for f in (ROOT / "static").iterdir():
        (OUT / f.name).write_bytes(f.read_bytes())
    for d in data:
        print(f'\n== {d["id"]}')
        for c in d["stories"]:
            print("story", c["src"], "|", c["title"][:110], "|", "photo" if c["img"] else "no photo", "| also", *c["also"])
        for c in d["news"]:
            print("news", c["src"], "|", c["title"][:110])
    pics = sum(bool(c["img"]) for c in everything)
    print(f"\n{len(everything)} stories, {pics} with a photo")


if __name__ == "__main__":
    main()
