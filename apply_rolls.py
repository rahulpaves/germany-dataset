#!/usr/bin/env python3
"""
Applies the one class of fix that is safe to automate: rolling the year on a
deadline the record itself states without a year.

Why only this one. A record that says "13 January" and carries deadline_iso
2026-01-13 is not wrong about the date, it is wrong about which January. Moving
it to 2027-01-13 is arithmetic on what the record already says, and it can be
checked by reading the record alone.

Everything else the checker finds needs a person. A deadline that has genuinely
lapsed needs the new cycle's date, which is on a page somebody has to read. A
quote that has gone needs judgement about whether the fact moved or the page was
reworded. A scraper that guesses at those is how you ship 3,000 wrong records
in one night, and the whole product is the promise that we do not.

  python3 apply_rolls.py            show what would change, write nothing
  python3 apply_rolls.py --write    apply, and update date_checked notes
"""
import argparse, datetime, glob, json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKS = os.path.join(HERE, "data", "checks.json")
TODAY = datetime.date.today()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()

    if not os.path.exists(CHECKS):
        sys.exit("No data/checks.json. Run recheck.py first.")
    checks = json.load(open(CHECKS, encoding="utf-8"))["checks"]
    rolls = dict((c["record_id"], c) for c in checks
                 if c["state"] == "deadline-rolled" and c.get("suggest"))
    if not rolls:
        print("Nothing to roll.")
        return

    paths = sorted(glob.glob(os.path.join(HERE, "data", "*.json")) +
                   glob.glob(os.path.join(HERE, "data-source", "*.json")))
    total, touched_files = 0, []
    for path in paths:
        name = os.path.basename(path)
        if any(s in name for s in ("visa", "changelog", "index", "routes",
                                   "cycles", "revoked", "checks")):
            continue
        try:
            rows = json.load(open(path, encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
            continue

        n = 0
        for r in rows:
            c = rolls.get(r.get("record_id"))
            if not c:
                continue
            old, new = r.get("deadline_iso", ""), c["suggest"]
            if old == new:
                continue
            r["deadline_iso"] = new
            # Leave a trail in the record itself. A silent change is
            # indistinguishable from a mistake six months later.
            note = ("Sortable deadline rolled %s to %s by the automated check on %s; "
                    "the record states this deadline without a year, so it recurs. "
                    "The day and month are unchanged." % (old, new, TODAY.isoformat()))
            prev = str(r.get("corrected_value_if_any", "")).strip()
            r["corrected_value_if_any"] = (prev + " " + note).strip() if prev else note
            n += 1
            if total < 10:
                print("  %-9s %-34s %s -> %s" % (r["record_id"],
                                                 str(r.get("institution", ""))[:32], old, new))
            total += 1
        if n:
            touched_files.append((path, n))
            if a.write:
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(rows, f, indent=2, ensure_ascii=False)

    if total > 10:
        print("  ...and %d more" % (total - 10))
    print()
    for p, n in touched_files:
        print("  %-34s %d record(s)" % (os.path.relpath(p, HERE), n))
    print("\n%d record(s) %s" % (total, "updated" if a.write else "would change"))
    if not a.write:
        print("Dry run. Re-run with --write to apply.")
    else:
        print("Now run: python3 build_gate.py && python3 check_claims.py")


if __name__ == "__main__":
    main()
