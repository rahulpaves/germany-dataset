#!/usr/bin/env python3
"""
Builds the source-to-data map for Germany: which page backs which data point.

This is the thing Ayush's monitoring proposal needs before anything else can be
built, and it is list number two in his own plan. A fingerprint on a page is
useless until you know which fields that page is responsible for, because that
is what turns "this page changed" into "re-check these four values".

Each source link is also fetched once, because the health of these links is the
number that decides the pilot. A link that already 404s cannot be monitored, it
can only be repaired.

  python3 build_source_map.py            map only, no fetching
  python3 build_source_map.py --live     fetch each link and record its status
"""
import argparse, collections, datetime, json, os, re, ssl, sys
import concurrent.futures as cf
import urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")

# Which record fields a given page is actually responsible for. A programme
# page backs the course facts; a fees page backs money; the chain steps back
# the process. Without this the monitor cannot say what to re-check.
FIELD_GROUPS = [
    ("Entry requirements", ["entry", "ib", "alevel", "cbse", "isc", "india_entry",
                            "us_diploma_gpa", "other", "selection"]),
    ("English requirement", ["english"]),
    ("Deadline", ["deadline", "deadline_iso", "deadline_rounds"]),
    ("Fees", ["feeEU", "feeNonEU", "fee_year", "application_fee"]),
    ("Living costs", ["liveLo", "liveHi"]),
    ("Scholarships", ["scholarships"]),
    ("Visa and application route", ["visa", "apply", "documents_required"]),
    ("Programme facts", ["programme", "degree", "language", "years", "city"]),
    ("Accreditation", ["accreditation", "verified_status"]),
]

HINTS = [("fee", "Fees page"), ("tuition", "Fees page"), ("cost", "Fees page"),
         ("admission", "Admissions page"), ("apply", "Admissions page"),
         ("bewerb", "Admissions page"), ("deadline", "Deadlines page"),
         ("visa", "Visa guidance"), ("scholarship", "Scholarships page"),
         ("studiengang", "Programme page"), ("course", "Programme page"),
         ("programme", "Programme page"), ("program", "Programme page")]


def page_type(url):
    low = url.lower()
    for key, label in HINTS:
        if key in low:
            return label
    return "Institution or programme page"


def split_urls(raw):
    out = []
    for p in re.split(r"\s*[|;]\s*", str(raw or "")):
        p = p.strip().split(" ")[0].strip().rstrip(").,")
        if p.startswith("http") and p not in out:
            out.append(p)
    return out


def head(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,*/*"})
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as r:
            return url, str(r.status), "live"
    except urllib.error.HTTPError as e:
        kind = "blocked to robots" if e.code in (401, 403, 429) else "DEAD"
        return url, str(e.code), kind
    except Exception as e:
        return url, type(e).__name__, "unreachable"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true")
    a = ap.parse_args()

    progs = json.load(open(os.path.join(HERE, "data", "germany.json"), encoding="utf-8"))
    visa = json.load(open(os.path.join(HERE, "data", "germany-visa.json"), encoding="utf-8"))

    # url -> what it backs
    src = collections.OrderedDict()

    def add(url, kind, backs, datapoints, quote, checked, ref):
        e = src.setdefault(url, {"url": url, "page_type": kind, "backs": [],
                                 "datapoints": set(), "quote": "", "checked": checked,
                                 "refs": []})
        e["backs"].append(backs)
        e["datapoints"].update(datapoints)
        e["refs"].append(ref)
        if quote and not e["quote"]:
            e["quote"] = quote

    for r in progs:
        present = []
        for label, keys in FIELD_GROUPS:
            if any(str(r.get(k, "")).strip() for k in keys):
                present.append(label)
        who = "%s, %s" % (r.get("institution", ""), r.get("programme", ""))
        urls = split_urls(r.get("source_url_you_used")) or split_urls(r.get("url"))
        for u in urls:
            add(u, page_type(u), who, present, r.get("exact_quote", ""),
                r.get("date_checked", ""), r["record_id"])

    for s in visa:
        add(s.get("source_url", ""), "Visa or application step",
            "Germany application chain, step %s: %s" % (s.get("step_no"), s.get("title", "")),
            ["Visa and application route"], s.get("exact_quote", ""),
            s.get("date_checked", ""), "chain-%s" % s.get("step_no"))
    src.pop("", None)

    rows = list(src.values())
    for r in rows:
        r["datapoints"] = ", ".join(sorted(r["datapoints"]))
        r["records"] = len(r["refs"])
        r["example_record"] = r["refs"][0]
        r["backs_example"] = r["backs"][0]

    if a.live:
        sys.stderr.write("checking %d links...\n" % len(rows))
        status = {}
        with cf.ThreadPoolExecutor(8) as ex:
            for url, code, kind in ex.map(head, [r["url"] for r in rows]):
                status[url] = (code, kind)
        for r in rows:
            r["http"], r["link_state"] = status.get(r["url"], ("", ""))
    else:
        for r in rows:
            r["http"], r["link_state"] = "", "not checked"

    rows.sort(key=lambda r: (-r["records"], r["url"]))
    out = os.path.join(HERE, "review", "germany-source-map.json")
    if not os.path.isdir(os.path.dirname(out)):
        os.makedirs(os.path.dirname(out))
    json.dump({"generated": datetime.date.today().isoformat(),
               "sources": len(rows), "programmes": len(progs),
               "chain_steps": len(visa), "rows": rows},
              open(out, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    print("sources mapped : %d" % len(rows))
    print("covering       : %d programmes and %d chain steps" % (len(progs), len(visa)))
    if a.live:
        c = collections.Counter(r["link_state"] for r in rows)
        for k, v in c.most_common():
            print("   %-20s %3d  (%d%%)" % (k, v, round(100 * v / len(rows))))
    print("-> review/germany-source-map.json")


if __name__ == "__main__":
    main()
