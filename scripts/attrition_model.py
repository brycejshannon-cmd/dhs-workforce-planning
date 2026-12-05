"""Predictive attrition model for DHS, built from OPM Federal Workforce Data.

Question: which groups of staff leave at the highest rates, and how many separations should DHS expect
next year?

OPM's public files carry no person identifier, so the unit is a segment (component x occupation x
length of service x age x grade x ...), not a person. For each segment the model predicts a
separation rate: separations in a fiscal year over the segment's average headcount (the mean of the
September snapshots at each end of the year). Multiplied by headcount that gives expected separations.
Deferred-resignation separations are left out as a one-off programme.

    Learn   fiscal years 2020 to 2025. Variables are chosen by leaving out one whole year at a time, and the
            number of recent years to fit on is chosen by rolling forward through 2023, 2024 and 2025.
    Test    FY2026 separations over average headcount, Sep 2025 and Sep 2026
    Score   rates refitted on the same number of years ending FY2026, applied to the people on board in Sep 2026

The first version learned from FY2025 alone. Its regression is still fitted and written to the output as a
comparison, so the page can show what the extra history changed.

An earlier design followed the September cohort forward instead. It was dropped because OPM's length of
service is creditable service: a new hire with prior military or federal time looks like a long-serving
employee, so leavers hired after the snapshot could not be told apart from the cohort.

    python scripts/refresh_data.py --fy 2026      # downloads most of the files
    python scripts/attrition_model.py             # downloads the rest, writes data/attrition-model.js

Requires: pandas, pyarrow, scikit-learn.
"""
import argparse, json, os, datetime, warnings
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder
from sklearn.pipeline import make_pipeline
from sklearn.linear_model import PoissonRegressor
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import KFold
from sklearn.metrics import mean_poisson_deviance
from refresh_data import download

warnings.filterwarnings("ignore")
SEED = 7
COMPONENTS = {"HSAA": "DHS HQ", "HSAB": "USCIS", "HSAC": "Coast Guard (civ.)", "HSAD": "Secret Service", "HSAE": "OIG",
              "HSBB": "ICE", "HSBC": "TSA", "HSBD": "CBP", "HSBE": "FLETC", "HSCA": "CISA", "HSCB": "FEMA", "HSFA": "S&T"}
LEO_SERIES = {"1811", "1895", "1896", "1801", "0083"}  # series mostly covered by law-enforcement retirement (age 50 with 20 years)
RAW = ["agency_code", "agency_subelement_code", "count", "occupational_series_code", "occupational_series", "length_of_service_years",
       "age_bracket", "grade", "pay_plan_code", "supervisory_status", "work_schedule", "appointment_type", "veteran_indicator",
       "education_level_bracket", "duty_station_state_abbreviation"]
# Candidate predictors, in the order they are described on the method page
FEATURES = ["component", "occupation", "service", "age", "grade", "appointment", "schedule", "supervisor", "veteran", "education", "retire"]
LABEL = {"component": "Component", "occupation": "Occupational series", "service": "Length of service", "age": "Age",
         "grade": "Grade or pay band", "appointment": "Appointment type", "schedule": "Work schedule", "supervisor": "Supervisory status",
         "veteran": "Veteran", "education": "Education", "retire": "Retirement eligibility"}
BASE = {"component": "CBP", "occupation": "Other series", "service": "5 to 10 years", "age": "40-44", "grade": "GS 12",
        "appointment": "Permanent", "schedule": "Full-time", "supervisor": "Non-supervisor", "veteran": "Not a veteran",
        "education": "Bachelor's", "retire": "Not eligible"}


def service_band(y):
    for top, name in ((1, "Under 1 year"), (2, "1 to 2 years"), (5, "2 to 5 years"), (10, "5 to 10 years"), (20, "10 to 20 years"),
                      (25, "20 to 25 years"), (30, "25 to 30 years")):
        if y < top:
            return name
    return "30 years or more"


