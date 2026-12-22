"""Turns the chosen stories into the page."""
import html
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

e = html.escape
LONDON = ZoneInfo("Europe/London")


def clock(t):
    return datetime.fromtimestamp(t, LONDON).strftime("%-d %b, %H:%M") if t else ""


def https(u):
    return "https://" + u[7:] if u.startswith("http://") else u


def badge(name, logos):
    icon = logos.get(name, "")
    return f'<img class="logo" src="{e(https(icon))}" alt="{e(name)}" title="{e(name)}" referrerpolicy="no-referrer">' if icon else f"<b>{e(name)}</b>"


def running(sec, logos):
    if not sec["news"]:
        return ""
    ar = sec["lang"] == "ar"
    rows = "".join(f'<li><a href="{e(s["link"])}">{badge(s["src"], logos)}<span class="t" title="{e(s["title"])}">{e(s["title"])}</span><time data-t="{int(s["time"])}" data-short>{clock(s["time"])}</time></a></li>' for s in sec["news"])
    return (f'<div class="now"><h3><i></i>{e(sec["latest"]["title"])}<button type="button" class="hold" aria-pressed="false" aria-label="{"إيقاف الحركة" if ar else "Pause"}"><svg viewBox="0 0 24 24" aria-hidden="true"><path class="ii" d="M9 6v12M15 6v12"/><path class="go" d="M9 6l9 6-9 6z"/></svg></button></h3>'
            f'<div class="roll"><ul tabindex="0" aria-label="{e(sec["latest"]["title"])}">{rows}</ul><div class="bar" aria-hidden="true"><b></b></div></div></div>')


def item(s, key, first, ar, logos, shorten):
    who = badge(s["src"], logos)
    label = ("خاص" if ar else "Exclusive") if s["excl"] else ""
    extra = " · ".join(x for x in (("رأي" if ar else "Opinion") if s["opinion"] else "", s["tag"]) if x)
    pic = f'<img class="pic" src="{e(https(s["img"]))}" alt="" referrerpolicy="no-referrer"{"" if first else " loading=lazy"}>' if s["img"] else ""
    also = f'<small>{"أيضاً في" if ar else "Also in"} {e(("، " if ar else ", ").join(s["also"]))}</small>' if s["also"] else ""
    text = shorten(s["desc"] or "", s["title"])
    text = e(text, False) if text else ("لا ملخص من الموقع لهذا الخبر." if ar else "The site gives no summary for this one.")
    return (f'<li{(" class=top" if s["w"] >= 640 or not s["img"] else ' class="top small"') if first else ""}><div class="src">{who}{f"<em>{label}</em>" if label else ""}<span>'
            + (f'<time data-t="{int(s["time"])}">{clock(s["time"])}</time>' if s["time"] else "") + (f" · {e(extra)}" if extra else "") + "</span></div>"
            f'<button type="button" aria-expanded="false" aria-controls="{key}" aria-label="{"ملخص: " if ar else "Summary: "}{e(s["title"])}"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 9.5l6 6 6-6"/></svg></button>'
            f'<a href="{e(s["link"])}"><span><h3>{e(s["title"])}</h3>{also}</span>{pic}</a><p id="{key}" hidden>{text}</p></li>')


def render(data, status, now, shorten, logos, live):
    secs, nav = {}, []
    for sec in data:
        ar, k = sec["lang"] == "ar", sec["id"]
        note = f'<span>{e(sec["note"])}</span>' if sec.get("note") else ""
        body = "\n".join(item(s, f"{k}{n}", n == 0, ar, logos, shorten) for n, s in enumerate(sec["stories"]))
        body = f"<ul>\n{body}\n</ul>" if body else f'<p class="none">{"لا أخبار جديدة حالياً." if ar else "Nothing new here right now."}</p>'
        secs[k] = (f'<section id="{k}"{" lang=ar dir=rtl" if ar else ""} style="--c:var(--{sec.get("color", k)})"><h2>{e(sec["title"])}{note}</h2>{running(sec, logos)}{body}</section>')
        if sec["tab"]:
            nav.append(f'<a href="#{k}" style="--c:var(--{k})"{" lang=ar" if ar else ""}><i></i>{e(sec["tab"])}</a>')
    titles = {s["id"]: s["tab"] or s["title"] for s in data}
    rows = "".join(f'<li><bdi>{e(s["src"])}</bdi> ({e(titles[s["sec"]])}): ' + ("working" if not s["err"] else (f'not answering, last read {clock(s["ok"])}' if s["ok"] else "not answering")) + "</li>" for s in status)
    # On a wide screen each block is a column, so a section is never cut in two.
    blocks = "\n".join('<div class="g">' + "\n".join(secs.pop(k) for k in g if k in secs) + "</div>" for g in (("world", "arab"), ("us", "uk"), tuple(s["id"] for s in data)))
    out = (Path(__file__).parent / "template.html").read_text("utf-8")
    for a, b in (("%SECTIONS%", blocks), ("%NAV%", "".join(nav)), ("%LIVE%", json.dumps(live, ensure_ascii=False).replace("<", "\\u003c")), ("%SOURCES%", rows), ("%STAMP%", str(int(now))), ("%CLOCK%", clock(now))):
        out = out.replace(a, b)
    return out
