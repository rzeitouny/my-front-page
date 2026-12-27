"""The "Good news" box: three stories that change every hour and are never shown twice."""
import concurrent.futures as cf, re, time
from datetime import datetime
from zoneinfo import ZoneInfo

from collect import allowed, clean, fetch, fill, read_feed, shorten

NOW = time.time()
OLDEST = 14 * 86400  # a story never shown here can be up to two weeks old
SUNNY = "https://www.sunnyskyz.com"
# (name, feed, everything there is good news)
SOURCES = [
    ("Good Good Good", "https://www.goodgoodgood.co/articles/rss.xml", False),
    ("Reasons to be Cheerful", "https://reasonstobecheerful.world/feed/", False),
    ("Upworthy", "https://www.upworthy.com/feeds/feed.rss", False),
    ("InspireMore", "https://www.inspiremore.com/feed/", False),
    ("Nice News", "https://nicenews.com/feed/", False),
    ("The Optimist Daily", "https://www.optimistdaily.com/feed/", False),
    ("Tank's Good News", "https://www.tanksgoodnews.com/feed/", False),
    ("Mongabay", "https://news.mongabay.com/feed/", False),
    ("UPI", "https://rss.upi.com/news/odd_news.rss", False),
    ("CBS News", "https://www.cbsnews.com/latest/rss/us", False),
    ("The Guardian", "https://www.theguardian.com/world/series/the-upside/rss", False),
    ("The Guardian", "https://www.theguardian.com/lifeandstyle/series/kindness-of-strangers/rss", True),
]
# Shown before the box turned hourly (24 to 27 December 2026).
BEFORE = {
    'https://news.mongabay.com/short-article/2026/12/jamaica-celebrates-milestone-in-effort-to-bring-its-native-iguana-back-from-extinction/',
    'https://scoop.upworthy.com/family-finds-stranger-behind-christmas-poem-10-years-later-fp-g',
    'https://www.godtube.com/blog/strangers-save-widows-ruined-birthday-trip.html',
    'https://www.goodgoodgood.co/articles/runaway-kangaroo-canada-texas-pierre',
    'https://www.knoe.com/2026/12/25/dog-missing-nearly-9-months-reunites-with-family-christmas/',
    'https://www.npr.org/2026/12/23/nx-s1-6077490/volunteers-in-georgia-help-parents-with-gifts-to-give',
    'https://www.sunnyskyz.com/good-news/6374/Two-Delivery-Drivers-Discovered-a-Bedridden-Woman-Living-Alone-What-They-Did-Next-Changed-Her-Life',
    'https://www.sunnyskyz.com/good-news/6376/After-Losing-Their-Son-Couple-in-Their-70s-Adopt-Four-Young-Children-Who-Needed-a-Family',
    'https://www.sunnyskyz.com/good-news/6377/Snowplow-Driver-Clears-50-Miles-Through-Blizzard-to-Get-Newborn-Baby-to-Hospital',
    'https://www.sunnyskyz.com/good-news/6379/Mother-Dingo-Leads-Stranger-To-Her-Trapped-Puppy-In-The-Australian-Desert',
    'https://www.sunnyskyz.com/good-news/6381/Three-Kentucky-Inmates-Rush-Into-Burning-Home-to-Save-Grandmother-and-Two-Young-Children',
    'https://www.sunnyskyz.com/good-news/6384/Stranger-Rents-Home-for-12-Year-Old-Girl-Paralyzed-in-Accident-So-Her-Family-Can-Be-Together-for-Christmas',
}
# What Rabih asked for: heartwarming stories that give hope, about people and animals.
WARM = re.compile(r"\b(rescu\w*|reunit\w*|adopt\w*|sav(?:es|ed|ing)\b|surpris\w*|kindness|strangers?|hero(?:es|ic)?|donat\w*|recover\w*|surviv\w*|found (?:alive|safe|home)|returns? home|comes? home|back home|dream|miracle|graduat\w*|volunteers?|neighbou?rs?|gift\w*|thank\w*|heartwarming|hope|first time|comeback|reviv\w*|born|hatch\w*)", re.I)
NOT = re.compile(r"\b(trump|biden|starmer|election|senat\w*|congress|government|policy|tariffs?|war|gaza|israel\w*|ukrain\w*|russia\w*|kill\w*|murder\w*|dead|dies|died|death|shoot\w*|shot|stab\w*|abus\w*|assault\w*|arrest\w*|charged|sentenc\w*|lawsuit|court|police say|stocks?|market|billion|study|research\w*|scientists|report|this week|week in|best of|roundup|newsletter|podcast|quiz|recipe|deals?|shop|gift guide|horoscope|celebrit\w*|actor|actress|singer|nfl|nba|premier league|strippers?|lottery|movies?|blockbusters?|watch list|resolutions|what we.re reading|gifts? to|gift does|how to|ways to|things to|\d+ (?:best|photos|times|people who))\b", re.I)


