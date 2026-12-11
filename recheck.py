#!/usr/bin/env python3
"""
Re-checks records against the pages they came from.

Three jobs, cheapest first, because the cheap one is also the most valuable.

  1. DATE ARITHMETIC, no network. A record whose deadline_iso is in the past is
     telling a counsellor that a closed date is the next one. On 11 December
     2026 that was true of 289 records. This needs no fetch and runs on every
     record every time.

  2. LINK LIVENESS. The source URL still has to resolve. University sites
     restructure constantly and a dead source is a record nobody can check.

  3. QUOTE DRIFT. Where a record carries exact_quote, that quote is an
     assertion about what the page said. If the sentence is gone, the page has
     changed under us. This is the only honest automated signal that a FACT
     moved, as opposed to the page merely still existing.

What this deliberately does NOT do is rewrite the data. A scraper that edits a
deadline because a page changed is how you ship 3,000 wrong records in one
night. It detects and proposes; a person decides.

Usage:
  python3 recheck.py --dates-only            every record, no network, seconds
  python3 recheck.py --slice 0/7             one seventh of the network checks
  python3 recheck.py --country india         one country
  python3 recheck.py --ids IN-001,IN-002     named records
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, sys, time
import concurrent.futures as cf
import urllib.request, urllib.error, ssl
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "checks.json")
TODAY = datetime.date.today()
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")
SKIP = ("visa", "changelog", "index", "routes", "cycles", "revoked", "checks")


def load_records():
    out = []
    paths = sorted(glob.glob(os.path.join(HERE, "data", "*.json")) +
                   glob.glob(os.path.join(HERE, "data-source", "*.json")))
    for path in paths:
        name = os.path.basename(path)[:-5]
        if any(s in name for s in SKIP):
            continue
        try:
            rows = json.load(open(path, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            continue
        for r in rows:
            if r.get("record_id"):
                out.append((name, r))
    return out


def norm(s):
    """Compare text the way a reader would, not the way a byte stream does.
    Whitespace, case, curly quotes and non-breaking spaces all change without
    the meaning changing, and every one of them would otherwise read as drift."""
    s = str(s or "")
    for a, b in ((" ", " "), ("‘", "'"), ("’", "'"),
                 ("“", '"'), ("”", '"'), ("–", "-"), ("—", "-")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def quote_fragments(quote):
    """A stored quote often joins two sentences with ' | ' and sometimes elides
    with '[...]'. Check the pieces, not the join, or every stitched quote reads
    as drift the moment either half moves."""
    parts = re.split(r"\s*\|\s*|\[\.\.\.\]|…", str(quote or ""))
    return [p for p in (norm(x) for x in parts) if len(p) >= 25]


def fetch(url, timeout=25):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "text/html,*/*", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        raw = r.read(1500000)
        enc = r.headers.get_content_charset() or "utf-8"
        return r.status, raw.decode(enc, "ignore")


def strip_html(html):
    html = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", html)
    return re.sub(r"<[^>]+>", " ", html)


def source_urls(r, cap=4):
    """Every source on the record, not just the first.

    A verified record often cites several pages, because the deadline, the fee
    and the IB rule live in different places. Krea's IN-005 names six. Checking
    only the first made every such record report its quote as gone, which is
    the checker crying wolf on exactly the records that were researched best.
    Capped, because a record citing six pages does not need six fetches a week
    to tell us whether it has moved."""
    raw = str(r.get("source_url_you_used") or "")
    parts = re.split(r"\s*[|;]\s*", raw)
    urls = []
    for p in parts + [str(r.get("url") or "")]:
        p = p.strip()
        # agents sometimes append a note after the URL: "https://x (S1 2027)"
        p = p.split(" ")[0].strip()
        if p.startswith("http") and p not in urls:
            urls.append(p)
    return urls[:cap]


def source_url(r):
    u = source_urls(r, cap=1)
    return u[0] if u else ""


def check_dates(slug, r):
    """No network. Returns a finding dict or None."""
    iso = str(r.get("deadline_iso", "")).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", iso):
        return None
    try:
        d = datetime.date.fromisoformat(iso)
    except ValueError:
        return {"state": "deadline-unparseable", "detail": iso}
    days = (d - TODAY).days
    if days < 0:
        # An annual deadline that has rolled is a different, much safer problem
        # than one that has genuinely lapsed: the day and month are still right,
        # only the year is stale, and that is arithmetic rather than research.
        #
        # The tell is in how the record states the deadline. "13 January" names
        # a date that recurs; "15 January 2026" names one that happened. Oxford
        # and Cambridge close on 15 October every year, so filing 46 Oxbridge
        # records under "needs research" buries the handful that genuinely do.
        txt = str(r.get("deadline", ""))
        says_year = bool(re.search(r"\b20\d{2}\b", txt))
        says_recurring = bool(re.search(r"\b(each|every|annual|recurs?)\b", txt, re.I))
        annual = (str(r.get("application_deadline_type", "")) == "month_day_annual"
                  or says_recurring
                  or (bool(txt.strip()) and not says_year))
        return {"state": "deadline-rolled" if annual else "deadline-past",
                "detail": iso + " was " + str(abs(days)) + " days ago"
                          + (", and the record states it without a year, so it recurs"
                             if annual and not says_recurring else ""),
                "suggest": ("%d-%02d-%02d" % (d.year + 1, d.month, d.day)) if annual else ""}
    if days <= 30:
        return {"state": "deadline-near", "detail": iso + ", " + str(days) + " days away"}
    return None


def check_live(slug, r):
    urls = source_urls(r)
    base = {"record_id": r["record_id"], "country": slug,
            "url": urls[0] if urls else "",
            "institution": r.get("institution", ""),
            "programme": r.get("programme", ""),
            "checked": TODAY.isoformat()}
    if not urls:
        base.update(state="no-source", detail="no usable source URL on the record")
        return base

    text, reached, codes = "", 0, []
    for u in urls:
        try:
            status, html = fetch(u)
            codes.append(str(status))
            if status < 400:
                reached += 1
                text += " " + norm(strip_html(html))
        except urllib.error.HTTPError as e:
            codes.append(str(e.code))
        except Exception as e:
            codes.append(type(e).__name__[:12])

    if reached == 0:
        # 403 and 429 are bot filters, not dead pages. Calling those dead sends
        # a person to check a page that is fine, and they stop trusting the list.
        blocked = any(c in ("401", "403", "429") for c in codes)
        base.update(state=("blocked" if blocked else "link-dead"),
                    detail="no source reachable (%s)" % ", ".join(codes))
        return base

    frags = quote_fragments(r.get("exact_quote"))
    if not frags:
        base.update(state="live-no-quote",
                    detail="%d of %d source(s) live; record carries no quote to test"
                           % (reached, len(urls)))
        return base
    hit = sum(1 for f in frags if f in text)
    tail = " across %d of %d source(s)" % (reached, len(urls))
    if hit == 0:
        base.update(state="quote-gone",
                    detail="none of %d quoted fragment(s) found%s" % (len(frags), tail))
    elif hit < len(frags):
        base.update(state="quote-partial",
                    detail="%d of %d quoted fragments still present%s" % (hit, len(frags), tail))
    else:
        base.update(state="ok", detail="source live, quote intact" + tail)
    return base


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dates-only", action="store_true")
    ap.add_argument("--slice", default="")
    ap.add_argument("--country", default="")
    ap.add_argument("--ids", default="")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    records = load_records()
    if a.country:
        records = [(s, r) for s, r in records if s == a.country]
    if a.ids:
        want = set(x.strip() for x in a.ids.split(","))
        records = [(s, r) for s, r in records if r["record_id"] in want]

    prev = {}
    if os.path.exists(OUT):
        try:
            prev = dict((c["record_id"], c) for c in json.load(open(OUT))["checks"])
        except Exception:
            prev = {}

    results = {}
    for slug, r in records:
        d = check_dates(slug, r)
        if d:
            row = {"record_id": r["record_id"], "country": slug,
                   "institution": r.get("institution", ""),
                   "programme": r.get("programme", ""),
                   "url": source_url(r), "checked": TODAY.isoformat()}
            row.update(d)
            results[r["record_id"]] = row

    if not a.dates_only:
        net = records
        if a.slice:
            i, n = (int(x) for x in a.slice.split("/"))
            # Slice on a hash of the id so a record lands in the same bucket
            # every run, rather than shifting every time the file grows.
            net = [(s, r) for s, r in net
                   if int(hashlib.sha1(r["record_id"].encode()).hexdigest(), 16) % n == i]
        if a.limit:
            net = net[:a.limit]
        sys.stderr.write("network-checking %d of %d records\n" % (len(net), len(records)))

        # One worker per host, serialised within it: eight parallel fetches at
        # the same university is rude and gets the whole run rate-limited.
        byhost = collections.defaultdict(list)
        for s, r in net:
            byhost[urlparse(source_url(r)).netloc].append((s, r))

        def run_host(items):
            out = []
            for s, r in items:
                out.append(check_live(s, r))
                time.sleep(0.4)
            return out

        with cf.ThreadPoolExecutor(a.workers) as ex:
            for batch in ex.map(run_host, list(byhost.values())):
                for c in batch:
                    rid = c["record_id"]
                    # A live finding outranks a date note on the same record,
                    # but an "ok" must not erase one.
                    if c["state"] != "ok" or rid not in results:
                        merged = dict(results.get(rid, {}))
                        merged.update(c)
                        results[rid] = merged

    checks = sorted(results.values(), key=lambda c: (c["country"], c["record_id"]))
    changed = [c for c in checks
               if prev.get(c["record_id"], {}).get("state") != c["state"]]

    payload = {
        "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "total_records": len(records),
        "counts": dict(collections.Counter(c["state"] for c in checks)),
        "changed_since_last_run": [c["record_id"] for c in changed],
        "checks": checks,
    }
    if not os.path.isdir(os.path.dirname(OUT)):
        os.makedirs(os.path.dirname(OUT))
    json.dump(payload, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    print("records considered : %d" % len(records))
    print("findings written   : %d  -> data/checks.json" % len(checks))
    for k, v in sorted(payload["counts"].items(), key=lambda x: -x[1]):
        print("   %5d  %s" % (v, k))
    print("changed since last run: %d" % len(changed))


if __name__ == "__main__":
    main()
