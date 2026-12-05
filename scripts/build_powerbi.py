"""Build the Power BI version of the report.

Reads data/dhs-data.js (written by refresh_data.py) and produces:
  data/pbi/*.csv                      star-schema tables the Power BI model imports
  powerbi/DHS Workforce Planning.pbip a Power BI project: semantic model (model.bim) and report

    python scripts/build_powerbi.py

The model imports the CSV files from the published site, so it refreshes on any PC.
Assumptions (targets, hiring tracks, dropout rates, stage days) mirror report.html.
"""
import csv, json, os, uuid

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = "DHS Workforce Planning"
BASE_URL = "https://brycejshannon-cmd.github.io/dhs-workforce-planning/data/pbi/"

# id, OPM code, name, target (None = hold at Sep 2026 on-board), track, pre-start dropout
CFG = [("HQ", "HSAA", "DHS HQ", 5744, 0, .10), ("USCIS", "HSAB", "USCIS", 25067, 0, .10),
       ("USCG", "HSAC", "Coast Guard (civ.)", 10397, 0, .10), ("USSS", "HSAD", "Secret Service", 9239, 2, .35),
       ("OIG", "HSAE", "OIG", 724, 0, .10), ("ICE", "HSBB", "ICE", 30102, 2, .35),
       ("TSA", "HSBC", "TSA", 53199, 1, .20), ("CBP", "HSBD", "CBP", 69608, 2, .35),
       ("FLETC", "HSBE", "FLETC", None, 0, .10), ("CISA", "HSCA", "CISA", 2865, 0, .10),
       ("FEMA", "HSCB", "FEMA", None, 0, .10), ("ST", "HSFA", "S&T", 408, 0, .10)]
SCENARIOS = [("Baseline", 1, 1.0, 1.0, 0), ("Plan", 2, 0.85, 0.8, 1), ("Stress", 3, 1.2, 1.1, 0)]
TRACKS = ["Standard GS", "High-volume frontline", "Law enforcement"]
# stage, OPM target days, (today, saved) for each track, action
STAGES = [
    ("Validate need", 2, (4, 2), (3, 1), (4, 2), "Pre-approve actions in the annual staffing plan"),
    ("Job analysis and assessment", 6, (10, 4), (4, 2), (6, 2), "Keep standard position descriptions and assessments ready"),
    ("Post announcement", 2, (3, 1), (2, 0), (3, 1), "Use announcement templates by occupation"),
    ("Open period", 10, (7, 0), (14, 4), (14, 4), "Short open periods with applicant caps; shared certificates"),
    ("Evaluate applicants", 15, (16, 3), (20, 6), (35, 10), "Skills assessment before the certificate; panels booked early"),
    ("Issue certificate", 1, (2, 1), (2, 1), (3, 1), "Issue the certificate the day rating closes"),
    ("Interview and select", 15, (24, 9), (10, 3), (20, 6), "Book interviews before posting; 15-day selection clock"),
    ("Tentative offer", 3, (4, 1), (4, 1), (5, 2), "Named HR contact; answer offer questions in one business day"),
    ("Vetting and pre-employment", 10, (22, 8), (35, 12), (150, 60), "Start vetting within 2 days; use reciprocity; schedule checks in parallel"),
    ("Final offer", 2, (3, 1), (3, 1), (5, 2), "Trigger the final offer automatically on clearance"),
    ("Entry on duty", 14, (15, 1), (18, 4), (30, 10), "Bi-weekly start dates; reserve academy seats from the forecast"),
]


# ---------------------------------------------------------------- data
def load():
    s = open(os.path.join(ROOT, "data", "dhs-data.js"), encoding="utf-8").read()
    return json.loads(s[s.index("window.DHS=") + 11:].rstrip().rstrip(";"))


def write_csv(name, header, rows):
    d = os.path.join(ROOT, "data", "pbi")
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name + ".csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)
    return len(rows)


def export(d):
    by_code = {c["code"]: (i, c) for i, c in enumerate(d["comps"])}
    comp_id = {}
    rows = []
    for order, (cid, code, name, target, trk, fo) in enumerate(CFG):
        i, c = by_code[code]
        comp_id[i] = order
        w, r, ow, ob = d["width"], d["rows"], d["onboardWidth"], d["onboard"]
        seps1 = sum(r[k + 7] for k in range(0, len(r), w) if r[k] == i and r[k + 4] == 0)      # leavers with under one year of service
        start1 = sum(ob[k + 4] for k in range(0, len(ob), ow) if ob[k] == i and ob[k + 2] == 0)  # on board under one year, end of year
        prior1 = round(2 * d["emp"]["b"].get(str(i), {}).get("0", 0) - start1)                   # same, start of year
        rows.append([order, name, c["e25"], c["e26"], c["e26"] if target is None else target, trk, fo, c["tot"], c["drp"],
                     start1, prior1, seps1, c["hired"]])
    write_csv("component", ["ComponentId", "Component", "PriorYear", "Start", "Target", "TrackId", "Dropout", "Separations", "DeferredResignations",
                            "StartUnder1", "PriorUnder1", "SepsUnder1", "Hired"], rows)
    write_csv("method", ["Method", "MethodOrder"], [["Component rate", 1], ["Tenure-based", 2]])
    write_csv("sensitivity", ["Input", "InputOrder", "Direction", "DirectionOrder", "AttritionFactor", "TargetFactor", "DropoutFactor", "MethodSwitch"], [
        ["Attrition rate (10%)", 1, "Lower", 1, 0.9, 1, 1, 0], ["Attrition rate (10%)", 1, "Higher", 2, 1.1, 1, 1, 0],
        ["Target headcount (1%)", 2, "Lower", 1, 1, 0.99, 1, 0], ["Target headcount (1%)", 2, "Higher", 2, 1, 1.01, 1, 0],
        ["Pre-start dropout (10%)", 3, "Lower", 1, 1, 1, 0.9, 0], ["Pre-start dropout (10%)", 3, "Higher", 2, 1, 1, 1.1, 0],
        ["Attrition method (other)", 4, "Other method", 3, 1, 1, 1, 1]])
    big = [b for b in d["bench"] if b["e26"] >= 40000 or b["code"] == "ALL"]
    write_csv("benchmark", ["Agency", "IsDHS", "PriorYear", "OnBoard", "Separations", "Quits"],
              [[b["name"].replace("Department of the ", "").replace("Department of ", ""), int(b["code"] == "HS"), b["e25"], b["e26"], b["tot"], b["quit"]] for b in big])
    w, r = d["width"], d["rows"]
    fact = [[comp_id[r[i]], *r[i + 1:i + w]] for i in range(0, len(r), w) if r[i] in comp_id]
    n = write_csv("separations", ["ComponentId", "OccupationId", "MonthId", "TypeId", "TenureId", "AgeId", "StateId", "Count"], fact)
    ow, ob = d["onboardWidth"], d["onboard"]
    roster = [[comp_id[ob[i]], *ob[i + 1:i + ow]] for i in range(0, len(ob), ow) if ob[i] in comp_id]
    write_csv("onboard", ["ComponentId", "OccupationId", "TenureId", "AgeId", "Count"], roster)
    for name, col, vals in (("occupation", "Occupation", d["occ"]), ("month", "Month", d["months"]), ("type", "Separation type", d["types"]),
                            ("tenure", "Tenure", d["bands"]), ("age", "Age", d["ages"]), ("state", "State", d["states"])):
        write_csv(name, [name.capitalize() + "Id", col], list(enumerate(vals)))
    write_csv("scenario", ["Scenario", "ScenarioOrder", "AttritionMultiplier", "DropoutFactor", "PlanTimeline"], SCENARIOS)
    write_csv("track", ["TrackId", "Track"], list(enumerate(TRACKS)))
    write_csv("stage", ["StageId", "Stage", "TrackId", "OpmTarget", "TodayDays", "DaysSaved", "Action"],
              [[i + 1, s[0], t, s[1], s[2 + t][0], s[2 + t][1], s[5]] for i, s in enumerate(STAGES) for t in range(3)])
    print(f"data/pbi: {n:,} fact rows, {sum(x[-1] for x in fact):,} separations")


def export_model():
    """Predictive attrition model results (written by attrition_model.py) as small tables for the Predictive model page."""
    s = open(os.path.join(ROOT, "data", "attrition-model.js"), encoding="utf-8").read()
    d = json.loads(s[s.index("{"):s.rindex("}") + 1])
    names = {"rate": "Component rate (benchmark)", "glm": "Poisson regression", "gbm": "Gradient boosting, tuned", "loose": "Gradient boosting, untuned"}
    write_csv("model_test", ["MethodId", "Method", "Chosen", "D2", "Lift10", "TotalErr", "CompErr"],
              [[i, names[k] + (" (chosen)" if k == d["pick"] else ""), int(k == d["pick"]), round(r["d2"], 4), round(r["lift10"], 4), round(r["totalErr"], 4), round(r["compWAPE"], 4)]
               for i, (k, r) in enumerate((k, d["results"][k]) for k in ("rate", "glm", "gbm", "loose"))])
    import math
    def label(r):
        v, l = r["var"], r["level"]
        if v == "Length of service":
            return l + " of service"
        if v == "Retirement eligibility":
            return "Retirement " + l.lower()
        if v == "Age":
            return "Age " + l
        if v == "Grade or pay band":
            return "Grade " + l
        return l if len(l) <= 34 else l[:33] + "…"
    rr = sorted((r for r in d["ratios"] if r["n"] >= 1000), key=lambda r: -abs(math.log(r["ratio"])))[:14]
    rr.sort(key=lambda r: -r["ratio"])
    write_csv("model_ratio", ["RatioId", "Group", "Ratio"], [[i, label(r), round(r["ratio"], 3)] for i, r in enumerate(rr)])
    fc = {r["c"]: r for r in d["forecast"]["byComp"]}
    pred = d["results"][d["pick"]]["byComp"]
    write_csv("model_component", ["Component", "Predicted", "Actual", "Forecast", "OnBoard"],
              [[c, round(pred[c]), round(a), round(fc[c]["exp"]), round(fc[c]["n"])] for c, a in d["actualByComp"].items()])
    write_csv("model_decile", ["Tenth", "Predicted", "Actual"], [[i + 1, round(r["pred"], 5), round(r["actual"], 5)] for i, r in enumerate(d["calibration"])])
    return d


