import good
a = good.good({})
a["hour"] = ""
b = good.good(a)
for s in (a, b):
    print("##", *[f'{c["source"]} | {c["title"]} | {c["text"][:60]} | photo {bool(c["photo"])}' for c in s["list"]], sep="\n## ")
for i in sum(map(good.read, good.SOURCES), []):
    print("##pool", i["source"], "|", i["title"][:100])
