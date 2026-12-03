"""Rebuild data/dhs-data.js from OPM Federal Workforce Data.

Downloads the twelve monthly Separations and Accessions files for a fiscal year
and the two September Employment snapshots that bracket it, keeps DHS records
(plus agency-level totals for the benchmark), and writes the aggregated dataset
the report reads. No authentication is needed.

    python scripts/refresh_data.py --fy 2026

Requires: pandas, pyarrow.  Source: https://data.opm.gov/get-data/api-access
"""
import argparse, json, os, urllib.request, datetime
import pandas as pd

BASE = "https://data.opm.gov/api/v1/files"
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
TYPES = ["Quit", "Retired", "Moved to another agency", "Terminated or appointment expired", "Other"]
BANDS = ["Under 1 year", "1 to 2 years", "2 to 5 years", "5 to 10 years", "10 to 20 years", "20 years or more"]
AGES = ["Under 30", "30 to 39", "40 to 49", "50 to 59", "60 or older", "Not reported"]
TOP_OCC = 45


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "python-urllib"})
    return urllib.request.urlopen(req, timeout=600)


def download(dataset, year, month, raw):
    """Fetch the current version of one monthly file unless it is already on disk."""
    path = os.path.join(raw, f"{dataset}_{year}_{month:02d}.parquet")
    if os.path.exists(path):
        return path
    meta = json.load(get(f"{BASE}/{dataset}?current=true&year={year}"))
    hit = [f for f in meta if int(f["year"]) == year and int(f["month"]) == month]
    if not hit:
        raise SystemExit(f"OPM has not published {dataset} for {year}-{month:02d} yet")
    f = hit[0]
    with get(f"{BASE}/{dataset}/{f['year']}/{f['month']}/{f['version']}/download") as r, open(path, "wb") as w:
        while chunk := r.read(1 << 20):
            w.write(chunk)
    print("downloaded", os.path.basename(path))
    return path


def sep_type(cat):
    if cat == "QUIT": return 0
    if cat.startswith("RETIREMENT"): return 1
    if cat.startswith("TRANSFER"): return 2
    if cat.startswith("TERMINATION"): return 3
    return 4


def band(years):
    if pd.isna(years): return 0
    for i, top in enumerate((1, 2, 5, 10, 20)):
        if years < top: return i
    return 5


def age(bracket):
    digits = "".join(ch for ch in str(bracket)[:2] if ch.isdigit())
    if not digits: return 5
    if str(bracket).upper().startswith("LESS"): return 0
    n = int(digits)
    return 0 if n < 30 else 1 if n < 40 else 2 if n < 50 else 3 if n < 60 else 4


def state(abbr):
    return "Not released" if abbr in ("REDACTED", "NDR", None) or pd.isna(abbr) or str(abbr).strip() in ("", "*") else abbr


