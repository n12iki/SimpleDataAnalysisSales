"""Quick console run of every analysis (no GUI):  python all_steps.py data/EME_Caso_Practico_Datos_1.xlsx [DD-MM-YYYY]"""
import sys

from analysis.orchestrator import run_full_analysis
from cleaning.data_cleaning import clean_workbook


def main(path, target_date="09-11-2025"):
    clean = clean_workbook(path)
    print(clean["report"].to_markdown())
    r = run_full_analysis(clean, target_date, True, progress=print)
    for key in ("with_special_sales", "without_special_sales"):
        print(f"\nWeekly comparison ({key})\n", r["week_comparison"][key]["table"].round(1).to_string(index=False))
    print("\nSales vs non-sales (current week)\n", r["sales_vs_non"]["current"].round(2).to_string(index=False))
    if r.get("replenishment") and "scenario" in r["replenishment"]:
        print("\nWhat-if scenarios\n", r["replenishment"]["scenario"]["summary"].round(0).T.to_string())
    for e in r["errors"]:
        print("ERROR:", e)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(*sys.argv[1:3])