# ---------------------------------------------------------------- semantic model
def table(name, file, cols, measures=None, hidden=False):
    """cols: (name, source column, type, options)"""
    mtype = {"int64": "Int64.Type", "double": "type number", "string": "type text"}
    types = ", ".join('{"%s", %s}' % (c[1], mtype[c[2]]) for c in cols)
    columns = []
    for c in cols:
        o = {"name": c[0], "dataType": c[2], "sourceColumn": c[1], "summarizeBy": "none"}
        o.update(c[3] if len(c) > 3 else {})
        columns.append(o)
    t = {"name": name, "columns": columns, "partitions": [{"name": name, "mode": "import", "source": {"type": "m", "expression": [
        "let",
        '    Source = Csv.Document(Web.Contents(BaseUrl & "%s.csv"), [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv]),' % file,
        "    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars=true]),",
        "    Typed = Table.TransformColumnTypes(Headers, {%s})" % types,
        "in",
        "    Typed"]}}]}
    if hidden:
        t["isHidden"] = True
    if measures:
        t["measures"] = measures
    return t


def inline_table(name, cols, rows):
    """A small label table defined in the query itself. cols: (name, type)"""
    mtype = {"int64": "Int64.Type", "string": "text"}
    q = lambda v: '"%s"' % v.replace('"', '""') if isinstance(v, str) else str(v)
    expr = ["let", "    Source = #table(type table [%s], {%s})" % (", ".join("#\"%s\" = %s" % (c, mtype[t]) for c, t in cols),
            ", ".join("{%s}" % ", ".join(q(v) for v in r) for r in rows)), "in", "    Source"]
    columns = [{"name": c, "dataType": t, "sourceColumn": c, "summarizeBy": "none"} for c, t in cols]
    columns[0]["isHidden"] = True
    columns[1]["sortByColumn"] = cols[0][0]
    return {"name": name, "columns": columns, "partitions": [{"name": name, "mode": "import", "source": {"type": "m", "expression": expr}}]}


H = {"isHidden": True}
def row_model(ret):
    """One component's projection under either attrition method; ret picks what the SUMX returns."""
    return (
        "VAR m = [Attrition multiplier]\nVAR tf = [Target factor]\nVAR useTenure = [Tenure method]\n"
        "RETURN SUMX ( Component,\n"
        "    VAR st = Component[Start]\n"
        "    VAR tg = ROUND ( Component[Target] * tf, 0 )\n"
        "    VAR avgAll = ( st + Component[Prior year] ) / 2\n"
        "    VAR st1 = Component[Start under 1]\n"
        "    VAR avg1 = ( st1 + Component[Prior under 1] ) / 2\n"
        "    VAR s1 = Component[Separations under 1]\n"
        "    -- component-rate method: one rate on average headcount\n"
        "    VAR simpleSeps = ROUND ( ( st + tg ) / 2 * DIVIDE ( Component[FY2026 separations], avgAll ) * m, 0 )\n"
        "    VAR simpleHires = MAX ( 0, tg - st + simpleSeps )\n"
        "    -- tenure-based method: separate rates for staff with under and over one year of service\n"
        "    VAR rT = DIVIDE ( Component[FY2026 separations] - s1, avgAll - avg1 )\n"
        "    VAR h1 = IF ( avg1 >= 30, DIVIDE ( s1, avg1 ), rT )\n"
        "    VAR sepsExisting = ROUND ( m * ( rT * ( st - st1 ) + st1 * ( 0.5 * h1 + 0.5 * rT ) ), 0 )\n"
        "    VAR lostShare = IF ( h1 > 0, 1 - DIVIDE ( 1 - EXP ( - m * h1 ), m * h1 ), 0 )\n"
        "    VAR tenureHires = MAX ( 0, ROUND ( DIVIDE ( tg - st + sepsExisting, 1 - lostShare ), 0 ) )\n"
        "    VAR tenureSeps = sepsExisting + ROUND ( tenureHires * lostShare, 0 )\n"
        "    RETURN " + ret + "\n)")
ROW_DAYS = ("CALCULATE ( SUM ( 'Hiring stage'[Today days] ) - [Plan timeline] * SUM ( 'Hiring stage'[Days saved] ), "
            "ALL ( Track ), ALL ( 'Hiring stage' ), 'Hiring stage'[TrackId] = t )")


N0 = lambda x: 'FORMAT ( ' + x + ', "#,0" )'


def m(name, expr, fmt="#,0", folder="Hiring requirement", desc=None):
    o = {"name": name, "expression": expr, "formatString": fmt, "displayFolder": folder}
    if desc:
        o["description"] = desc
    return o


