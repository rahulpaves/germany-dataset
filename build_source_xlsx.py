#!/usr/bin/env python3
"""Turns review/germany-source-map.json into the workbook that goes to Ayush."""
import json, os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "review", "germany-source-map.json")
OUT = os.path.join(HERE, "review", "Germany-source-map.xlsx")

F = "Arial"; INK = "1F2937"; BLUE = "2B50E8"
HDR = PatternFill("solid", fgColor="1F2937")
BAND = PatternFill("solid", fgColor="F4F6FA")
RED = PatternFill("solid", fgColor="F8DEE3")
AMB = PatternFill("solid", fgColor="FDF0DC")
GRN = PatternFill("solid", fgColor="E4F1EC")
T = Side(style="thin", color="DFE3EA"); BOX = Border(left=T, right=T, top=T, bottom=T)

doc = json.load(open(SRC, encoding="utf-8"))
rows = doc["rows"]
wb = Workbook()

# ---------------------------------------------------------------- read me
ws = wb.active; ws.title = "Read me"; ws.sheet_view.showGridLines = False
for c, w in zip("ABC", (3, 24, 104)):
    ws.column_dimensions[c].width = w
t = ws.cell(row=2, column=2, value="Germany: where every data point comes from")
t.font = Font(name=F, size=19, bold=True, color=INK)
s = ws.cell(row=3, column=2,
            value=("%d source pages behind %d programmes and the %d step application and visa "
                   "chain. Each row is one page, what it is responsible for, and whether it still "
                   "opens today. Checked %s."
                   % (doc["sources"], doc["programmes"], doc["chain_steps"], doc["generated"])))
s.font = Font(name=F, size=11, color="42506B"); s.alignment = Alignment(wrap_text=True, vertical="top")
ws.merge_cells("B3:C3"); ws.row_dimensions[3].height = 34