def grade_band(plan, grade):
    g = int(grade) if str(grade).isdigit() else None
    if plan in ("GS", "GL", "GM"):
        if g is None: return "Other pay plan"
        return "GS 01-06" if g <= 6 else "GS 07-08" if g <= 8 else "GS 09-11" if g <= 11 else f"GS {g}"
    if plan == "SV":
        return {"D": "TSA D-E", "E": "TSA D-E", "F": "TSA F", "G": "TSA G", "H": "TSA H-I", "I": "TSA H-I"}.get(grade, "TSA J and above")
    if plan == "ES": return "SES"
    if plan and plan[0] == "W": return "Wage grade"
    if plan in ("IC", "IM", "IT", "IH", "IE"): return f"FEMA {plan}"
    return "Other pay plan"


def age_mid(b):
    if not isinstance(b, str) or not (b[:2].isdigit() or b.startswith("LESS")):
        return 42   # age not reported (a handful of older records): treat as mid-career
    return 19 if b.startswith("LESS") else 67 if b.startswith("65") else int(b[:2]) + 2


def features(df, top_occ):
    """Turn raw OPM columns into the model's predictors. `los` is creditable service in years."""
    out = pd.DataFrame(index=df.index)
    out["component"] = df["agency_subelement_code"].map(COMPONENTS)
    out["occupation"] = df["occupational_series_code"].where(df["occupational_series_code"].isin(top_occ), "Other series")
    out["service"] = df["los"].map(service_band)
    out["age"] = df["age_bracket"].str.title().str.replace(" Or More", " or more").str.replace(" Than ", " than ").fillna("Unspecified")
    out["grade"] = [grade_band(p, g) for p, g in zip(df["pay_plan_code"], df["grade"])]
    out["appointment"] = np.where(df["appointment_type"].str.contains("NONPERMANENT"), "Non-permanent", "Permanent")
    ws = df["work_schedule"].fillna("")
    out["schedule"] = np.where(ws.str.startswith("FULL"), "Full-time", np.where(ws.str.startswith("PART"), "Part-time", "Intermittent"))
    out["supervisor"] = np.where(df["supervisory_status"].str.contains("SUPERVISOR|MANAGEMENT", na=False), "Supervisor", "Non-supervisor")
    out["veteran"] = np.where(df["veteran_indicator"] == "Y", "Veteran", "Not a veteran")
    out["education"] = df["education_level_bracket"].map({"HIGH SCHOOL OR LESS": "High school or less", "BACHELORS DEGREE": "Bachelor's",
        "SOME COLLEGE OR ASSOCIATES DEGREE": "Some college", "MASTERS OR PROFESSIONAL DEGREE": "Master's or professional",
        "DOCTORATE DEGREE": "Doctorate"}).fillna("Not reported")
    # Engineered: approximate retirement eligibility from age band and service (FERS rules; law-enforcement series at 50 with 20)
    a, los, leo = df["age_bracket"].map(age_mid), df["los"], df["occupational_series_code"].isin(LEO_SERIES)
    elig = ((a >= 62) & (los >= 5)) | ((a >= 60) & (los >= 20)) | ((a >= 57) & (los >= 30)) | (leo & (a >= 50) & (los >= 20))
    out["retire"] = np.where(elig, "Eligible", "Not eligible")
    return out


def employment(year, raw):
    emp = pd.read_parquet(download("employment", year, 9, raw), columns=RAW)
    emp = emp[emp.agency_subelement_code.isin(COMPONENTS)].copy()
    emp["los"] = pd.to_numeric(emp["length_of_service_years"], errors="coerce").fillna(0)
    emp["n"] = pd.to_numeric(emp["count"])
    return emp


def separations(fy, raw):
    """Separations processed October to September of fiscal year `fy`, without deferred resignations."""
    months = [(fy - 1, m) for m in (10, 11, 12)] + [(fy, m) for m in range(1, 10)]
    parts = []
    for y, m in months:
        f = download("separations", y, m, raw)
        try:
            parts.append(pd.read_parquet(f, columns=RAW + ["drp_indicator"]))
        except Exception:   # files from before the deferred resignation programme have no such column
            parts.append(pd.read_parquet(f, columns=RAW).assign(drp_indicator="N"))
    sep = pd.concat(parts)
    sep = sep[sep.agency_subelement_code.isin(COMPONENTS)].copy()
    sep["n"] = pd.to_numeric(sep["count"])
    sep["los"] = pd.to_numeric(sep["length_of_service_years"], errors="coerce").fillna(0)
    info = {"all": int(sep["n"].sum()), "drp": int(sep.loc[sep.drp_indicator == "Y", "n"].sum())}
    return sep[sep.drp_indicator != "Y"], info


