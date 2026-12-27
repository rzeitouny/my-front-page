import good, time, re
from collect import read_feed, fetch
extra=["https://www.sunnyskyz.com/rss.php","https://www.sunnyskyz.com/feed","https://www.sunnyskyz.com/rss","https://www.godtube.com/rss/godtube-blog.xml","https://www.today.com/news/good-news","https://www.goodmorningamerica.com/GMA/good-news",
 "https://www.washingtonpost.com/arcio/rss/category/lifestyle/inspired-life/","https://feeds.washingtonpost.com/rss/lifestyle/inspired-life","https://www.goodnewsnetwork.org/robots.txt","https://www.sunnyskyz.com/robots.txt","https://www.theguardian.com/lifeandstyle/series/kindness-of-strangers/rss",
 "https://www.theguardian.com/world/series/the-upside/rss","https://fox8.com/news/positively-cleveland/feed/","https://www.kxan.com/news/good-news/feed/","https://www.wkrn.com/good-news/feed/","https://wgntv.com/news/positively-chicago/feed/","https://www.ktvu.com/tag/good-news.rss",
 "https://www.gnewsroom.com/feed/","https://www.boredpanda.com/feed/","https://www.tanksgoodnews.com/feed/","https://www.sunnyskyz.com/good-news"]
for n,u,a in good.SOURCES+[(x,x,0) for x in extra]:
    try:
        if "robots" in u or u.endswith("sunnyskyz.com/good-news"):
            t=fetch(u).decode("utf-8","replace"); print("##",u,re.findall(r'[^"\s]*(?:rss|feed)[^"\s<]*',t)[:6] if "robots" not in u else t[:200]); continue
        it=read_feed(u); ages=[(time.time()-i["time"])/3600 for i in it if i.get("time")]
        print("##",n,len(it),"timed",len(ages),"under72h",sum(x<72 for x in ages))
        for i in [i for i in it if i.get("time") and time.time()-i["time"]<72*3600][:4]: print("    ",i["title"][:90])
    except Exception as e: print("##",n,e)