def say(r, label, text, fill=None):
    a = ws.cell(row=r, column=2, value=label)
    a.font = Font(name=F, size=10, bold=True, color=INK)
    a.alignment = Alignment(vertical="top", wrap_text=True)
    b = ws.cell(row=r, column=3, value=text)
    b.font = Font(name=F, size=10, color=INK)
    b.alignment = Alignment(vertical="top", wrap_text=True)
    if fill: a.fill = fill; b.fill = fill
    ws.row_dimensions[r].height = 13 * (1 + len(text) // 100)
    return r + 1

r = 6
r = say(r, "What this is for", "The map from a page to the fields it backs. A monitor that knows a page changed still cannot act until it knows which values that page is responsible for, so this is the piece that turns a changed page into a short list of fields to re-check.")
r += 1
r = say(r, "Columns that matter", "'Data points backed' is the list of fields this page is responsible for. 'Records' is how many programmes depend on it, so a page backing 12 records is worth watching more closely than one backing 1.")
r += 1
r = say(r, "Link health, checked today", "%d of %d open normally. %d refuse an automated request, which is a bot filter rather than a dead page and needs a browser-based reader. %d are genuinely gone and need a person to find the new address before any monitor can watch them."
        % (sum(1 for x in rows if x["link_state"] == "live"), len(rows),
           sum(1 for x in rows if x["link_state"] == "blocked to robots"),
           sum(1 for x in rows if x["link_state"] == "DEAD")), fill=GRN)
r += 1
r = say(r, "How Germany compares", "Germany was researched page by page and 90 percent of its links still work. The UK set, which was compiled in bulk, measured 51 percent live, 22 percent blocked and 27 percent already dead. The difference is how each was built, and it is worth knowing before choosing where a pilot starts.", fill=AMB)
r += 1
r = say(r, "Quotes", "Where a quote is present it is the exact sentence read off the page. Those records can be re-checked automatically by testing whether the sentence is still there, which needs no page fingerprint and does not fire when a menu changes. Only 9 of the 80 Germany records carry one; every India and UAE record does.")

# ---------------------------------------------------------------- the map
ws = wb.create_sheet("Source map"); ws.sheet_view.showGridLines = False
cols = ["#", "Source page", "Page type", "Data points backed", "Records",
        "Example record", "What that record is", "Link today", "HTTP",
        "Last checked", "Exact sentence read off the page"]
for i, h in enumerate(cols, 1):
    ws.cell(row=1, column=i, value=h)
for c in range(1, len(cols) + 1):
    x = ws.cell(row=1, column=c)
    x.font = Font(name=F, size=10, bold=True, color="FFFFFF"); x.fill = HDR
    x.alignment = Alignment(vertical="center", wrap_text=True)
ws.row_dimensions[1].height = 30
ws.freeze_panes = "C2"
for c, w in zip("ABCDEFGHIJK", (5, 58, 22, 44, 9, 15, 44, 18, 8, 16, 60)):
    ws.column_dimensions[c].width = w

for i, x in enumerate(rows):
    rr = 2 + i
    fill = {"live": None, "blocked to robots": AMB, "DEAD": RED}.get(x["link_state"], AMB)
    vals = [i + 1, x["url"], x["page_type"], x["datapoints"], x["records"],
            x["example_record"], x["backs_example"], x["link_state"], x["http"],
            x["checked"], (x["quote"] or "")[:400]]
    for ci, v in enumerate(vals, 1):
        cell = ws.cell(row=rr, column=ci, value=v)
        cell.number_format = "@"
        cell.font = Font(name=F, size=9, color=(BLUE if ci == 2 else INK),
                         underline=("single" if ci == 2 else None))
        cell.alignment = Alignment(vertical="top", wrap_text=(ci in (4, 7, 11)))
        cell.border = BOX
        if ci == 2 and str(v).startswith("http"):
            cell.hyperlink = v
        if ci == 8 and fill:
            cell.fill = fill
        elif i % 2 and ci != 8:
            cell.fill = BAND
    ws.row_dimensions[rr].height = 30
ws.auto_filter.ref = "A1:%s%d" % (get_column_letter(len(cols)), 1 + len(rows))

# ---------------------------------------------------------------- needs fixing
ws = wb.create_sheet("Fix these first"); ws.sheet_view.showGridLines = False
bad = [x for x in rows if x["link_state"] != "live"]
for i, h in enumerate(["Source page", "Problem", "HTTP", "Records affected",
                       "Example record", "What to do"], 1):
    ws.cell(row=1, column=i, value=h)
for c in range(1, 7):
    x = ws.cell(row=1, column=c)
    x.font = Font(name=F, size=10, bold=True, color="FFFFFF"); x.fill = HDR
ws.row_dimensions[1].height = 24; ws.freeze_panes = "A2"
for c, w in zip("ABCDEF", (62, 22, 9, 16, 16, 54)):
    ws.column_dimensions[c].width = w
for i, x in enumerate(sorted(bad, key=lambda y: (y["link_state"] != "DEAD", -y["records"]))):
    rr = 2 + i
    todo = ("Find the page's new address and update the record, then it can be monitored."
            if x["link_state"] == "DEAD" else
            "Page is fine, it refuses automated requests. Needs a browser-based reader, or check by hand.")
    for ci, v in enumerate([x["url"], x["link_state"], x["http"], x["records"],
                            x["example_record"], todo], 1):
        cell = ws.cell(row=rr, column=ci, value=v)
        cell.number_format = "@"
        cell.font = Font(name=F, size=9, color=(BLUE if ci == 1 else INK))
        cell.alignment = Alignment(vertical="top", wrap_text=(ci == 6))
        cell.border = BOX
        if ci == 2:
            cell.fill = RED if x["link_state"] == "DEAD" else AMB
        if ci == 1 and str(v).startswith("http"):
            cell.hyperlink = v
    ws.row_dimensions[rr].height = 28

wb.save(OUT)
print("wrote %s" % OUT)
print("sources %d | live %d | blocked %d | dead %d"
      % (len(rows),
         sum(1 for x in rows if x["link_state"] == "live"),
         sum(1 for x in rows if x["link_state"] == "blocked to robots"),
         sum(1 for x in rows if x["link_state"] == "DEAD")))