MEASURES = [
    m("Attrition multiplier", 'SELECTEDVALUE ( Scenario[Attrition multiplier], 0.85 ) * SELECTEDVALUE ( Sensitivity[Attrition factor], 1 )', "0.00", "Scenario",
      "Plan scenario applies when no single scenario is selected. The sensitivity factor is 1 except on the sensitivity chart."),
    m("Dropout factor", 'SELECTEDVALUE ( Scenario[Dropout factor], 0.8 ) * SELECTEDVALUE ( Sensitivity[Dropout factor], 1 )', "0.00", "Scenario"),
    m("Target factor", 'SELECTEDVALUE ( Sensitivity[Target factor], 1 )', "0.00", "Scenario"),
    m("Tenure method", 'VAR pick = IF ( SELECTEDVALUE ( Method[Method], "Component rate" ) = "Tenure-based", 1, 0 )\nRETURN IF ( SELECTEDVALUE ( Sensitivity[Method switch], 0 ) = 1, 1 - pick, pick )', "0", "Scenario",
      "1 when the tenure-based attrition method is in use. The sensitivity row for the other method flips it."),
    m("Plan timeline", 'SELECTEDVALUE ( Scenario[Plan timeline], 1 )', "0", "Scenario"),
    m("Scenario label", '"Scenario: " & SELECTEDVALUE ( Scenario[Scenario], "Plan" )', None, "Scenario"),
    m("On-board Sep 2026", "SUM ( Component[Start] )"),
    m("Target Sep 2027", "VAR tf = [Target factor] RETURN SUMX ( Component, ROUND ( Component[Target] * tf, 0 ) )"),
    m("Net growth", "[Target Sep 2027] - [On-board Sep 2026]", "#,0;(#,0);0"),
    m("Growth hires", "SUMX ( VALUES ( Component[Component] ), MAX ( 0, MIN ( [Required entries on duty], [Net growth] ) ) )", "#,0", "Hiring requirement",
      "Hires that add to headcount: for each component, the smaller of its hires and its growth to target."),
    m("Replacement hires", "[Required entries on duty] - [Growth hires]", "#,0", "Hiring requirement", "Hires that backfill expected separations."),
    m("Projected Sep 2027", "[On-board Sep 2026] - [Expected separations] + [Required entries on duty]", "#,0", "Hiring requirement"),
    m("Above target", "SUMX ( VALUES ( Component[Component] ), MAX ( 0, [Projected Sep 2027] - [Target Sep 2027] ) )", "#,0", "Hiring requirement",
      "Headcount left above target where hiring floors at zero and separations do not close the gap."),
    m("Reconciliation",
      'VAR over = [Above target]\nVAR who = CONCATENATEX ( FILTER ( VALUES ( Component[Component] ), [Above target] > 0.5 ), Component[Component], " and " )\n'
      'RETURN ' + N0("[On-board Sep 2026]") + ' & " on board, less " & ' + N0("[Expected separations]") + ' & " expected separations, plus " & ' + N0("[Required entries on duty]")
      + ' & " entries on duty gives " & ' + N0("[Projected Sep 2027]") + ' & ". " & IF ( over > 0.5, "That is " & ' + N0("over") + ' & " above the " & ' + N0("[Target Sep 2027]")
      + ' & " target, at " & who & ", where separations alone do not reach the lower requested level and the model calls for no hiring. ", "That meets the target. " )'
      ' & "Targets are FY2027 requested funded positions, used as a proxy for workforce demand."',
      None, "Hiring requirement", "Walks from on-board to projected headcount and explains any gap to target."),
    m("Offers change per 1% move",
      'VAR pct = IF ( CONTAINSSTRING ( SELECTEDVALUE ( Sensitivity[Input] ), "(1%)" ), 1, 10 )\n'
      "RETURN IF ( HASONEVALUE ( Sensitivity[Input] ) && SELECTEDVALUE ( Sensitivity[Method switch], 0 ) = 0, DIVIDE ( ABS ( [Offers change vs base] ), [Tentative offers] - [Offers change vs base] ) / pct )",
      "0.00%", "Sensitivity", "Puts the three inputs on the same footing: percent change in offers for a 1% change in the input."),
    m("Expected separations", row_model("IF ( useTenure = 1, tenureSeps, simpleSeps )"),
      desc="Component rate: average headcount times the FY2026 rate. Tenure-based: tenured staff and first-year staff leave at their own rates, and some new hires leave before year-end."),
    m("Required entries on duty", row_model("IF ( useTenure = 1, tenureHires, simpleHires )"),
      desc="Hires needed to reach the target after expected separations, never below zero, by component."),
    m("Hires FY2026 (actual)", "SUM ( Component[Hired] )", desc="Accessions in OPM's FY2026 files, including transfers in."),
    m("Hires needed vs FY2026 hires", "DIVIDE ( [Required entries on duty], [Hires FY2026 (actual)] )", "0.0x",
      desc="Above 1.0 means the component must hire more than it did in FY2026."),
    m("Offers change vs base", "[Tentative offers] - CALCULATE ( [Tentative offers], ALL ( Sensitivity ) )", "+#,0;-#,0;0", "Sensitivity",
      "Change in tentative offers when one input moves, everything else held."),
    m("Hires change vs base", "[Required entries on duty] - CALCULATE ( [Required entries on duty], ALL ( Sensitivity ) )", "+#,0;-#,0;0", "Sensitivity"),
    m("Agency attrition rate", "DIVIDE ( SUM ( Benchmark[Separations] ), ( SUM ( Benchmark[Prior year] ) + SUM ( Benchmark[On board] ) ) / 2 )", "0.0%", "Benchmark"),
    m("Agency quit rate", "DIVIDE ( SUM ( Benchmark[Quits] ), ( SUM ( Benchmark[Prior year] ) + SUM ( Benchmark[On board] ) ) / 2 )", "0.0%", "Benchmark"),
    m("Agency headcount", "SUM ( Benchmark[On board] )", "#,0", "Benchmark"),
    m("Tentative offers", "SUMX ( Component, ROUNDUP ( DIVIDE ( [Required entries on duty], 1 - Component[Dropout] * [Dropout factor] ), 0 ) )"),
    m("Hires per month", "DIVIDE ( [Required entries on duty], 12 )"),
    m("Time-to-hire (days)",
      "VAR hires = [Required entries on duty]\n"
      f"VAR weighted = SUMX ( Component, VAR t = Component[TrackId] RETURN [Required entries on duty] * {ROW_DAYS} )\n"
      f"VAR plain = AVERAGEX ( Component, VAR t = Component[TrackId] RETURN {ROW_DAYS} )\n"
      "RETURN IF ( hires > 0, DIVIDE ( weighted, hires ), plain )", "0", "Time to hire",
      "Each component's hiring-track days, weighted by its required entries on duty."),
    m("Days over 80-day standard", "[Time-to-hire (days)] - 80", "0;(0);0", "Time to hire"),
    m("Days today", "SUM ( 'Hiring stage'[Today days] )", "0", "Time to hire"),
    m("Days under plan", "SUM ( 'Hiring stage'[Today days] ) - SUM ( 'Hiring stage'[Days saved] )", "0", "Time to hire"),
    m("OPM target days", "SUM ( 'Hiring stage'[OPM target] )", "0", "Time to hire"),
    m("Days saved", "SUM ( 'Hiring stage'[Days saved] )", "0", "Time to hire"),
    m("Separations", "SUM ( Separations[Count] )", "#,0", "Attrition"),
    m("Average on-board", "SUMX ( Component, ( Component[Start] + Component[Prior year] ) / 2 )", "#,0", "Attrition"),
    m("Attrition rate", "DIVIDE ( [Separations], [Average on-board] )", "0.0%", "Attrition",
      "Separations in the current filter as a share of the component's average on-board headcount."),
    m("Separations under one year", "CALCULATE ( [Separations], Tenure[TenureId] = 0 )", "#,0", "Attrition"),
    m("Share under one year", "DIVIDE ( [Separations under one year], [Separations] )", "0%", "Attrition"),
    m("Quits", "CALCULATE ( [Separations], 'Separation type'[TypeId] = 0 )", "#,0", "Attrition"),
    m("Quit share", "DIVIDE ( [Quits], [Separations] )", "0%", "Attrition"),
    m("Headcount", "SUM ( 'On-board'[Count] )", "#,0", "Roster", "On-board employees at September 30, 2026, from OPM's Employment file."),
    m("Separations as % of headcount", "DIVIDE ( [Separations], [Headcount] )", "0.0%", "Roster",
      "FY2026 separations divided by September 2026 headcount in the same filter."),
    m("Occupational series", "DISTINCTCOUNT ( 'On-board'[OccupationId] )", "#,0", "Roster", "Occupational series with at least one employee on board."),
    m("Headcount under one year", "CALCULATE ( [Headcount], Tenure[TenureId] = 0 )", "#,0", "Roster"),
    m("Headcount share under one year", "DIVIDE ( [Headcount under one year], [Headcount] )", "0.0%", "Roster"),
    m("Share of headcount", "DIVIDE ( [Headcount], CALCULATE ( [Headcount], ALLSELECTED () ) )", "0.0%", "Roster"),
]
R = "DIVIDE ( [Required entries on duty], [Hires FY2026 (actual)] )"
SPEED = "FILTER ( VALUES ( Component[Component] ), [Required entries on duty] > 0 && " + R + " >= 1.5 )"
SPARE = "FILTER ( VALUES ( Component[Component] ), [Required entries on duty] > 0 && " + R + " < 2 / 3 )"
GAPTOP = "TOPN ( {n}, VALUES ( Component[Component] ), [Required entries on duty] - [Hires FY2026 (actual)], DESC )"
N0 = lambda x: 'FORMAT ( ' + x + ', "#,0" )'
BYRATE = 'CALCULATE ( [Required entries on duty], ALL ( Method ), Method[Method] = "Component rate" )'
BYTEN = 'CALCULATE ( [Required entries on duty], ALL ( Method ), Method[Method] = "Tenure-based" )'
LEDAYS = "VAR t = 2 RETURN " + ROW_DAYS
MEASURES += [
    m("Monthly gap vs FY2026", "DIVIDE ( [Required entries on duty] - [Hires FY2026 (actual)], 12 )", "+#,0;-#,0;0", "Where to act",
      "Hires needed per month minus hires made per month in FY2026."),
    m("Components that must speed up", "COUNTROWS ( " + SPEED + " ) + 0", "0", "Where to act", "Components needing at least 1.5 times their FY2026 hires."),
    m("Components with capacity to spare", "COUNTROWS ( " + SPARE + " ) + 0", "0", "Where to act", "Components needing less than two-thirds of their FY2026 hires."),
    m("Status",
      "VAR need = [Required entries on duty]\nVAR r = " + R + "\n"
      'RETURN IF ( HASONEVALUE ( Component[Component] ), SWITCH ( TRUE (), need = 0, "No backfill", r >= 3, UNICHAR ( 9650 ) & " Surge", '
      'r >= 1.5, UNICHAR ( 9650 ) & " Step up", r >= 2 / 3, UNICHAR ( 10003 ) & " Hold pace", UNICHAR ( 10003 ) & " Capacity to spare" ) )',
      None, "Where to act", "Surge at 3 times last year's hires or more, step up at 1.5 times, capacity to spare below two-thirds."),
    m("Status colour",
      "VAR need = [Required entries on duty]\nVAR r = " + R + "\n"
      'RETURN SWITCH ( TRUE (), need = 0, "#5a5b5d", r >= 1.5, "#c41230", "#2e6b12" )', None, "Where to act", "Font colour for the status flag."),
    m("Action",
      "VAR need = [Required entries on duty]\nVAR r = " + R + "\nVAR days = [Time-to-hire (days)]\n"
      'VAR mainAct = SWITCH ( TRUE (), need = 0, "Funded positions are below on-board staff. Aim any hiring at local shortfalls.", '
      'r >= 3, "Needs " & FORMAT ( r, "0.0" ) & " times last year\'s hires. Open standing announcements and add HR and vetting capacity now.", '
      'r >= 1.5, "Needs " & FORMAT ( r, "0.0" ) & " times last year\'s hires. Raise the monthly pace and post earlier in the year.", '
      'r >= 2 / 3, "Last year\'s pace covers the need. Protect it.", "Last year\'s hires exceed the need. Recruiting capacity could support components in surge." )\n'
      'VAR driver = IF ( need > 0 && [Net growth] > [Expected separations], " Growth to target drives the need (+" & ' + N0("[Net growth]") + ' & " positions).", "" )\n'
      'VAR vet = IF ( need > 0 && days > 80, " Vetting holds time-to-hire at " & FORMAT ( days, "0" ) & " days. Start pipelines " & FORMAT ( ROUND ( days / 30, 0 ), "0" ) & " months ahead.", "" )\n'
      "RETURN IF ( HASONEVALUE ( Component[Component] ), mainAct & driver & vet )",
      None, "Where to act"),
    m("Bottom line",
      "VAR a = " + BYRATE + "\nVAR b = " + BYTEN + "\nVAR seps = [Expected separations]\nVAR need = [Required entries on duty]\n"
      'RETURN "DHS needs " & ' + N0("MIN ( a, b )") + ' & " to " & ' + N0("MAX ( a, b )") + ' & " new staff on duty by September 30, 2027: " & ' + N0("a")
      + ' & " on the component-rate method and " & ' + N0("b") + ' & " when first-year staff get their own attrition rate. On the method selected, " & '
      'FORMAT ( DIVIDE ( [Replacement hires], need ), "0%" ) & " of hires replace people expected to leave and " & FORMAT ( DIVIDE ( [Growth hires], need ), "0%" ) & " are growth. Net growth is " & '
      + N0("[Net growth]") + ' & " because " & CONCATENATEX ( FILTER ( VALUES ( Component[Component] ), [Net growth] < 0 ), Component[Component], " and " ) & " are planned to shrink."',
      None, "Summary", "One-sentence headline for the summary page; follows the scenario slicer."),
    m("Key point text",
      "VAR need = [Required entries on duty]\nVAR hired = [Hires FY2026 (actual)]\n"
      "VAR top1 = " + GAPTOP.format(n=1) + "\n"
      'VAR dhs = CALCULATE ( [Agency attrition rate], Benchmark[IsDHS] = 1 )\nVAR gov = CALCULATE ( [Agency attrition rate], Benchmark[Agency] = "Government-wide" )\n'
      'VAR sens = CALCULATE ( [Offers change vs base], ALL ( Sensitivity ), Sensitivity[Input] = "Target headcount (1%)", Sensitivity[Direction] = "Higher" )\n'
      "RETURN SWITCH ( SELECTEDVALUE ( 'Key point'[PointId] ),\n"
      '    1, ' + N0("hired") + ' & " people were hired in FY2026; the need is " & ' + N0("need") + ' & " a year.",\n'
      '    2, [Components that must speed up] & " of 12 components must hire well above last year\'s pace: " & CONCATENATEX ( ' + SPEED + ', Component[Component], ", " ) & ". " '
      '& CONCATENATEX ( ' + SPARE + ', Component[Component], ", " ) & " hired more than they now need.",\n'
      '    3, CONCATENATEX ( top1, Component[Component] ) & " needs " & ' + N0("CALCULATE ( [Required entries on duty], top1 )") + ' & " hires a year and made " & '
      + N0("CALCULATE ( [Hires FY2026 (actual)], top1 )") + ' & " in FY2026.",\n'
      '    4, "DHS lost " & FORMAT ( dhs, "0.0%" ) & " of staff in FY2026 against " & FORMAT ( gov, "0.0%" ) & " government-wide.",\n'
      '    5, "About " & FORMAT ( [Time-to-hire (days)], "0" ) & " days weighted by need, against the 80-day standard. Law-enforcement vetting is the constraint.",\n'
      '    6, "A 1% rise in target headcount adds about " & ' + N0("sens") + ' & " tentative offers, more than a 10% move in attrition or dropout." )',
      None, "Summary"),
    m("Decision text",
      "VAR top3 = " + GAPTOP.format(n=3) + "\nVAR early = TOPN ( 2, VALUES ( Component[Component] ), [Share under one year], DESC )\nVAR le = " + LEDAYS.replace("VAR t = 2 RETURN ", "CALCULATE ( VAR t = 2 RETURN ") + " )\n"
      "RETURN SWITCH ( SELECTEDVALUE ( Decision[DecisionId] ),\n"
      '    1, "Shift recruiting and HR capacity toward " & CONCATENATEX ( top3, Component[Component], ", ", [Required entries on duty] - [Hires FY2026 (actual)], DESC ) & ".",\n'
      '    2, "Start law-enforcement hiring pipelines " & FORMAT ( ROUND ( le / 30, 0 ), "0" ) & " months ahead and approve parallel vetting steps.",\n'
      '    3, "Fund first-year retention pilots at " & CONCATENATEX ( early, Component[Component], " and " ) & ", where the share of leavers with under one year of service is highest.",\n'
      '    4, "Replace the assumed stage days with DHS time-to-hire records in the first 30 days." )',
      None, "Summary"),
    m("Brief lead",
      "VAR need = [Required entries on duty]\nVAR g = [Net growth]\nVAR hired = [Hires FY2026 (actual)]\nVAR nm = SELECTEDVALUE ( Component[Component] )\n"
      'RETURN IF ( NOT HASONEVALUE ( Component[Component] ), "Select one component.", IF ( need = 0, '
      'nm & " needs no backfill by September 30, 2027: its target of " & ' + N0("[Target Sep 2027]") + ' & " is below the " & ' + N0("[On-board Sep 2026]") + ' & " on board, and " & '
      + N0("[Expected separations]") + ' & " expected separations do not close that gap.", '
      'nm & " needs " & ' + N0("need") + ' & " entries on duty by September 30, 2027 to reach " & ' + N0("[Target Sep 2027]") + ' & " staff: " & '
      'IF ( g >= 0, ' + N0("g") + ' & " for growth", "a planned reduction of " & ' + N0("- g") + ' ) & " and " & ' + N0("[Expected separations]")
      + ' & " expected separations to replace. That is " & ' + N0("need / 12") + ' & " a month, " & FORMAT ( DIVIDE ( need, hired ), "0.0" ) & " times the pace of FY2026, when it hired " & '
      + N0("hired") + ' & "." ) )',
      None, "Component brief"),
]
PM = "Predictive model"
def _model_labels():
    t = open(os.path.join(ROOT, "data", "attrition-model.js"), encoding="utf-8").read()
    d = json.loads(t[t.index("{"):t.rindex("}") + 1])
    ys = d.get("trainYears") or [d["trainYear"]]
    lab = "FY%d" % ys[0] if len(ys) == 1 else "FY%d and FY%d" % tuple(ys) if len(ys) == 2 else "FY%d to FY%d" % (ys[0], ys[-1])
    return lab, "FY%d" % d["testYear"], "FY%d" % d["scoreYear"], d["results"][d["pick"]]["lift10"] / 0.10