def sunny():
    """Sunny Skyz has no working feed: its good news page lists the newest first, without dates."""
    try:
        url = SUNNY + "/good-news"
        page = fetch(url).decode("utf-8", "replace") if allowed(url) else ""
    except Exception as e:
        print("good FAIL Sunny Skyz", e)
        return []
    links = list(dict.fromkeys(re.findall(r'''href=["'](/good-news/\d+/[^"'?#]+)''', page)))
    print("good ok   Sunny Skyz", len(links))
    out = []
    for n, path in enumerate(links):
        title = clean(path.rsplit("/", 1)[1].replace("-039-", "'").replace("-", " ")).strip()
        if not NOT.search(title):  # the real title, text and photo are read from the page if it is picked
            out.append({"title": "", "desc": "", "link": SUNNY + path, "source": "Sunny Skyz", "img": "", "time": NOW - n * 86400, "warm": True})
    return out


def read(src):
    name, url, all_good = src
    try:
        items = read_feed(url) if allowed(url) else []
        print("good ok  ", name, len(items))
    except Exception as e:
        print("good FAIL", name, e)
        return []
    out = []
    for i in items:
        title, desc = clean(i.get("title")), clean(i.get("desc"))
        if not i.get("time") or not 0 <= NOW - i["time"] < OLDEST or not i["link"].startswith("https://"):
            continue
        both = title + " " + desc[:300]
        if NOT.search(title) or (not all_good and (NOT.search(both) or not WARM.search(both))):
            continue
        out.append({"title": title, "desc": desc, "link": i["link"], "source": name, "img": i.get("img") or "", "time": i["time"], "warm": bool(WARM.search(both))})
    return out


def card(c):
    c["time"] = c.get("time") or NOW
    if not c["title"] or not c["img"] or len(c["desc"]) < 40:
        fill(c, c["source"])  # asks the story's own page, if the site allows it
    title, photo = clean(c["title"]), c.get("img") or ""
    if not title:
        return None
    return {"title": shorten_title(title), "text": shorten(c["desc"], title, 200), "link": c["link"],
            "source": c["source"], "photo": photo if photo.startswith("https://") else ""}


def shorten_title(t):
    return t if len(t) <= 100 else t[:100].rsplit(" ", 1)[0] + "…"


def good(old):
    """old is what the last update kept. Returns what to keep now, or {} when there is nothing to show."""
    zone = ZoneInfo("Europe/London")
    hour = datetime.fromtimestamp(NOW, zone).strftime("%Y-%m-%d %H")
    if old.get("hour") == hour and old.get("list"):
        return old
    with cf.ThreadPoolExecutor(8) as ex:
        found = [i for v in ex.map(read, SOURCES) for i in v] + sunny()
    # Each link and title that was ever shown is remembered for longer than a story can be picked.
    seen = {k: v for k, v in old.get("seen", {}).items() if NOW - v < 60 * 86400}
    for link in BEFORE:
        seen.setdefault(link, NOW)
    fresh = [i for i in found if i["link"] not in seen and (not i["title"] or i["title"].lower() not in seen)]
    fresh.sort(key=lambda i: (i["warm"], i["time"]), reverse=True)
    print("good unseen", len(fresh), "of", len(found))
    # Three new ones while there are plenty, one an hour when stories run short, so no hour goes without.
    want, cards, used = 3 if len(fresh) >= 12 and not hour.endswith((" 00", " 01", " 02", " 03", " 04", " 05")) else 1, [], set()
    for again in (False, True):  # three different websites first, then whatever is left
        for i in list(fresh):
            if len(cards) >= want or i["source"] in used and not again:
                continue
            fresh.remove(i)
            seen[i["link"]] = NOW
            c = card(i)
            if c and c["text"] and not NOT.search(c["title"]) and c["title"].lower() not in seen:
                seen[c["title"].lower()] = NOW
                cards.append(c)
                used.add(i["source"])
    if not cards:
        return old
    cards += [c for c in old.get("list", []) if c["link"] not in {x["link"] for x in cards}][: 3 - len(cards)]
    return {"hour": hour, "list": cards, "seen": seen}
