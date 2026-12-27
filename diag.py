import re
from collect import fetch
t = fetch("https://www.sunnyskyz.com/good-news").decode("utf-8", "replace")
l = list(dict.fromkeys(re.findall(r'href=["\']([^"\']*/good-news/\d+/[^"\']+)', t)))
print("##", len(l), l[:8])
p = fetch("https://www.sunnyskyz.com" + l[0] if l[0].startswith("/") else l[0]).decode("utf-8", "replace")
print(re.findall(r'<meta[^>]+(?:og:|description|published)[^>]*>', p)[:8])
print(fetch("https://www.sunnyskyz.com/rss_tebow.php")[:600])