TRAIN_LBL, TEST_LBL, SCORE_LBL, LIFT_X = _model_labels()
PCT1 = "+0.0%;-0.0%;0.0%"
MEASURES += [
    m("Model predicted FY2026", "SUM ( 'Model component'[Predicted] )", "#,0", PM, "Separations the chosen model predicted for the FY2026 test year."),
    m("Model actual FY2026", "SUM ( 'Model component'[Actual] )", "#,0", PM, "Actual FY2026 separations, excluding deferred resignations."),
    m("Model error", "DIVIDE ( [Model predicted FY2026] - [Model actual FY2026], [Model actual FY2026] )", PCT1, PM),
    m("Model forecast FY2027", "SUM ( 'Model component'[Forecast] )", "#,0", PM, "Model refitted on its most recent years and applied to staff on board in September 2026."),
    m("Model forecast rate", "DIVIDE ( [Model forecast FY2027], SUM ( 'Model component'[OnBoard] ) )", "0.0%", PM),
    m("Variation explained", "SUM ( 'Model test'[D2] )", "0%", PM, "Out of sample: share of deviance explained on the test year, which was not used in training."),
    m("Leavers in riskiest tenth", "SUM ( 'Model test'[Lift10] )", "0%", PM, "Share of FY2026 leavers found in the tenth of staff the method ranked riskiest. Chance would find 10%."),
    m("Error on DHS total", "SUM ( 'Model test'[TotalErr] )", PCT1, PM),
    m("Error across components", "SUM ( 'Model test'[CompErr] )", "0%", PM, "Absolute error summed across components, as a share of actual separations."),
    m("Model riskiest tenth", "CALCULATE ( SUM ( 'Model test'[Lift10] ), ALL ( 'Model test' ), 'Model test'[Chosen] = 1 )", "0%", PM),
    m("Benchmark riskiest tenth", "CALCULATE ( SUM ( 'Model test'[Lift10] ), ALL ( 'Model test' ), 'Model test'[MethodId] = 0 )", "0%", PM),
    m("Rate ratio", "SUM ( 'Model ratio'[Ratio] )", '0.00"x"', PM, "Separation rate relative to the reference group, other variables held fixed."),
    m("Predicted rate", "SUM ( 'Model risk group'[Predicted] )", "0.0%", PM),
    m("Actual rate", "SUM ( 'Model risk group'[Actual] )", "0.0%", PM),
    m("Model lead",
      "VAR w = TOPN ( 1, ALL ( 'Model component' ), ABS ( 'Model component'[Predicted] - 'Model component'[Actual] ), DESC )\n"
      "VAR wn = MAXX ( w, 'Model component'[Component] )\nVAR wp = MAXX ( w, 'Model component'[Predicted] )\nVAR wa = MAXX ( w, 'Model component'[Actual] )\n"
      "VAR p = CALCULATE ( [Model predicted FY2026], ALL ( 'Model component' ) )\nVAR a = CALCULATE ( [Model actual FY2026], ALL ( 'Model component' ) )\n"
      'RETURN "Trained on ' + TRAIN_LBL + ' and tested on ' + TEST_LBL + ', the Poisson regression found " & FORMAT ( [Model riskiest tenth], "0%" ) '
      '& " of leavers in the tenth of staff it ranked riskiest, against " & FORMAT ( [Benchmark riskiest tenth], "0%" ) & " for the component rate. '
      'It ranks risk better than it predicts the total: " & FORMAT ( DIVIDE ( p - a, a ), "+0.0%;-0.0%" ) '
      '& " off, mostly at " & wn & " (" & ' + N0("wp") + ' & " predicted, " & ' + N0("wa") + ' & " actual); the other components together were " '
      '& FORMAT ( DIVIDE ( ( p - wp ) - ( a - wa ), a - wa ), "+0.0%;-0.0%" ) & " off."',
      None, PM),
]
for x in MEASURES:
    if x["formatString"] is None:
        del x["formatString"]