def title(s):
    small = {"And", "Of", "The", "In", "For"}
    words = [w.capitalize() for w in str(s).replace(" SERIES", "").split()]
    return " ".join(w.lower() if w in small and i else w for i, w in enumerate(words))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fy", type=int, default=2026, help="fiscal year (Oct to Sep) to load")
    ap.add_argument("--raw", default="data/raw", help="folder for downloaded OPM files")
    ap.add_argument("--out", default="data/dhs-data.js")
    a = ap.parse_args()
    os.makedirs(a.raw, exist_ok=True)

    months = [(a.fy - 1, m) for m in (10, 11, 12)] + [(a.fy, m) for m in range(1, 10)]
    dims = ["agency_code", "agency_subelement_code", "agency_subelement", "count", "occupational_series",
            "occupational_series_code", "duty_station_state_abbreviation", "length_of_service_years", "age_bracket"]
    parts, hires = [], []
    agency = {}  # agency code -> name, separations, quits, on-board at start and end: the benchmark

    def tally(df, key, quits=False):
        allgov = agency.setdefault("ALL", {"tot": 0, "quit": 0, "e25": 0, "e26": 0, "name": "Government-wide"})
        allgov[key] += int(pd.to_numeric(df["count"]).sum())
        if quits:
            allgov["quit"] += int(pd.to_numeric(df.loc[df.separation_category == "QUIT", "count"]).sum())
        df = df[df.cfo_act_agency_indicator.str.upper().str.startswith("CFO")]
        n = pd.to_numeric(df["count"])
        for code, v in n.groupby(df["agency_code"]).sum().items():
            agency.setdefault(code, {"tot": 0, "quit": 0, "e25": 0, "e26": 0})[key] += int(v)
        if quits:
            for code, v in n[df.separation_category == "QUIT"].groupby(df["agency_code"]).sum().items():
                agency[code]["quit"] += int(v)
        for code, name in df.drop_duplicates("agency_code").set_index("agency_code")["agency"].items():
            agency[code]["name"] = name

    bcols = ["agency", "cfo_act_agency_indicator"]
    for i, (y, m) in enumerate(months):
        x = pd.read_parquet(download("separations", y, m, a.raw), columns=dims + bcols + ["separation_category", "drp_indicator"])
        tally(x, "tot", quits=True)
        x = x[x.agency_code == "HS"].copy()
        x["m"] = i
        parts.append(x)
        h = pd.read_parquet(download("accessions", y, m, a.raw), columns=["agency_code", "agency_subelement_code", "count"])
        hires.append(h[h.agency_code == "HS"])
    sep = pd.concat(parts)
    hires = pd.concat(hires)
    hired = pd.to_numeric(hires["count"]).groupby(hires["agency_subelement_code"]).sum()
    emp = {}
    for tag, y in (("start", a.fy - 1), ("end", a.fy)):
        e = pd.read_parquet(download("employment", y, 9, a.raw), columns=dims + bcols)
        tally(e, "e25" if tag == "start" else "e26")
        emp[tag] = e[e.agency_code == "HS"].copy()

    for df in [sep, emp["start"], emp["end"]]:
        df["n"] = pd.to_numeric(df["count"])
        df["b"] = pd.to_numeric(df["length_of_service_years"], errors="coerce").map(band)
        df["a"] = df["age_bracket"].map(age)
        df["s"] = df["duty_station_state_abbreviation"].map(state)
    sep["t"] = sep["separation_category"].map(sep_type)
    sep["los"] = pd.to_numeric(sep["length_of_service_years"], errors="coerce")

    # occupations: the most common series by separations keep their own row, the rest fold into one
    occ_tot = sep.groupby("occupational_series_code")["n"].sum().sort_values(ascending=False)
    keep = [c for c in occ_tot.index if str(c).strip().isdigit()][:TOP_OCC]
    names = sep.drop_duplicates("occupational_series_code").set_index("occupational_series_code")["occupational_series"]
    occ = [f"{c} {title(names[c])}" for c in keep] + ["Other or not reported"]
    oi = {c: i for i, c in enumerate(keep)}
    states = sorted((set(sep["s"]) | set(emp["end"]["s"])) - {"Not released"}) + ["Not released"]
    si = {s: i for i, s in enumerate(states)}
    for df in [sep, emp["start"], emp["end"]]:
        df["o"] = df["occupational_series_code"].map(lambda c: oi.get(c, len(keep)))
        df["si"] = df["s"].map(si)

    codes = sorted(emp["start"]["agency_subelement_code"].unique())
    ci = {c: i for i, c in enumerate(codes)}
    comp_names = emp["start"].drop_duplicates("agency_subelement_code").set_index("agency_subelement_code")["agency_subelement"]
    summary = []
    for c in codes:
        g = sep[sep.agency_subelement_code == c]
        by_t = g.groupby("t")["n"].sum()
        summary.append({
            "code": c, "opmName": title(comp_names[c]),
            "e25": int(emp["start"].loc[emp["start"].agency_subelement_code == c, "n"].sum()),
            "e26": int(emp["end"].loc[emp["end"].agency_subelement_code == c, "n"].sum()),
            "tot": int(g["n"].sum()), "quit": int(by_t.get(0, 0)), "ret": int(by_t.get(1, 0)), "tr": int(by_t.get(2, 0)),
            "term": int(by_t.get(3, 0)), "oth": int(by_t.get(4, 0)),
            "drp": int(g.loc[g.drp_indicator == "Y", "n"].sum()), "early": int(g.loc[g.los < 2, "n"].sum()),
            "hired": int(hired.get(c, 0)),
        })

    sep["c"] = sep["agency_subelement_code"].map(ci)
    cube = sep.groupby(["c", "o", "m", "t", "b", "a", "si"])["n"].sum().reset_index()
    rows = [int(v) for rec in cube.itertuples(index=False) for v in rec]
    # on-board roster at the end of the year: component, occupation, tenure band, age band, headcount
    end = emp["end"]
    end["c"] = end["agency_subelement_code"].map(ci)
    roster = end.dropna(subset=["c"]).groupby(["c", "o", "b", "a"])["n"].sum().reset_index()
    onboard = [int(v) for rec in roster.itertuples(index=False) for v in rec]

    def avg_onboard(col):
        out = {}
        for tag in ("start", "end"):
            e = emp[tag]
            for (c, k), n in e.groupby([e["agency_subelement_code"].map(ci), col])["n"].sum().items():
                out.setdefault(int(c), {}).setdefault(int(k), 0)
                out[int(c)][int(k)] += n / 2
        return {c: {k: round(v, 1) for k, v in d.items()} for c, d in out.items()}

    data = {
        "fy": a.fy, "built": datetime.date.today().isoformat(),
        "start": f"Sep {a.fy - 1}", "end": f"Sep {a.fy}",
        "months": [f"{MON[m - 1]} {str(y)[2:]}" for y, m in months],
        "comps": summary, "occ": occ, "types": TYPES, "bands": BANDS, "ages": AGES, "states": states,
        "bench": sorted(({"code": k, "name": title(v["name"]), **{f: v[f] for f in ("e25", "e26", "tot", "quit")}}
                         for k, v in agency.items() if v["e25"] and v["e26"]), key=lambda r: r["code"]),
        "width": 8, "rows": rows, "onboardWidth": 5, "onboard": onboard,
        "emp": {"o": avg_onboard("o"), "b": avg_onboard("b"), "a": avg_onboard("a"), "si": avg_onboard("si")},
    }
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("// Generated by scripts/refresh_data.py from OPM Federal Workforce Data. Do not edit by hand.\n")
        f.write("window.DHS=" + json.dumps(data, separators=(",", ":")) + ";\n")
    print(f"wrote {a.out}: {len(cube):,} cube rows, {int(sep['n'].sum()):,} DHS separations, {int(roster['n'].sum()):,} on board, FY{a.fy}")


if __name__ == "__main__":
    main()
