#!/usr/bin/env python3
"""
Reads the pages behind flagged records and proposes the corrected values.

This is the step recheck.py deliberately does not do. recheck.py answers "has
something moved", which is string matching and needs no judgement. This answers
"what did it move to", which needs a page read, and that is the part a model is
actually for.

The rule that makes a proposal trustworthy is the same rule the dataset itself
runs on: nothing is proposed without a verbatim sentence from the page that
supports it. A model that cannot find the new deadline on the page must say so.
A confident guess is worse than a blank, because a blank gets researched and a
guess gets shipped.

Nothing here writes to the dataset. It writes proposals. A person reads the
diff and the evidence, and merges or does not.

  export ANTHROPIC_API_KEY=...
  python3 propose.py                     every flagged record
  python3 propose.py --limit 5           a sample, to see what it costs
  python3 propose.py --state quote-gone  one kind of finding
"""
import argparse, datetime, glob, json, os, re, ssl, sys, time
import urllib.request, urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = os.path.join(HERE, "data", "checks.json")
OUT = os.path.join(HERE, "data", "proposals.json")
API = "https://api.anthropic.com/v1/messages"
# Sonnet is the right tool here: this is scoped extraction with a verbatim
# quote required, and a person reads every proposal before it lands. Set
# PROPOSE_MODEL to claude-opus-5 if a run ever looks unreliable.
MODEL = os.environ.get("PROPOSE_MODEL", "claude-sonnet-5-5")
TODAY = datetime.date.today()
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/125.0 Safari/537.36")

# Only these may ever be proposed. The model does not get to invent a field or
# rewrite prose it was not asked about.
FIELDS = ["deadline", "deadline_iso", "deadline_rounds",
          "feeEU", "feeNonEU", "fee_year", "english", "entry", "ib", "alevel"]

SYSTEM = """You correct one record in a dataset that college counsellors pay for and advise real students from. Being wrong costs a student a year.

You will be given a record's current field values and the text of the page or pages it cites as its source.

Return JSON only, no prose and no code fence:
{"changes":[{"field":"deadline_iso","old":"...","new":"...","quote":"verbatim sentence from the page supporting the new value"}],
 "unresolved":"what you could not settle and why, or empty string",
 "confidence":"high|medium|low"}

Rules that matter more than being helpful:
- Every change MUST carry a quote copied verbatim from the page text given to you. Not paraphrased. If you cannot find a supporting sentence, do not propose that change.
- If the page does not state the new value, return no change for it and say so in "unresolved". A blank gets researched by a person. A guess gets shipped.
- deadline_iso must be YYYY-MM-DD and must be a FUTURE date for the next intake cycle. If the page only gives a day and month with no year, work out the next occurrence after today's date, and say in "unresolved" that you inferred the year.
- Do not change a field you were not asked about. Do not improve wording.
- If the page is an error page, a cookie wall, a search page or otherwise not the programme page, return no changes and say that in "unresolved".
- Use no em dashes."""


def fetch(url, timeout=25):
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "User-Agent": UA, "Accept": "text/html,*/*", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
        raw = r.read(1500000)
        return raw.decode(r.headers.get_content_charset() or "utf-8", "ignore")


def page_text(html, cap=18000):
    html = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>", " ", html)
    txt = re.sub(r"<[^>]+>", " ", html)
    txt = re.sub(r"[ \t\xa0]+", " ", txt)
    txt = re.sub(r"\n\s*\n+", "\n", txt).strip()
    if len(txt) <= cap:
        return txt
    # Keep the regions that mention what we are asking about rather than the
    # first 18k characters, which on a university page is navigation.
    keys = ("deadline", "apply", "application", "closing", "close", "fee", "tuition",
            "intake", "semester", "ib ", "a level", "entry", "requirement")
    keep, low = [], txt.lower()
    for m in re.finditer("|".join(re.escape(k) for k in keys), low):
        keep.append((max(0, m.start() - 600), min(len(txt), m.end() + 1200)))
    if not keep:
        return txt[:cap]
    merged = []
    for a, b in sorted(keep):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out = "\n...\n".join(txt[a:b] for a, b in merged)
    return out[:cap]