def model():
    tables = [
        table("Component", "component", [("ComponentId", "ComponentId", "int64", H), ("Component", "Component", "string", {"sortByColumn": "ComponentId"}),
              ("Prior year", "PriorYear", "int64", H), ("Start", "Start", "int64", H), ("Target", "Target", "int64", H), ("TrackId", "TrackId", "int64", H),
              ("Dropout", "Dropout", "double", H), ("FY2026 separations", "Separations", "int64", H), ("Deferred resignations", "DeferredResignations", "int64", H),
              ("Start under 1", "StartUnder1", "int64", H), ("Prior under 1", "PriorUnder1", "int64", H), ("Separations under 1", "SepsUnder1", "int64", H),
              ("Hired", "Hired", "int64", H)]),
        table("Method", "method", [("Method", "Method", "string", {"sortByColumn": "MethodOrder"}), ("MethodOrder", "MethodOrder", "int64", H)]),
        table("Sensitivity", "sensitivity", [("Input", "Input", "string", {"sortByColumn": "InputOrder"}), ("InputOrder", "InputOrder", "int64", H),
              ("Direction", "Direction", "string", {"sortByColumn": "DirectionOrder"}), ("DirectionOrder", "DirectionOrder", "int64", H),
              ("Attrition factor", "AttritionFactor", "double", H), ("Target factor", "TargetFactor", "double", H), ("Dropout factor", "DropoutFactor", "double", H), ("Method switch", "MethodSwitch", "int64", H)]),
        table("Benchmark", "benchmark", [("Agency", "Agency", "string"), ("IsDHS", "IsDHS", "int64", H), ("Prior year", "PriorYear", "int64", H),
              ("On board", "OnBoard", "int64", H), ("Separations", "Separations", "int64", H), ("Quits", "Quits", "int64", H)]),
        table("Separations", "separations", [(c, c, "int64", H) for c in ("ComponentId", "OccupationId", "MonthId", "TypeId", "TenureId", "AgeId", "StateId", "Count")],
              measures=MEASURES),
        table("On-board", "onboard", [(c, c, "int64", H) for c in ("ComponentId", "OccupationId", "TenureId", "AgeId", "Count")]),
        table("Occupation", "occupation", [("OccupationId", "OccupationId", "int64", H), ("Occupation", "Occupation", "string")]),
        table("Month", "month", [("MonthId", "MonthId", "int64", H), ("Month", "Month", "string", {"sortByColumn": "MonthId"})]),
        table("Separation type", "type", [("TypeId", "TypeId", "int64", H), ("Separation type", "Separation type", "string", {"sortByColumn": "TypeId"})]),
        table("Tenure", "tenure", [("TenureId", "TenureId", "int64", H), ("Tenure", "Tenure", "string", {"sortByColumn": "TenureId"})]),
        table("Age", "age", [("AgeId", "AgeId", "int64", H), ("Age", "Age", "string", {"sortByColumn": "AgeId"})]),
        table("State", "state", [("StateId", "StateId", "int64", H), ("State", "State", "string")]),
        table("Scenario", "scenario", [("Scenario", "Scenario", "string", {"sortByColumn": "ScenarioOrder"}), ("ScenarioOrder", "ScenarioOrder", "int64", H),
              ("Attrition multiplier", "AttritionMultiplier", "double", H), ("Dropout factor", "DropoutFactor", "double", H), ("Plan timeline", "PlanTimeline", "int64", H)]),
        table("Track", "track", [("TrackId", "TrackId", "int64", H), ("Track", "Track", "string", {"sortByColumn": "TrackId"})]),
        table("Hiring stage", "stage", [("StageId", "StageId", "int64", H), ("Stage", "Stage", "string", {"sortByColumn": "StageId"}), ("TrackId", "TrackId", "int64", H),
              ("OPM target", "OpmTarget", "int64", H), ("Today days", "TodayDays", "int64", H), ("Days saved", "DaysSaved", "int64", H), ("Action", "Action", "string")]),
        table("Model test", "model_test", [("MethodId", "MethodId", "int64", H), ("Method", "Method", "string", {"sortByColumn": "MethodId"}), ("Chosen", "Chosen", "int64", H),
              ("D2", "D2", "double", H), ("Lift10", "Lift10", "double", H), ("TotalErr", "TotalErr", "double", H), ("CompErr", "CompErr", "double", H)]),
        table("Model ratio", "model_ratio", [("RatioId", "RatioId", "int64", H), ("Group", "Group", "string", {"sortByColumn": "RatioId"}), ("Ratio", "Ratio", "double", H)]),
        table("Model component", "model_component", [("Component", "Component", "string"), ("Predicted", "Predicted", "int64", H), ("Actual", "Actual", "int64", H),
              ("Forecast", "Forecast", "int64", H), ("OnBoard", "OnBoard", "int64", H)]),
        table("Model risk group", "model_decile", [("Tenth", "Tenth", "int64"), ("Predicted", "Predicted", "double", H), ("Actual", "Actual", "double", H)]),
        inline_table("Key point", [("PointId", "int64"), ("Key point", "string")], [
            (1, "The total is within reach"), (2, "The gap is where the hires land"), (3, "Largest gap"),
            (4, "Attrition is near the federal norm"), (5, "Hiring takes too long"), (6, "Most sensitive input")]),
        inline_table("Decision", [("DecisionId", "int64"), ("Decision", "string")], [
            (1, "Capacity"), (2, "Lead time"), (3, "Retention"), (4, "Data")]),
    ]
    rel = lambda ft, fc, tt, tc: {"name": str(uuid.uuid5(uuid.NAMESPACE_URL, ft + fc + tt)), "fromTable": ft, "fromColumn": fc, "toTable": tt, "toColumn": tc}
    rels = [rel("Separations", "ComponentId", "Component", "ComponentId"), rel("Separations", "OccupationId", "Occupation", "OccupationId"),
            rel("Separations", "MonthId", "Month", "MonthId"), rel("Separations", "TypeId", "Separation type", "TypeId"),
            rel("Separations", "TenureId", "Tenure", "TenureId"), rel("Separations", "AgeId", "Age", "AgeId"),
            rel("Separations", "StateId", "State", "StateId"), rel("Component", "TrackId", "Track", "TrackId"),
            rel("On-board", "ComponentId", "Component", "ComponentId"), rel("On-board", "OccupationId", "Occupation", "OccupationId"),
            rel("On-board", "TenureId", "Tenure", "TenureId"), rel("On-board", "AgeId", "Age", "AgeId"),
            rel("Hiring stage", "TrackId", "Track", "TrackId")]
    return {"name": NAME, "compatibilityLevel": 1567, "model": {
        "culture": "en-US", "sourceQueryCulture": "en-US", "defaultPowerBIDataSourceVersion": "powerBI_V3",
        "dataAccessOptions": {"legacyRedirects": True, "returnErrorValuesAsNull": True},
        "tables": tables, "relationships": rels,
        "expressions": [{"name": "BaseUrl", "kind": "m", "expression":
                         '"%s" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]' % BASE_URL}],
        "annotations": [{"name": "__PBI_TimeIntelligenceEnabled", "value": "0"}]}}


# ---------------------------------------------------------------- report
MEASURE_TABLE = "Separations"
_n = [0]


def lit(v):
    if isinstance(v, bool):
        return {"expr": {"Literal": {"Value": "true" if v else "false"}}}
    if isinstance(v, (int, float)):
        return {"expr": {"Literal": {"Value": f"{v}D"}}}
    return {"expr": {"Literal": {"Value": "'" + v.replace("'", "''") + "'"}}}


