# DHS Workforce Planning Analysis

How many people does DHS need to hire in FY2027, where is it losing staff, and what would it take to hire in 80 days?
An independent analysis of public data by Bryce Jacobs-Shannon. Not an official DHS product.

**Live site:** https://brycejshannon-cmd.github.io/dhs-workforce-planning/

## What is here

| File | What it is |
| --- | --- |
| `index.html` | Front page with the three headline findings |
| `report.html` | Interactive report: hiring requirement, attrition, time-to-hire and a cross-filtering drill-down |
| `method.html` | Definitions, sources, assumptions and limits |
| `briefing.pdf` | Two-page written briefing |
| `DHS_Workforce_Hiring_Model.xlsx` | The projection as an Excel workbook with live formulas |
| `scripts/refresh_data.py` | Downloads OPM data and rebuilds `data/dhs-data.js` |
| `DHS_Workforce_Planning.pbix` | The report in Power BI: star-schema model, DAX measures, scenario slicer |
| `powerbi/` | Power BI project source (model and report as text files) |
| `.github/workflows/refresh-data.yml` | Monthly job that re-pulls OPM data and republishes when it changes |
| `scripts/attrition_model.py` | Trains and tests the predictive attrition model and writes `data/attrition-model.js` (needs scikit-learn) |
| `scripts/build_powerbi.py` | Writes `data/pbi/*.csv` and the Power BI project from `data/dhs-data.js` |

## Refreshing the data

```
pip install pandas pyarrow
python scripts/refresh_data.py --fy 2026
```

The script pulls twelve monthly Separations files and two September Employment snapshots from
[OPM Federal Workforce Data](https://data.opm.gov/get-data/api-access), keeps DHS records, and writes the
aggregated dataset the report reads. Raw files land in `data/raw/`, which is not committed.

## Sources and assumptions

- Separations and on-board headcount: OPM Federal Workforce Data, October 2025 to September 2026.
- FY2027 requested funded positions: CRS report R48979.
- 80-day standard: OPM Guidance on Time-to-Hire Under the Merit Hiring Plan (September 30, 2026).
- Days per hiring stage, pre-start dropout rates and retention lever effects are illustrative assumptions,
  labelled "assumed" wherever they appear. See `method.html`.