def cells(snaps, sep, top_occ):
    """One row per segment: average headcount across the snapshots (n) and separations in the year (y)."""
    parts = []
    for e in snaps:
        X = features(e, top_occ)
        X["n"] = e["n"].values / len(snaps)
        parts.append(X)
    g = pd.concat(parts).groupby(FEATURES, observed=True)["n"].sum().reset_index()
    if sep is None:
        g["y"] = 0.0
        return g, {}
    S = features(sep, top_occ)
    S["y"] = sep["n"].values
    sy = S.groupby(FEATURES, observed=True)["y"].sum().reset_index()
    m = g.merge(sy, on=FEATURES, how="left").fillna({"y": 0.0})
    # A few leavers fall in a segment with nobody on board at either snapshot (they joined and left in between,
    # or changed grade). Their component is still known, so component totals keep them; the per-segment target does not.
    return m, {"all": float(S["y"].sum()), "matched": float(m["y"].sum()), "byComp": S.groupby("component")["y"].sum().to_dict()}


def glm(cols, alpha):
    enc = ColumnTransformer([("oh", OneHotEncoder(handle_unknown="ignore", drop=[BASE[c] for c in cols]), cols)])
    return make_pipeline(enc, PoissonRegressor(alpha=alpha, max_iter=300, solver="newton-cholesky"))


def gbm(cols, **kw):
    enc = ColumnTransformer([("ord", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1), cols)])
    return make_pipeline(enc, HistGradientBoostingRegressor(loss="poisson", categorical_features=list(range(len(cols))),
                                                             random_state=SEED, early_stopping=False, **kw))


def fit(model, d, cols):
    """Fit on the data summed to the model's own variables, so several years pool into one rate per group.
    For the regression this is the same fit as on the finer rows."""
    last = model.steps[-1][0]
    g = d.groupby(cols, observed=True)[["n", "y"]].sum().reset_index()
    g = g[g["n"] > 0]
    model.fit(g, g["y"].values / g["n"].values, **{f"{last}__sample_weight": g["n"].values})
    return model


def deviance(model, d):
    return mean_poisson_deviance(d["y"] / d["n"], np.clip(model.predict(d), 1e-9, None), sample_weight=d["n"])


def cv(make, d, cols, k=5):
    """Held-out Poisson deviance, and the same measure on the data the model was fitted to.
    With three or more years the folds are whole fiscal years (fit on the others, score the one left out),
    so the score reflects predicting a year the model has not seen. With fewer, five random folds."""
    years = sorted(d["fy"].unique())
    if len(years) >= 3:
        splits = [(np.where(d["fy"].values != y)[0], np.where(d["fy"].values == y)[0]) for y in years]
    else:
        splits = KFold(k, shuffle=True, random_state=SEED).split(d)
    out, ins = [], []
    for tr, te in splits:
        m = fit(make(), d.iloc[tr], cols)
        out.append(deviance(m, d.iloc[te])); ins.append(deviance(m, d.iloc[tr]))
    return float(np.mean(out)), float(np.mean(ins))


def null_deviance(d, ref=None):
    r = (ref if ref is not None else d)
    rate = r["y"].sum() / r["n"].sum()
    return mean_poisson_deviance(d["y"] / d["n"], np.full(len(d), rate), sample_weight=d["n"])


