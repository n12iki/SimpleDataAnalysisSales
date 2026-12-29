hicp_euro_area.csv
------------------
Monthly euro-area Harmonised Index of Consumer Prices (Eurostat), index 2025 = 100.
Series: "HICP - all items excluding mainly administered prices, euro area" (FRED id 00XAP0EZCCM086NEST,
source dataset Eurostat prc_hicp_midx). It tracks the headline HICP almost exactly (within ~0.1 index points
over 2024-2025). Retrieved 22-11-2026.

Used to restate euro amounts into "constant euros" (what a euro of that month is worth in the base month).
To use a different deflator (e.g. Spain only, or headline HICP) replace the file with the same two columns:
    month (YYYY-MM), hicp_index_2025_100 (any base year works - only ratios are used)
Months after the last row are held at the last value (and a warning is logged).
