"""The "Good news" box: three stories that change every hour and are never shown twice."""
import concurrent.futures as cf, re, time
from datetime import datetime
from zoneinfo import ZoneInfo

from collect import allowed, clean, fill, read_feed, shorten

NOW = time.time()
FRESH = 72 * 3600  # nothing published longer ago than this
# (name, feed, everything there is good news)
SOURCES = [
    ("Sunny Skyz", "https://www.sunnyskyz.com/rss/good-news.xml", True),
    ("Good Good Good", "https://www.goodgoodgood.co/articles/rss.xml", True),
    ("Positive News", "https://www.positive.news/feed/", True),
    ("Reasons to be Cheerful", "https://reasonstobecheerful.world/feed/", True),
    ("Upworthy", "https://www.upworthy.com/feeds/feed.rss", False),
    ("InspireMore", "https://www.inspiremore.com/feed/", True),
    ("Good News Movement", "https://goodnewsmovement.com/feed/", True),
    ("The Optimist Daily", "https://www.optimistdaily.com/feed/", True),
    ("GodTube", "https://www.godtube.com/rss/", False),
    ("Nice News", "https://nicenews.com/feed/", True),
    ("Mongabay", "https://news.mongabay.com/feed/", False),
    ("The Dodo", "https://www.thedodo.com/rss", False),
    ("UPI", "https://rss.upi.com/news/odd_news.rss", False),
    ("CBS News", "https://www.cbsnews.com/latest/rss/us", False),
    ("Good Morning America", "https://abcnews.go.com/abcnews/gmaheadlines", False),
    ("The Guardian", "https://www.theguardian.com/world/series/the-upside/rss", True),
    ("Today", "https://feeds.nbcnews.com/today/news", False),
    ("People", "https://people.com/feed/human-interest", False),
]
# What Rabih asked for: heartwarming stories that give hope, about people and animals.
WARM = re.compile(r"\b(rescu\w*|reunit\w*|adopt\w*|sav(?:es|ed|ing)\b|surpris\w*|kindness|strangers?|hero(?:es|ic)?|donat\w*|recover\w*|surviv\w*|found (?:alive|safe|home)|returns? home|comes? home|back home|dream|miracle|graduat\w*|volunteers?|neighbou?rs?|gift\w*|thank\w*|heartwarming|hope|first time|comeback|reviv\w*|born|hatch\w*)", re.I)
NOT = re.compile(r"\b(trump|biden|starmer|election|senat\w*|congress|government|policy|tariffs?|war|gaza|israel\w*|ukrain\w*|russia\w*|kill\w*|murder\w*|dead|dies|died|death|shoot\w*|shot|stab\w*|abus\w*|assault\w*|arrest\w*|charged|sentenc\w*|lawsuit|court|police say|stocks?|market|billion|study|research\w*|scientists|report|this week|week in|best of|roundup|newsletter|podcast|quiz|recipe|deals?|shop|gift guide|horoscope|celebrit\w*|actor|actress|singer|nfl|nba|premier league|strippers?|how to|ways to|things to|\d+ (?:best|photos|times|people who))\b", re.I)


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
        if not i.get("time") or not 0 <= NOW - i["time"] < FRESH or not i["link"].startswith("https://"):
            continue
        both = title + " " + desc[:300]
        if NOT.search(title) or (not all_good and (NOT.search(both) or not WARM.search(both))):
            continue
        out.append({"title": title, "desc": desc, "link": i["link"], "source": name, "img": i.get("img") or "", "time": i["time"], "warm": bool(WARM.search(both))})
    return out


def card(c):
    if not c["img"] or len(c["desc"]) < 40:
        try:
            if allowed(c["link"]):
                fill(c)
        except Exception as e:
            print("    ", c["link"], e)
    photo = c.get("img") or ""
    return {"title": shorten_title(c["title"]), "text": shorten(c["desc"], c["title"], 200), "link": c["link"],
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
        found = [i for v in ex.map(read, SOURCES) for i in v]
    seen = {k: v for k, v in old.get("seen", {}).items() if NOW - v < 10 * 86400}
    titles = {k for k in seen}
    fresh = [i for i in found if i["link"] not in titles and i["title"].lower() not in titles]
    fresh.sort(key=lambda i: (i["warm"], i["time"]), reverse=True)
    print("good unseen", len(fresh), "of", len(found))
    pick = []
    for i in fresh:  # three different websites first, then whatever is left
        if len(pick) < 3 and i["source"] not in [p["source"] for p in pick]:
            pick.append(i)
    pick += [i for i in fresh if i not in pick][: 3 - len(pick)]
    for i in pick:
        seen[i["link"]] = seen[i["title"].lower()] = NOW
    cards = [card(i) for i in pick]
    cards += old.get("list", [])[: 3 - len(cards)]  # a quiet hour: what is new, then the newest of the last set
    return {"hour": hour, "list": cards, "seen": seen} if cards else old