def visual(vtype, x, y, w, h, roles=None, title=None, sort=None, objects=None, single_extra=None, bg=None):
    """roles: {role: [(entity, property, 'c'|'m')]}; sort: (entity, property, kind, direction 1 asc / 2 desc)"""
    _n[0] += 1
    name = f"v{_n[0]:03d}" + uuid.uuid5(uuid.NAMESPACE_URL, f"{NAME}{_n[0]}").hex[:12]
    sv = {"visualType": vtype}
    if roles:
        alias, frm, select, proj = {}, [], [], {}

        def ref(e, p, k):
            if e not in alias:
                alias[e] = "t%d" % len(alias)
                frm.append({"Name": alias[e], "Entity": e, "Type": 0})
            return {("Measure" if k == "m" else "Column"): {"Expression": {"SourceRef": {"Source": alias[e]}}, "Property": p}}

        seen = set()
        for role, fields in roles.items():
            for e, p, k in fields:
                q = f"{e}.{p}"
                proj.setdefault(role, []).append({"queryRef": q})
                if q not in seen:
                    seen.add(q)
                    select.append({**ref(e, p, k), "Name": q})
        pq = {"Version": 2, "From": frm, "Select": select}
        if sort:
            pq["OrderBy"] = [{"Direction": sort[3], "Expression": ref(*sort[:3])}]
        sv["projections"] = proj
        sv["prototypeQuery"] = pq
    if objects:
        sv["objects"] = objects
    vc = {"background": [{"properties": {"show": lit(True)}}],
          "border": [{"properties": {"show": lit(True), "color": {"solid": {"color": lit("#b8cfde")}}, "radius": lit(4)}}]}
    if title:
        vc["title"] = [{"properties": {"show": lit(True), "text": lit(title), "fontSize": lit(11), "bold": lit(True), "fontColor": {"solid": {"color": lit("#003e67")}}}}]
    else:
        vc["title"] = [{"properties": {"show": lit(False)}}]
    if vtype == "textbox":
        vc = {"background": [{"properties": {"show": lit(False)}}], "title": [{"properties": {"show": lit(False)}}]}
        if bg:
            vc["background"] = [{"properties": {"show": lit(True), "color": {"solid": {"color": lit(bg)}}, "transparency": lit(0)}}]
    sv["vcObjects"] = vc
    if single_extra:
        sv.update(single_extra)
    pos = {"x": x, "y": y, "z": _n[0] * 100, "width": w, "height": h}
    cfg = {"name": name, "layouts": [{"id": 0, "position": pos}], "singleVisual": sv}
    return {"x": x, "y": y, "z": _n[0] * 100, "width": w, "height": h, "config": json.dumps(cfg), "filters": "[]"}


def text(x, y, w, h, runs, bg=None):
    """runs: list of paragraphs, each a list of (text, size, bold, color)"""
    paras = [{"textRuns": [{"value": t, "textStyle": {"fontSize": f"{s}pt", "fontWeight": "bold" if b else "normal", "color": c, "fontFamily": "Segoe UI"}}
                           for t, s, b, c in p]} for p in runs]
    return visual("textbox", x, y, w, h, objects={"general": [{"properties": {"paragraphs": paras}}]}, bg=bg)


def M(p):
    return (MEASURE_TABLE, p, "m")


def C(e, p):
    return (e, p, "c")


def slicer(x, y, w, h, entity, prop, title, select=None, single=False, dropdown=False):
    obj = {"data": [{"properties": {"mode": lit("Dropdown" if dropdown else "Basic")}}],
           "header": [{"properties": {"show": lit(False)}}],
           "selection": [{"properties": {"singleSelect": lit(single)}}]}
    if not dropdown:
        obj["general"] = [{"properties": {"orientation": {"expr": {"Literal": {"Value": "1D"}}}}}]
    if select:
        flt = {"Version": 2, "From": [{"Name": "s", "Entity": entity, "Type": 0}], "Where": [{"Condition": {"In": {
            "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "s"}}, "Property": prop}}],
            "Values": [[{"Literal": {"Value": "'%s'" % select}}]]}}}]}
        obj.setdefault("general", [{"properties": {}}])[0]["properties"]["filter"] = {"filter": flt}
    # Method and Scenario follow the reader from page to page; the other slicers stay local to their page
    sync = {"syncGroup": {"groupName": entity, "fieldChanges": True, "filterChanges": True}} if entity in ("Method", "Scenario") else None
    return visual("slicer", x, y, w, h, {"Values": [C(entity, prop)]}, title=title, objects=obj, single_extra=sync)


BLUE, NAVY, LIGHT, RED = "#005288", "#003e67", "#0078ae", "#c41230"


def card(x, y, w, h, measure, title):
    return visual("card", x, y, w, h, {"Values": [M(measure)]}, title=title,
                  objects={"categoryLabels": [{"properties": {"show": lit(False)}}],
                           "labels": [{"properties": {"fontSize": lit(26), "labelDisplayUnits": lit(1), "color": {"solid": {"color": lit(BLUE)}}}}]})


INK, MUTED = "#191919", "#666666"
FOOT = "Bryce Jacobs-Shannon. Independent analysis of public OPM and CRS data; not an official DHS product. Stage days, dropout rates and retention effects are illustrative assumptions."


def header(title, sub, w=900):
    return [text(0, 0, 1280, 84, [[("", 8, False, "#ffffff")]], bg=BLUE),
            text(0, 84, 1280, 5, [[("", 1, False, "#ffffff")]], bg=RED),
            text(24, 10, w, 70, [[(title, 20, True, "#ffffff")], [(sub, 10, False, "#d6e3ec")]]),
            text(24, 692, 1232, 26, [[(FOOT, 8, False, "#5a5b5d")]])]