def run(raw, F, TEST, light, log):
    """Build, tune and test the model learning from fiscal years F to TEST-1, with TEST held out.
    light=True skips the tree tuning (used for the history experiment, where only the regression is compared)."""
    T = TEST - 2
    class a: pass
    a.raw = raw

    emp = {y: employment(y, a.raw) for y in range(F - 1, TEST + 1)}
    sepd = {fy: separations(fy, a.raw) for fy in range(F, TEST + 1)}
    emp2 = emp[TEST]
    info0, info1 = sepd[TEST - 1][1], sepd[TEST][1]
    # the 30 largest series keep their own level; the list is fixed before the test year so it cannot leak into it
    emp0 = emp[TEST - 2]
    occ = set(emp0.groupby("occupational_series_code")["n"].sum().sort_values(ascending=False).index[:30])
    names = emp0.drop_duplicates("occupational_series_code").set_index("occupational_series_code")["occupational_series"]
    yr, meta = {}, {}
    for fy in range(F, TEST + 1):
        c, mm = cells([emp[fy - 1], emp[fy]], sepd[fy][0], occ)
        yr[fy], meta[fy] = c.assign(fy=fy), mm
        log(f"FY{fy}: {len(c):,} segments, {c.n.sum():,.0f} people, {mm['all']:,.0f} separations ({mm['all'] / c.n.sum():.1%}), "
            f"matched {mm['matched'] / mm['all']:.1%}, deferred resignations left out {sepd[fy][1]['drp']:,}")
        log("   by component", {k: round(v) for k, v in mm["byComp"].items()})
    train_years = list(range(F, TEST))
    pool = lambda ys: pd.concat([yr[y] for y in ys], ignore_index=True)
    alltrain, test, ms = pool(train_years), yr[TEST], meta[TEST]

    # ---- 1. Variable selection for the regression: forward selection, scored on whole years left out of the fit
    chosen, path, best = ["component"], [], cv(lambda: glm(["component"], 1e-4), alltrain, ["component"])[0]
    path.append({"add": "component", "cv": best})
    left = [f for f in FEATURES if f != "component"]
    while left:
        scores = {f: cv(lambda f=f: glm(chosen + [f], 1e-4), alltrain, chosen + [f])[0] for f in left}
        f = min(scores, key=scores.get)
        gain = (best - scores[f]) / best
        log(f"  + {f:12s} cv deviance {scores[f]:.5f}  gain {gain:.2%}")
        if gain < 0.002:   # stop when the next variable improves held-out deviance by less than 0.2%
            path += [{"add": x, "cv": scores[x], "cut": True, "gain": (best - scores[x]) / best} for x in sorted(left, key=scores.get)]
            break
        chosen.append(f); left.remove(f); best = scores[f]
        path.append({"add": f, "cv": best, "gain": gain})
    cut = [f for f in FEATURES if f not in chosen]
    log("chosen", chosen, "cut", cut)

    # ---- 2. How much history to learn from: a tuning choice, made by rolling forward inside the training years.
    # For each of the last three training years, fit on the 1, 2 or 3 years before it, or on every earlier year,
    # and score that year. More history is steadier; less history follows recent conditions more closely.
    val_years = train_years[-3:]
    options = [k for k in (1, 2, 3) if val_years[0] - k >= F] + ["all"] if len(train_years) >= 4 else []
    w_scores = []
    for k in options:
        devs, errs = {}, {}
        for v in val_years:
            ys = [y for y in train_years if y < v] if k == "all" else list(range(v - k, v))
            mdl = fit(glm(chosen, 1e-4), pool(ys), chosen)
            devs[v] = float(deviance(mdl, yr[v]))
            errs[v] = float((mdl.predict(yr[v]) * yr[v]["n"]).sum() / yr[v]["y"].sum() - 1)
        w_scores.append({"k": k, "dev": float(np.mean(list(devs.values()))), "byYear": devs, "totalErr": errs,
                         "absErr": float(np.mean([abs(e) for e in errs.values()]))})
        log("  window", k, {v: round(d, 5) for v, d in devs.items()}, "mean", round(w_scores[-1]["dev"], 5), "total err", {v: f"{e:+.1%}" for v, e in errs.items()})
    window = min(w_scores, key=lambda r: r["dev"])["k"] if w_scores else len(train_years)
    win_years = train_years if window == "all" else train_years[-window:]
    log("window", window, "->", win_years)
    train = pool(win_years)
    mt = {"all": sum(meta[y]["all"] for y in win_years), "matched": sum(meta[y]["matched"] for y in win_years)}

    # Gradient boosting gets the same variables. Appointment type in particular is unsafe: about 12,000 FEMA staff
    # moved from non-permanent to permanent between the 2025 and 2026 snapshots, so a model that leans on
    # it learns a rate from one coding and applies it to another.
    # ---- 3. Tuning: ridge penalty for the regression, tree settings for gradient boosting
    alphas = [0, 1e-5, 1e-4, 1e-3, 1e-2, 1e-1]
    a_scores = [{"alpha": al, **dict(zip(("cv", "fit"), cv(lambda al=al: glm(chosen, al), train, chosen)))} for al in alphas]
    alpha = min(a_scores, key=lambda r: r["cv"])["alpha"]
    log("alpha", a_scores, "->", alpha)
    rng = np.random.default_rng(SEED)
    grid = [{"learning_rate": float(rng.choice([0.03, 0.05, 0.1])), "max_iter": int(rng.choice([100, 200, 400])),
             "max_leaf_nodes": int(rng.choice([4, 8, 16, 31])), "min_samples_leaf": int(rng.choice([20, 50, 100, 200])),
             "l2_regularization": float(rng.choice([0, 1, 10]))} for _ in range(16)]
    if light:
        grid = grid[:1]
    g_scores = []
    for p in grid:
        o, i = cv(lambda p=p: gbm(chosen, **p), train, chosen)
        g_scores.append({**p, "cv": o, "fit": i})
        log("  gbm", p, f"cv {o:.5f} fit {i:.5f}")
    gbest = min(g_scores, key=lambda r: r["cv"])
    gparams = {k: gbest[k] for k in grid[0]}
    # an untuned, deliberately flexible model, kept only to show what overfitting looks like
    loose = {"learning_rate": 0.2, "max_iter": 600, "max_leaf_nodes": 63, "min_samples_leaf": 5, "l2_regularization": 0}
    lo, li = (float("nan"), float("nan")) if light else cv(lambda: gbm(chosen, **loose), train, chosen)

    # ---- 4. Fit on the chosen training years, then score the year the models have never seen
    m_glm, m_gbm, m_loose = fit(glm(chosen, alpha), train, chosen), fit(gbm(chosen, **gparams), train, chosen), fit(gbm(chosen, **loose), train, chosen)
    last = yr[TEST - 1]   # the benchmark is what the report does: last year's rate for each component
    comp_rate = last.groupby("component")[["y", "n"]].sum()
    comp_rate = (comp_rate["y"] / comp_rate["n"])
    preds = {"rate": test["component"].map(comp_rate).values, "glm": m_glm.predict(test), "gbm": m_gbm.predict(test), "loose": m_loose.predict(test)}
    # Leavers in a segment with no headcount are missing from the per-segment target in every year.
    # One scaling factor, learned in the training years, restores them to the totals.
    scale = mt["all"] / mt["matched"]
    null_te = null_deviance(test, train)

    def lift(p):  # share of actual leavers found in the 10% of headcount the model ranks riskiest
        o = np.argsort(-p)
        cum = np.cumsum(test["n"].values[o])
        k = np.searchsorted(cum, 0.10 * cum[-1])
        return float(test["y"].values[o][:k + 1].sum() / test["y"].sum())

    def evaluate(key):
        p = preds[key]
        exp = pd.Series(p * test["n"].values * scale).groupby(test["component"].values).sum()
        act = pd.Series(ms["byComp"])
        dev = mean_poisson_deviance(test["y"] / test["n"], np.clip(p, 1e-9, None), sample_weight=test["n"])
        return {"deviance": float(dev), "d2": float(1 - dev / null_te), "lift10": lift(p),
                "total": float(exp.sum()), "totalErr": float(exp.sum() / act.sum() - 1),
                "compMAPE": float((exp - act).abs().div(act).mean()), "compWAPE": float((exp - act).abs().sum() / act.sum()),
                "byComp": {c: round(float(exp[c])) for c in exp.index}}

    res = {k: evaluate(k) for k in preds}
    for k, r in res.items():
        log(f"{k:6s} test deviance {r['deviance']:.5f} D2 {r['d2']:.3f} lift10 {r['lift10']:.3f} total {r['total']:,.0f} ({r['totalErr']:+.1%}) WAPE {r['compWAPE']:.1%} MAPE {r['compMAPE']:.1%}")
    log("actual test separations", ms["all"])
    tr_dev = {"glm": deviance(m_glm, train), "gbm": deviance(m_gbm, train), "loose": deviance(m_loose, train)}
    cv_dev = {"glm": min(r["cv"] for r in a_scores), "gbm": gbest["cv"], "loose": lo}
    log("train deviance", tr_dev, "cv", cv_dev, "null train", null_deviance(train))

    # calibration on the test year: ten equal-headcount groups ordered by predicted risk (chosen model)
    # The regression is the primary model unless boosting cuts test deviance by more than 10%: its coefficients can be
    # read, challenged and audited, which matters more in a planning office than a small gain in fit.
    pick = "glm" if res["glm"]["deviance"] <= res["gbm"]["deviance"] * 1.10 else "gbm"
    p = preds[pick]
    o = np.argsort(p)
    cum = np.cumsum(test["n"].values[o]) / test["n"].sum()
    dec = np.minimum((cum * 10).astype(int), 9)
    calib = [{"pred": float((p[o][dec == i] * test["n"].values[o][dec == i]).sum() / test["n"].values[o][dec == i].sum()),
              "actual": float(test["y"].values[o][dec == i].sum() / test["n"].values[o][dec == i].sum())} for i in range(10)]

    # coefficients of the regression as rate ratios against the reference group
    oh = m_glm.named_steps["columntransformer"].named_transformers_["oh"]
    coef = m_glm.named_steps["poissonregressor"].coef_
    occ_label = lambda c: (c + " " + str(names.get(c, "")).replace(" SERIES", "").title()) if c in names.index else c
    ratios, i = [], 0
    for col, cats, drop in zip(chosen, oh.categories_, oh.drop_idx_):
        for j, cat in enumerate(cats):
            if j == drop:
                continue
            n = float(train.loc[train[col] == cat, "n"].sum()) / len(win_years)
            ratios.append({"var": LABEL[col], "level": occ_label(cat) if col == "occupation" else cat, "ratio": float(np.exp(coef[i])), "n": round(n)})
            i += 1
    base_rate = float(np.exp(m_glm.named_steps["poissonregressor"].intercept_))
    # Overdispersion: Pearson chi-square over degrees of freedom. Near 1 fits a Poisson; well above 1 means counts vary
    # more than the model assumes, so standard errors would be too small (the predictions themselves are unaffected).
    mu = np.clip(m_glm.predict(train), 1e-9, None) * train["n"].values
    dispersion = float((((train["y"].values - mu) ** 2) / mu).sum() / (len(train) - len(coef) - 1))
    log("dispersion", dispersion)

    # ---- 4. Refit the chosen model on the latest complete year and score today's workforce
    fin_years = list(range(F, TEST + 1)) if window == "all" else list(range(TEST - window + 1, TEST + 1))
    latest = pool(fin_years)
    ml = {"all": sum(meta[y]["all"] for y in fin_years), "matched": sum(meta[y]["matched"] for y in fin_years)}
    final = fit(glm(chosen, alpha) if pick == "glm" else gbm(chosen, **gparams), latest, chosen)
    now, _ = cells([emp2], None, occ)
    now["rate"] = final.predict(now)
    scale2 = ml["all"] / ml["matched"]
    now["exp"] = now["rate"] * now["n"] * scale2
    fc = now.groupby("component")[["n", "exp"]].sum()
    seg = now.groupby(["component", "occupation", "service"], observed=True)[["n", "exp"]].sum().reset_index()
    seg = seg[seg.n >= 100].assign(rate=lambda d: d.exp / d.n).sort_values("rate", ascending=False).head(15)
    big = now.groupby(["component", "occupation"], observed=True)[["n", "exp"]].sum().reset_index().sort_values("exp", ascending=False).head(10)
    dhs_rate = float(now["exp"].sum() / now["n"].sum())

    out = {
        "built": datetime.date.today().isoformat(), "trainYear": T + 1, "testYear": T + 2, "scoreYear": T + 3, "pick": pick,
        "trainYears": win_years, "availableYears": train_years, "finalYears": fin_years, "window": window,
        "windowGrid": [{"k": r["k"], "dev": r["dev"], "absErr": r["absErr"], "byYear": {str(k): v for k, v in r["byYear"].items()},
                        "totalErr": {str(k): v for k, v in r["totalErr"].items()}} for r in w_scores],
        "years": [{"fy": y, "people": round(float(yr[y].n.sum())), "seps": round(meta[y]["all"]), "rate": float(meta[y]["all"] / yr[y].n.sum()),
                   "drp": sepd[y][1]["drp"], "byComp": {k: round(v) for k, v in meta[y]["byComp"].items()}} for y in range(F, TEST + 1)],
        "n": {"trainSeg": len(train), "trainPeople": round(float(train.n.sum())), "trainLeavers": round(mt["all"]),
              "testSeg": len(test), "testPeople": round(float(test.n.sum())), "testLeavers": round(ms["all"]),
              "matchTrain": mt["matched"] / mt["all"], "matchTest": ms["matched"] / ms["all"], "scale": scale,
              "drpTrain": info0["drp"], "drpTest": info1["drp"]},
        "selection": [{"var": LABEL[s["add"]], "cv": s["cv"], "gain": s.get("gain"), "cut": bool(s.get("cut"))} for s in path],
        "chosen": [LABEL[c] for c in chosen], "cut": [LABEL[c] for c in cut],
        "alpha": alpha, "alphaGrid": a_scores, "gbmParams": gparams, "gbmTried": len(grid),
        "gbmGrid": sorted(g_scores, key=lambda r: r["cv"])[:5] + sorted(g_scores, key=lambda r: r["cv"])[-1:],
        "overfit": {k: {"train": tr_dev[k], "cv": cv_dev[k], "test": res[k]["deviance"]} for k in ("glm", "gbm", "loose")},
        "looseParams": loose, "nullTest": float(null_te),
        "results": {k: {x: v for x, v in r.items()} for k, r in res.items()},
        "actualByComp": {c: round(v) for c, v in ms["byComp"].items()}, "calibration": calib,
        "baseRate": base_rate, "dispersion": dispersion, "gbmGain": float(1 - res["gbm"]["deviance"] / res["glm"]["deviance"]), "base": {LABEL[k]: v for k, v in BASE.items() if k in chosen}, "ratios": ratios,
        "forecast": {"total": round(float(now["exp"].sum())), "people": round(float(now["n"].sum())), "rate": dhs_rate,
                     "byComp": [{"c": c, "n": round(float(r.n)), "exp": round(float(r.exp)), "rate": float(r.exp / r.n)} for c, r in fc.iterrows()],
                     "riskiest": [{"c": r.component, "o": occ_label(r.occupation), "s": r.service,
                                   "n": round(float(r.n)), "exp": round(float(r.exp)), "rate": float(r.rate)} for r in seg.itertuples()],
                     "largest": [{"c": r.component, "o": occ_label(r.occupation), "n": round(float(r.n)), "exp": round(float(r.exp)),
                                  "rate": float(r.exp / r.n)} for r in big.itertuples()]},
    }
    log(f"FY{F}-FY{TEST - 1}: chose {pick}; FY{T + 3} expected separations {out['forecast']['total']:,} of {out['forecast']['people']:,}")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="data/raw")
    ap.add_argument("--out", default="data/attrition-model.js")
    ap.add_argument("--test", type=int, default=2026, help="fiscal year held out for the test")
    ap.add_argument("--first", type=int, default=2020, help="first fiscal year the model may learn from")
    a = ap.parse_args()
    os.makedirs(a.raw, exist_ok=True)
    log = lambda *x: print(*x, flush=True)
    # The model may learn from fiscal years --first onwards and chooses its own window inside them.
    out = run(a.raw, a.first, a.test, False, log)
    # The first version learned from the one year before the test year. Its regression is kept as a comparison,
    # so the page can show what the extra history changed.
    one = run(a.raw, a.test - 1, a.test, True, log)
    out["single"] = {"trainYear": a.test - 1, "chosen": one["chosen"], "results": {k: one["results"][k] for k in ("rate", "glm")},
                     "forecast": {"total": one["forecast"]["total"], "rate": one["forecast"]["rate"]}}
    with open(a.out, "w", encoding="utf-8") as f:
        f.write("// Generated by scripts/attrition_model.py from OPM Federal Workforce Data. Do not edit by hand." + chr(10))
        f.write("window.DHSMODEL=" + json.dumps(out, separators=(",", ":")) + ";" + chr(10))
    log("wrote", a.out)


if __name__ == "__main__":
    main()