def ask(record, pages, key, retries=3):
    body = {
        "model": MODEL,
        "max_tokens": 1200,
        "system": SYSTEM,
        "messages": [{"role": "user", "content":
            "Today is %s.\n\nRECORD %s, %s, %s\n\nCurrent values:\n%s\n\nSOURCE PAGE TEXT:\n%s"
            % (TODAY.isoformat(), record["record_id"], record.get("institution", ""),
               record.get("programme", ""),
               json.dumps({f: record.get(f, "") for f in FIELDS if record.get(f)},
                          indent=1, ensure_ascii=False),
               pages)}],
    }
    data = json.dumps(body).encode()
    req = urllib.request.Request(API, data=data, headers={
        "content-type": "application/json",
        "x-api-key": key,
        "anthropic-version": "2023-06-01"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.load(r)
            text = "".join(b.get("text", "") for b in out.get("content", []))
            text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
            return json.loads(text), out.get("usage", {})
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 529) and attempt < retries - 1:
                time.sleep(4 * (attempt + 1))
                continue
            return {"error": "HTTP %d" % e.code}, {}
        except Exception as e:
            if attempt < retries - 1:
                time.sleep(3)
                continue
            return {"error": type(e).__name__}, {}
    return {"error": "exhausted"}, {}


def load_dataset():
    by_id = {}
    for path in sorted(glob.glob(os.path.join(HERE, "data", "*.json")) +
                       glob.glob(os.path.join(HERE, "data-source", "*.json"))):
        n = os.path.basename(path)[:-5]
        if any(s in n for s in ("visa", "changelog", "index", "routes",
                                "cycles", "revoked", "checks", "proposals")):
            continue
        try:
            rows = json.load(open(path, encoding="utf-8"))
        except Exception:
            continue
        if isinstance(rows, list) and rows and isinstance(rows[0], dict):
            for r in rows:
                if r.get("record_id"):
                    by_id[r["record_id"]] = (path, r)
    return by_id


def source_urls(r, cap=3):
    raw = str(r.get("source_url_you_used") or "")
    urls = []
    for p in re.split(r"\s*[|;]\s*", raw) + [str(r.get("url") or "")]:
        p = p.strip().split(" ")[0].strip()
        if p.startswith("http") and p not in urls:
            urls.append(p)
    return urls[:cap]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--state", default="")
    ap.add_argument("--ids", default="")
    a = ap.parse_args()

    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        sys.exit("ANTHROPIC_API_KEY is not set. Nothing was read and nothing was proposed.")
    if not os.path.exists(CHECKS):
        sys.exit("No data/checks.json. Run recheck.py first.")

    WORTH = ("deadline-past", "quote-gone", "link-dead", "quote-partial")
    flagged = [c for c in json.load(open(CHECKS, encoding="utf-8"))["checks"]
               if c["state"] in WORTH]
    if a.state:
        flagged = [c for c in flagged if c["state"] == a.state]
    if a.ids:
        want = set(x.strip() for x in a.ids.split(","))
        flagged = [c for c in flagged if c["record_id"] in want]
    if a.limit:
        flagged = flagged[:a.limit]

    data = load_dataset()
    proposals, tok_in, tok_out = [], 0, 0

    for i, c in enumerate(flagged, 1):
        rid = c["record_id"]
        if rid not in data:
            continue
        path, rec = data[rid]
        urls = source_urls(rec)
        pages, reached = [], []
        for u in urls:
            try:
                pages.append("### %s\n%s" % (u, page_text(fetch(u))))
                reached.append(u)
            except Exception:
                pass
        sys.stderr.write("[%d/%d] %s %s (%d page(s))\n"
                         % (i, len(flagged), rid, c["state"], len(reached)))
        if not pages:
            proposals.append({"record_id": rid, "country": c["country"], "file": os.path.relpath(path, HERE),
                              "state": c["state"], "institution": c.get("institution", ""),
                              "changes": [], "unresolved":
                              "No source page could be fetched, so nothing could be read. "
                              "This one needs a person to open it.",
                              "confidence": "low", "sources": urls})
            continue

        out, usage = ask(rec, "\n\n".join(pages)[:60000], key)
        tok_in += usage.get("input_tokens", 0)
        tok_out += usage.get("output_tokens", 0)
        if "error" in out:
            proposals.append({"record_id": rid, "country": c["country"], "file": os.path.relpath(path, HERE),
                              "state": c["state"], "institution": c.get("institution", ""),
                              "changes": [], "unresolved": "Model call failed: " + out["error"],
                              "confidence": "low", "sources": reached})
            continue

        # The gate: a change without a verbatim quote from the fetched text is
        # dropped, whatever the model said about it. This is the rule that
        # keeps a confident guess out of a file people advise students from.
        joined = " ".join(pages)
        norm = lambda s: re.sub(r"[^a-z0-9]+", " ", str(s or "").lower()).strip()
        flat = norm(joined)
        kept, dropped = [], []
        for ch in out.get("changes", []):
            if ch.get("field") not in FIELDS:
                dropped.append("%s (field not open to change)" % ch.get("field"))
                continue
            q = norm(ch.get("quote"))
            if len(q) < 20 or q not in flat:
                dropped.append("%s (quote not found verbatim on the page)" % ch.get("field"))
                continue
            ch["old"] = rec.get(ch["field"], "")
            if str(ch["old"]).strip() == str(ch.get("new", "")).strip():
                continue
            kept.append(ch)

        proposals.append({
            "record_id": rid, "country": c["country"], "file": os.path.relpath(path, HERE),
            "state": c["state"], "institution": c.get("institution", ""),
            "programme": c.get("programme", ""), "changes": kept,
            "dropped": dropped,
            "unresolved": out.get("unresolved", ""),
            "confidence": out.get("confidence", ""),
            "sources": reached, "proposed_on": TODAY.isoformat()})
        time.sleep(0.5)

    payload = {"generated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
               "model": MODEL, "considered": len(flagged),
               "with_changes": sum(1 for p in proposals if p["changes"]),
               "tokens": {"input": tok_in, "output": tok_out},
               "proposals": proposals}
    json.dump(payload, open(OUT, "w", encoding="utf-8"), indent=1, ensure_ascii=False)

    print("\nconsidered       : %d" % len(flagged))
    print("with a change    : %d" % payload["with_changes"])
    print("needing a person : %d" % sum(1 for p in proposals if not p["changes"]))
    print("dropped for no verbatim quote: %d"
          % sum(len(p.get("dropped", [])) for p in proposals))
    print("tokens           : %d in, %d out" % (tok_in, tok_out))
    print("-> data/proposals.json")


if __name__ == "__main__":
    main()
