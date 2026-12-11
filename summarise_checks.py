#!/usr/bin/env python3
"""
Turns data/checks.json into the markdown that goes in the nightly issue.

Written for someone reading it on a phone at breakfast, so it leads with what
to do rather than with how many things there are. Records sharing a deadline
are grouped: 1,131 UK courses all closing on 13 January is one line, not 1,131,
and a list nobody can scroll is a list nobody reads.
"""
import collections, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = os.path.join(HERE, "data", "checks.json")
SITE = "https://germany.pavetheway.ai/check.html"

# Order matters: this is the order a person should work in, not alphabetical.
ACTIONABLE = [
    ("deadline-past", "Closed deadline still shown as the next one",
     "The record is telling a counsellor to work to a date that has gone. Needs the new cycle's date."),
    ("quote-gone", "The sentence we verified is no longer on the page",
     "The page changed under us. The fact behind it may have moved."),
    ("link-dead", "Source page is gone",
     "The record cannot be checked by anyone, including the buyer."),
    ("deadline-rolled", "Annual deadline needs its year rolled",
     "Day and month are still right. This is arithmetic, not research."),
    ("quote-partial", "Part of the quote has moved",
     "Worth a look, usually a reworded page rather than a changed fact."),
    ("deadline-near", "Closing within 30 days",
     "Not a defect. Worth knowing before a counsellor asks."),
]
FYI = ["blocked", "unreachable", "no-source", "deadline-unparseable"]


def main():
    if not os.path.exists(CHECKS):
        print("No data/checks.json yet.")
        return
    d = json.load(open(CHECKS, encoding="utf-8"))
    checks = d.get("checks", [])
    changed = set(d.get("changed_since_last_run", []))
    by = collections.defaultdict(list)
    for c in checks:
        by[c["state"]].append(c)

    out = []
    out.append("Run %s against %s records. **%d findings**, %d changed since the run before.\n"
               % (d.get("generated", "")[:16].replace("T", " "),
                  d.get("total_records", "?"), len(checks), len(changed)))
    out.append("Dashboard: %s\n" % SITE)

    did = False
    for state, title, why in ACTIONABLE:
        rows = by.get(state, [])
        if not rows:
            continue
        did = True
        fresh = sum(1 for r in rows if r["record_id"] in changed)
        out.append("\n## %s — %d%s\n" % (title, len(rows),
                                         (", %d new" % fresh) if fresh else ""))
        out.append("_%s_\n" % why)

        # group by the thing they share, so one event is one line
        groups = collections.defaultdict(list)
        for r in rows:
            key = (r.get("country", ""), r.get("institution", "")[:40], r.get("detail", ""))
            groups[key].append(r)
        shown = 0
        for (country, inst, detail), g in sorted(groups.items(), key=lambda x: -len(x[1])):
            if shown >= 14:
                out.append("\n_...and %d more groups, see the dashboard._\n"
                           % (len(groups) - shown))
                break
            ids = ", ".join(r["record_id"] for r in g[:3])
            more = (" +%d more" % (len(g) - 3)) if len(g) > 3 else ""
            sug = g[0].get("suggest")
            out.append("- **%s** (%s) %s%s — %s%s  \n  [open](%s?id=%s)"
                       % (inst or "(no institution)", country, ids, more, detail,
                          ("  → suggested **%s**" % sug) if sug else "",
                          SITE, g[0]["record_id"]))
            shown += 1

    fyi = [(s, len(by[s])) for s in FYI if by.get(s)]
    if fyi:
        out.append("\n## Could not be settled automatically\n")
        out.append(", ".join("%d %s" % (n, s) for s, n in fyi) +
                   ". A site refusing an automated request is its bot filter, "
                   "not a dead page, so only a person can settle these.\n")

    ok = len(by.get("ok", [])) + len(by.get("live-no-quote", []))
    if ok:
        out.append("\n%d records passed their check this run.\n" % ok)
    if not did:
        out.append("\nNothing actionable. Everything checked is holding.\n")

    sys.stdout.write("\n".join(out))


if __name__ == "__main__":
    main()
