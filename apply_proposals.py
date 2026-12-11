#!/usr/bin/env python3
"""
Writes approved proposals into the dataset, and prints the PR body a reviewer
reads before deciding.

Run by the workflow on a branch, never on main. The pull request is the
double-check: the diff shows every old and new value, the body shows the quote
each one rests on, and merging is the approval. Nothing reaches the live file
without a person pressing merge.

  python3 apply_proposals.py              dry run, prints the PR body
  python3 apply_proposals.py --write      applies to the data files
"""
import argparse, datetime, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROPS = os.path.join(HERE, "data", "proposals.json")
TODAY = datetime.date.today()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--body", default="")
    a = ap.parse_args()

    if not os.path.exists(PROPS):
        sys.exit("No data/proposals.json. Run propose.py first.")
    doc = json.load(open(PROPS, encoding="utf-8"))
    props = [p for p in doc["proposals"] if p.get("changes")]
    if not props:
        print("No proposals carry a change.")
        return

    byfile = {}
    for p in props:
        byfile.setdefault(p["file"], []).append(p)

    applied = 0
    for rel, items in byfile.items():
        path = os.path.join(HERE, rel)
        rows = json.load(open(path, encoding="utf-8"))
        index = dict((r.get("record_id"), r) for r in rows)
        for p in items:
            r = index.get(p["record_id"])
            if not r:
                continue
            for ch in p["changes"]:
                r[ch["field"]] = ch["new"]
                applied += 1
            # The record carries its own history. A field that changed without
            # saying so is indistinguishable from a field that was always wrong.
            note = ("%s: %s updated from the source page by the scheduled check, "
                    "reviewed before merge." % (TODAY.isoformat(),
                                                ", ".join(c["field"] for c in p["changes"])))
            prev = str(r.get("corrected_value_if_any", "")).strip()
            r["corrected_value_if_any"] = (prev + " " + note).strip() if prev else note
            r["date_checked"] = TODAY.strftime("%-d %B %Y") if os.name != "nt" else TODAY.isoformat()
        if a.write:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(rows, f, indent=2, ensure_ascii=False)

    lines = []
    lines.append("Found by the scheduled check, read from each record's own source page, "
                 "and proposed by %s. **Nothing is live until this merges.**\n" % doc.get("model", "the model"))
    lines.append("%d record(s) with a proposed change, across %d file(s). "
                 "%d flagged record(s) could not be settled from the page and are left alone.\n"
                 % (len(props), len(byfile), doc.get("considered", 0) - len(props)))
    lines.append("### What to check\n")
    lines.append("Each change below carries the sentence it rests on, copied from the page. "
                 "Read the quote, not the number. If the quote supports the new value, the "
                 "change is good. If it does not, close this and the record stays as it was.\n")

    for p in sorted(props, key=lambda x: (x["country"], x["record_id"])):
        lines.append("\n---\n\n**%s** &middot; %s &middot; %s  \n_%s_  \n%s\n"
                     % (p["record_id"], p["country"], p.get("institution", ""),
                        p.get("programme", "")[:90],
                        " ".join("<%s>" % u for u in p.get("sources", [])[:2])))
        for ch in p["changes"]:
            lines.append("- `%s`  \n  was: `%s`  \n  now: `%s`  \n  > %s\n"
                         % (ch["field"], str(ch.get("old", ""))[:200],
                            str(ch.get("new", ""))[:200], str(ch.get("quote", ""))[:300]))
        if p.get("unresolved"):
            lines.append("  \n  _Left unresolved:_ %s\n" % p["unresolved"][:300])
        if p.get("dropped"):
            lines.append("  \n  _Dropped for having no verbatim quote:_ %s\n"
                         % ", ".join(p["dropped"])[:200])

    unresolved = [p for p in doc["proposals"] if not p.get("changes")]
    if unresolved:
        lines.append("\n---\n\n### Could not be settled from the page (%d)\n" % len(unresolved))
        lines.append("These stay as they are and need someone to open them.\n")
        for p in unresolved[:25]:
            lines.append("- `%s` %s — %s" % (p["record_id"], p.get("institution", "")[:40],
                                             (p.get("unresolved") or "no reason given")[:140]))
        if len(unresolved) > 25:
            lines.append("- ...and %d more, see the checks dashboard." % (len(unresolved) - 25))

    body = "\n".join(lines)
    if a.body:
        open(a.body, "w", encoding="utf-8").write(body)
    else:
        print(body)
    sys.stderr.write("\n%d field change(s) across %d record(s) %s\n"
                     % (applied, len(props), "applied" if a.write else "would apply"))


if __name__ == "__main__":
    main()