def pages():
    labels_on = {"labels": [{"properties": {"show": lit(True), "labelDisplayUnits": lit(1)}}]}
    wrap = {"values": [{"properties": {"wordWrap": lit(True)}}], "columnHeaders": [{"properties": {"wordWrap": lit(True)}}]}
    overview = header("DHS hiring requirement, FY2027", "Hires each component needs by September 30, 2027. Pick a scenario and an attrition method.", 600) + [
        slicer(640, 14, 296, 62, "Method", "Method", "Attrition method", select="Component rate", single=True),
        slicer(952, 14, 304, 62, "Scenario", "Scenario", "Scenario", select="Plan", single=True),
        card(24, 92, 296, 104, "Required entries on duty", "Hires needed (entries on duty)"),
        card(336, 92, 296, 104, "Expected separations", "Expected separations"),
        card(648, 92, 296, 104, "Tentative offers", "Tentative offers to make"),
        card(960, 92, 296, 104, "Time-to-hire (days)", "Time-to-hire, weighted (days)"),
        visual("clusteredBarChart", 24, 208, 500, 474, {"Category": [C("Component", "Component")], "Y": [M("Required entries on duty")]},
               title="Hires needed by component", sort=(MEASURE_TABLE, "Required entries on duty", "m", 2), objects=labels_on),
        visual("tableEx", 536, 208, 720, 372, {"Values": [C("Component", "Component"), M("On-board Sep 2026"), M("Target Sep 2027"), M("Expected separations"),
               M("Required entries on duty"), M("Tentative offers")]},
               title="Requirement by component",
               objects={**wrap, "columnWidth": [{"properties": {"value": lit(v)}, "selector": {"metadata": k}} for k, v in {
                   "Component.Component": 140, "Separations.On-board Sep 2026": 108, "Separations.Target Sep 2027": 108, "Separations.Expected separations": 112,
                   "Separations.Required entries on duty": 116, "Separations.Tentative offers": 108}.items()]}),
        visual("tableEx", 536, 590, 720, 92, {"Values": [M("Reconciliation")]}, objects={**wrap, "total": [{"properties": {"totals": lit(False)}}], "columnWidth": [{"properties": {"value": lit(690)}, "selector": {"metadata": "Separations.Reconciliation"}}]}),
    ]
    roster = header("Workforce roster, September 2026", "On-board headcount by component, occupation, length of service and age. Expand a component for its occupations; export from a visual's menu.") + [
        slicer(24, 92, 296, 62, "Component", "Component", "Component", dropdown=True),
        slicer(336, 92, 296, 62, "Occupation", "Occupation", "Occupational series", dropdown=True),
        slicer(648, 92, 296, 62, "Tenure", "Tenure", "Length of service", dropdown=True),
        slicer(960, 92, 296, 62, "Age", "Age", "Age", dropdown=True),
        card(24, 166, 296, 90, "Headcount", "On board, September 2026"),
        card(336, 166, 296, 90, "Occupational series", "Series shown (top 45 plus other)"),
        card(648, 166, 296, 90, "Headcount under one year", "With under one year of service"),
        card(960, 166, 296, 90, "Headcount share under one year", "Share with under one year of service"),
        visual("pivotTable", 24, 268, 640, 414, {"Rows": [C("Component", "Component"), C("Occupation", "Occupation")], "Columns": [C("Tenure", "Tenure")],
               "Values": [M("Headcount")]}, title="Headcount by component and length of service",
               objects={"rowHeaders": [{"properties": {"showExpandCollapseButtons": lit(True)}}]}),
        visual("tableEx", 676, 268, 580, 414, {"Values": [C("Occupation", "Occupation"), M("Headcount"), M("Share of headcount"), M("Headcount share under one year")]}, title="Headcount by occupational series", sort=(MEASURE_TABLE, "Headcount", "m", 2),
               objects={**wrap, "columnWidth": [{"properties": {"value": lit(190)}, "selector": {"metadata": "Occupation.Occupation"}},
                   {"properties": {"value": lit(110)}, "selector": {"metadata": "Separations.Share of headcount"}},
                   {"properties": {"value": lit(130)}, "selector": {"metadata": "Separations.Headcount share under one year"}}]}),
    ]
    attr = header("Attrition drill-down, FY2026", "DHS separations from OPM's record-level files, October 2025 to September 2026. Select any bar to filter the others; Ctrl+click to add.") + [
        slicer(940, 14, 316, 62, "Component", "Component", "Component", dropdown=True),
        card(24, 92, 296, 96, "Separations", "Separations"),
        card(336, 92, 296, 96, "Attrition rate", "Attrition rate"),
        card(648, 92, 296, 96, "Share under one year", "Share with under one year of service"),
        card(960, 92, 296, 96, "Quit share", "Share who quit"),
        visual("clusteredBarChart", 24, 200, 400, 482, {"Category": [C("Occupation", "Occupation")], "Y": [M("Separations")]},
               title="By occupational series", sort=(MEASURE_TABLE, "Separations", "m", 2),
               objects={"categoryAxis": [{"properties": {"maxMarginFactor": lit(50)}}]}),
        visual("clusteredColumnChart", 436, 200, 404, 235, {"Category": [C("Tenure", "Tenure")], "Y": [M("Separations")]},
               title="By length of service", sort=("Tenure", "Tenure", "c", 1), objects=labels_on),
        visual("clusteredBarChart", 852, 200, 404, 235, {"Category": [C("Separation type", "Separation type")], "Y": [M("Separations")]},
               title="By reason", sort=(MEASURE_TABLE, "Separations", "m", 2), objects={**labels_on, "dataPoint": [{"properties": {"fill": {"solid": {"color": lit(LIGHT)}}}}]}),
        visual("clusteredColumnChart", 436, 447, 404, 235, {"Category": [C("Month", "Month")], "Y": [M("Separations")]},
               title="By month processed", sort=("Month", "Month", "c", 1)),
        visual("clusteredBarChart", 852, 447, 404, 235, {"Category": [C("Component", "Component")], "Y": [M("Attrition rate")]},
               title="Attrition rate by component", sort=(MEASURE_TABLE, "Attrition rate", "m", 2), objects={**labels_on, "dataPoint": [{"properties": {"fill": {"solid": {"color": lit("#5e9732")}}}}]}),
    ]
    tth = header("Time-to-hire against the 80-day standard", "Calendar days by stage, today and under the plan, against OPM's targets. Stage days are assumed.", 670) + [
        slicer(700, 14, 556, 62, "Track", "Track", "Hiring track", select="Standard GS", single=True),
        card(24, 92, 296, 96, "Days today", "Days today"),
        card(336, 92, 296, 96, "Days under plan", "Days under the plan"),
        card(648, 92, 296, 96, "OPM target days", "OPM standard (days)"),
        card(960, 92, 296, 96, "Days saved", "Days saved by the plan"),
        visual("clusteredBarChart", 24, 200, 560, 482, {"Category": [C("Hiring stage", "Stage")], "Y": [M("Days today"), M("Days under plan"), M("OPM target days")]},
               title="Days by stage", sort=("Hiring stage", "Stage", "c", 1),
               objects={"categoryAxis": [{"properties": {"maxMarginFactor": lit(40)}}]}),
        visual("tableEx", 596, 200, 660, 482, {"Values": [C("Hiring stage", "Stage"), M("Days today"), M("Days under plan"), M("OPM target days"), C("Hiring stage", "Action")]},
               title="What changes at each stage", objects={**wrap, "columnWidth": [
                   {"properties": {"value": lit(150)}, "selector": {"metadata": "Hiring stage.Stage"}},
                   {"properties": {"value": lit(280)}, "selector": {"metadata": "Hiring stage.Action"}}]}),
    ]
    checks = header("Sensitivity and benchmark", "How far the Plan-scenario offer count moves when one input changes, and DHS attrition against other large agencies in FY2026.") + [
        visual("clusteredBarChart", 24, 92, 610, 300, {"Category": [C("Sensitivity", "Input")], "Series": [C("Sensitivity", "Direction")], "Y": [M("Offers change vs base")]},
               title="Change in tentative offers when one input moves, or the attrition method is switched", sort=("Sensitivity", "Input", "c", 1), objects=labels_on),
        visual("tableEx", 24, 404, 610, 278, {"Values": [C("Sensitivity", "Input"), C("Sensitivity", "Direction"), M("Hires change vs base"), M("Tentative offers"), M("Offers change vs base"), M("Offers change per 1% move")]}, title="Sensitivity detail: each row is a separate what-if", objects={**wrap, "total": [{"properties": {"totals": lit(False)}}], "columnWidth": [{"properties": {"value": lit(v)}, "selector": {"metadata": k}} for k, v in {"Sensitivity.Input": 140, "Sensitivity.Direction": 62, "Separations.Hires change vs base": 88, "Separations.Tentative offers": 84, "Separations.Offers change vs base": 92, "Separations.Offers change per 1% move": 104}.items()]}),
        visual("clusteredBarChart", 646, 92, 610, 590, {"Category": [C("Benchmark", "Agency")], "Y": [M("Agency attrition rate"), M("Agency quit rate")]},
               title="FY2026 attrition and quit rates, agencies with 40,000 or more staff", sort=(MEASURE_TABLE, "Agency attrition rate", "m", 2)),
    ]
    status_col = {"properties": {"fontColor": {"solid": {"color": {"expr": {"Measure": {"Expression": {"SourceRef": {"Entity": MEASURE_TABLE}}, "Property": "Status colour"}}}}},
                                 "bold": lit(True)},
                  "selector": {"data": [{"dataViewWildcard": {"matchingOption": 1}}], "metadata": "Separations.Status"}}

    def widths(**kw):
        return [{"properties": {"value": lit(v)}, "selector": {"metadata": k}} for k, v in kw.items()]
    big = {"values": [{"properties": {"wordWrap": lit(True), "fontSize": lit(12)}}], "columnHeaders": [{"properties": {"wordWrap": lit(True)}}],
           "total": [{"properties": {"totals": lit(False)}}]}
    summary = header("Executive summary", "Six key points and four decisions, written from the data. They follow the scenario and method.", 600) + [
        slicer(640, 14, 296, 62, "Method", "Method", "Attrition method", select="Component rate", single=True),
        slicer(952, 14, 304, 62, "Scenario", "Scenario", "Scenario", select="Plan", single=True),
        visual("tableEx", 24, 92, 1232, 96, {"Values": [M("Bottom line")]}, objects={**big, "columnWidth": widths(**{"Separations.Bottom line": 1190})}),
        visual("tableEx", 24, 200, 760, 482, {"Values": [C("Key point", "Key point"), M("Key point text")]}, title="Key points", sort=("Key point", "Key point", "c", 1),
               objects={**big, "columnWidth": widths(**{"Key point.Key point": 210, "Separations.Key point text": 510})}),
        visual("tableEx", 796, 200, 460, 482, {"Values": [C("Decision", "Decision"), M("Decision text")]}, title="Decisions for leadership", sort=("Decision", "Decision", "c", 1),
               objects={**big, "columnWidth": widths(**{"Decision.Decision": 100, "Separations.Decision text": 320})}),
    ]
    act = header("Where to act", "Each component's hiring need against the hires it made in FY2026, with a status and an action.", 600) + [
        slicer(640, 14, 296, 62, "Method", "Method", "Attrition method", select="Component rate", single=True),
        slicer(952, 14, 304, 62, "Scenario", "Scenario", "Scenario", select="Plan", single=True),
        card(24, 92, 296, 96, "Required entries on duty", "Hires needed, yearly rate"),
        card(336, 92, 296, 96, "Hires FY2026 (actual)", "Hired in FY2026"),
        card(648, 92, 296, 96, "Components that must speed up", "Components that must speed up"),
        card(960, 92, 296, 96, "Components with capacity to spare", "Components with capacity to spare"),
        visual("clusteredBarChart", 24, 200, 440, 482, {"Category": [C("Component", "Component")], "Y": [M("Required entries on duty"), M("Hires FY2026 (actual)")]},
               title="Hires needed against last year's hires", sort=(MEASURE_TABLE, "Required entries on duty", "m", 2)),
        visual("tableEx", 476, 200, 780, 482, {"Values": [C("Component", "Component"), M("Status"), M("Hires needed vs FY2026 hires"), M("Monthly gap vs FY2026"), M("Action")]},
               title="What to do, by component", sort=(MEASURE_TABLE, "Hires needed vs FY2026 hires", "m", 2),
               objects={"values": wrap["values"] + [status_col], "columnHeaders": wrap["columnHeaders"], "total": [{"properties": {"totals": lit(False)}}], "columnWidth": widths(**{"Component.Component": 110, "Separations.Status": 120, "Separations.Hires needed vs FY2026 hires": 80,
                                                        "Separations.Monthly gap vs FY2026": 80, "Separations.Action": 350})}),
    ]
    brief = header("Component brief", "Pick one component. Export to PDF from the File menu.", 380) + [
        slicer(420, 14, 210, 62, "Component", "Component", "Component", select="USCIS", single=True, dropdown=True),
        slicer(642, 14, 296, 62, "Method", "Method", "Attrition method", select="Component rate", single=True),
        slicer(950, 14, 306, 62, "Scenario", "Scenario", "Scenario", select="Plan", single=True),
        visual("tableEx", 24, 92, 1232, 96, {"Values": [M("Brief lead")]}, objects={**big, "columnWidth": widths(**{"Separations.Brief lead": 1190})}),
        card(24, 312, 195, 90, "On-board Sep 2026", "On board"),
        card(231, 312, 195, 90, "Target Sep 2027", "Target"),
        card(438, 312, 195, 90, "Expected separations", "Expected separations"),
        card(645, 312, 195, 90, "Required entries on duty", "Entries on duty needed"),
        card(852, 312, 195, 90, "Tentative offers", "Tentative offers"),
        card(1059, 312, 197, 90, "Time-to-hire (days)", "Time-to-hire (days)"),
        visual("clusteredBarChart", 24, 414, 610, 268, {"Category": [C("Occupation", "Occupation")], "Y": [M("Separations")]},
               title="Occupations losing the most people, FY2026", sort=(MEASURE_TABLE, "Separations", "m", 2),
               objects={"categoryAxis": [{"properties": {"maxMarginFactor": lit(45)}}]}),
        visual("clusteredBarChart", 646, 414, 610, 268, {"Category": [C("Separation type", "Separation type")], "Y": [M("Separations")]},
               title="Why people left in FY2026", sort=(MEASURE_TABLE, "Separations", "m", 2),
               objects={**labels_on, "dataPoint": [{"properties": {"fill": {"solid": {"color": lit(LIGHT)}}}}]}),
        visual("tableEx", 24, 200, 1232, 100, {"Values": [C("Component", "Component"), M("Status"), M("Action")]}, title="Recommended action",
               objects={**big, "values": big["values"] + [status_col], "columnWidth": widths(**{"Component.Component": 130, "Separations.Status": 150, "Separations.Action": 910})}),
    ]
    predict = header("Predictive attrition model", "Separation rate by group of staff, from OPM record-level files. Separate from the scenario model: the Method and Scenario choices do not change it.") + [
        visual("tableEx", 24, 92, 1232, 96, {"Values": [M("Model lead")]}, objects={**big, "columnWidth": widths(**{"Separations.Model lead": 1190})}),
        card(24, 198, 296, 92, "Model forecast FY2027", "Expected separations, FY2027 (model)"),
        card(336, 198, 296, 92, "Model riskiest tenth", "Leavers in riskiest tenth (%.1f times chance)" % LIFT_X),
        card(648, 198, 296, 92, "Benchmark riskiest tenth", "Same test, component rate (benchmark)"),
        card(960, 198, 296, 92, "Model error", "Error on the DHS total, FY2026 test"),
        visual("clusteredBarChart", 24, 300, 396, 382, {"Category": [C("Model ratio", "Group")], "Y": [M("Rate ratio")]},
               title="What raises or lowers the rate (1.0 = reference group)", sort=(MEASURE_TABLE, "Rate ratio", "m", 2),
               objects={**labels_on, "categoryAxis": [{"properties": {"maxMarginFactor": lit(45)}}]}),
        visual("tableEx", 432, 300, 412, 186, {"Values": [C("Model test", "Method"), M("Variation explained"), M("Leavers in riskiest tenth"), M("Error on DHS total")]},
               title="Out-of-sample test on " + TEST_LBL + " (variation explained is deviance)", sort=("Model test", "Method", "c", 1),
               objects={**wrap, "total": [{"properties": {"totals": lit(False)}}],
                        "columnWidth": widths(**{"Model test.Method": 150, "Separations.Variation explained": 74, "Separations.Leavers in riskiest tenth": 82, "Separations.Error on DHS total": 70})}),
        visual("clusteredColumnChart", 432, 496, 412, 186, {"Category": [C("Model risk group", "Tenth")], "Y": [M("Predicted rate"), M("Actual rate")]},
               title="Predicted and actual rate, by tenth of staff", sort=("Model risk group", "Tenth", "c", 1),
               objects={"categoryAxis": [{"properties": {"axisType": lit("Categorical")}}]}),
        visual("tableEx", 856, 300, 400, 382, {"Values": [C("Model component", "Component"), M("Model predicted FY2026"), M("Model actual FY2026"), M("Model error"), M("Model forecast FY2027")]},
               title="By component: FY2026 test and FY2027 forecast", sort=(MEASURE_TABLE, "Model actual FY2026", "m", 2),
               objects={**wrap, "columnWidth": widths(**{"Model component.Component": 112, "Separations.Model predicted FY2026": 68, "Separations.Model actual FY2026": 62, "Separations.Model error": 58, "Separations.Model forecast FY2027": 68})}),
    ]
    out = []
    for i, (title, vs) in enumerate((("Summary", summary), ("Overview", overview), ("Where to act", act), ("Roster", roster), ("Attrition drill-down", attr),
                                     ("Time to hire", tth), ("Sensitivity and benchmark", checks), ("Component brief", brief), ("Predictive model", predict))):
        out.append({"name": "ReportSection%d" % i if i else "ReportSection", "displayName": title, "displayOption": 1, "width": 1280, "height": 720,
                    "ordinal": i, "config": json.dumps({"objects": {"background": [{"properties": {"color": {"solid": {"color": lit("#eaf1f6")}}, "transparency": lit(0)}}]}}),
                    "filters": "[]", "visualContainers": vs})
    return out


THEME = {
    "name": "DHS Workforce Planning",
    # DHS colour palette (dhs.gov colour-palette page); no grid lines on any chart
    "dataColors": ["#005288", "#5e9732", "#0078ae", "#8c8e90", "#5a5b5d", "#003e67", "#b8cfde", "#c0c2c4"],
    "background": "#ffffff", "tableAccent": "#005288",
    "foreground": "#003e67", "foregroundNeutralSecondary": "#5a5b5d", "backgroundLight": "#eaf1f6", "backgroundNeutral": "#b8cfde",
    "visualStyles": {
        "*": {"*": {"categoryAxis": [{"gridlineShow": False}], "valueAxis": [{"gridlineShow": False}]}},
        "tableEx": {"*": {
            "columnHeaders": [{"backColor": {"solid": {"color": "#005288"}}, "fontColor": {"solid": {"color": "#ffffff"}}, "bold": True}],
            "values": [{"fontColorPrimary": {"solid": {"color": "#191919"}}, "fontColorSecondary": {"solid": {"color": "#191919"}},
                        "backColorPrimary": {"solid": {"color": "#ffffff"}}, "backColorSecondary": {"solid": {"color": "#eaf1f6"}}}],
            "total": [{"fontColor": {"solid": {"color": "#003e67"}}, "backColor": {"solid": {"color": "#d6e3ec"}}}],
            "grid": [{"gridVertical": False, "gridHorizontalColor": {"solid": {"color": "#d6e3ec"}}, "outlineColor": {"solid": {"color": "#005288"}}}]}},
        "pivotTable": {"*": {
            "columnHeaders": [{"backColor": {"solid": {"color": "#005288"}}, "fontColor": {"solid": {"color": "#ffffff"}}, "bold": True}],
            "rowHeaders": [{"fontColor": {"solid": {"color": "#003e67"}}, "bold": True}],
            "values": [{"fontColorPrimary": {"solid": {"color": "#191919"}}, "fontColorSecondary": {"solid": {"color": "#191919"}},
                        "backColorSecondary": {"solid": {"color": "#eaf1f6"}}}]}},
        "slicer": {"*": {"items": [{"fontColor": {"solid": {"color": "#003e67"}}, "background": {"solid": {"color": "#ffffff"}}}]}},
    },
    "textClasses": {"label": {"fontFace": "Segoe UI", "color": "#444444"}, "callout": {"fontFace": "Segoe UI Semibold", "color": "#191919"},
                    "title": {"fontFace": "Segoe UI Semibold", "color": "#191919"}},
}


def write(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(obj, str):
            f.write(obj)
        else:
            json.dump(obj, f, indent=2)


def platform(kind):
    return {"$schema": "https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json",
            "metadata": {"type": kind, "displayName": NAME}, "config": {"version": "2.0", "logicalId": str(uuid.uuid5(uuid.NAMESPACE_URL, NAME + kind))}}


def project():
    p = os.path.join(ROOT, "powerbi")
    sm, rp = os.path.join(p, NAME + ".SemanticModel"), os.path.join(p, NAME + ".Report")
    write(os.path.join(p, NAME + ".pbip"), {"version": "1.0", "artifacts": [{"report": {"path": NAME + ".Report"}}], "settings": {"enableAutoRecovery": True}})
    write(os.path.join(p, ".gitignore"), "**/.pbi/localSettings.json\n**/.pbi/cache.abf\n")
    write(os.path.join(sm, "definition.pbism"), {"version": "1.0", "settings": {}})
    write(os.path.join(sm, ".platform"), platform("SemanticModel"))
    write(os.path.join(sm, "model.bim"), model())
    write(os.path.join(rp, "definition.pbir"), {"version": "1.0", "datasetReference": {"byPath": {"path": "../" + NAME + ".SemanticModel"}}})
    write(os.path.join(rp, ".platform"), platform("Report"))
    write(os.path.join(rp, "StaticResources", "RegisteredResources", "theme.json"), THEME)
    cfg = {"version": "5.43", "activeSectionIndex": 0,
           "themeCollection": {"customTheme": {"name": "theme.json", "version": "5.43", "type": 1}},
           "settings": {"useStylableVisualContainerHeader": True, "exportDataMode": 1, "useNewFilterPaneExperience": True}}
    write(os.path.join(rp, "report.json"), {
        "config": json.dumps(cfg), "layoutOptimization": 0,
        "resourcePackages": [{"resourcePackage": {"name": "RegisteredResources", "type": 1, "disabled": False,
                              "items": [{"name": "theme.json", "path": "theme.json", "type": 202}]}}],
        "sections": pages()})
    print("powerbi/%s.pbip written" % NAME)


if __name__ == "__main__":
    export(load())
    export_model()
    project()
