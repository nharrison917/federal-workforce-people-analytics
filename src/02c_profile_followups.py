# -*- coding: utf-8 -*-
"""Stage 02c: follow-up queries behind decisions D15, D16, D18, D21.

Run after src/02_profile.py (reads reports/profile/e_*.csv and f_*.csv).
Prints evidence for: salary floor/ceiling (D15), redaction stability and
residual redaction by threshold (D16), reporting-lag completeness (D18),
and the occupational-category recovery lookup and its backtest (D21).

Usage (from project root):  python src/02c_profile_followups.py
"""
import importlib.util as u
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sp = u.spec_from_file_location("p", ROOT / "src" / "02_profile.py")
p = u.module_from_spec(sp)
sp.loader.exec_module(p)
con = duckdb.connect()
E, S, A = p.src("employment"), p.src("separations"), p.src("accessions")
pd.set_option("display.width", 200)
pay = "try_cast(annualized_adjusted_basic_pay AS DOUBLE)"

# ===== part 1: pay floor, redaction stability, separations category gap, reporting lag
print("--- zero/near-zero pay by pay_basis")
print(con.sql(f"SELECT pay_basis, count(*) n FROM {E} WHERE {pay} < 15000 GROUP BY 1 ORDER BY 2 DESC").df())
print("--- counts above ceilings, and by pay plan above 400k")
print(con.sql(f"SELECT count_if({pay}>300000) gt300k, count_if({pay}>400000) gt400k, count_if({pay}>450000) gt450k, count_if({pay}>500000) gt500k, count_if({pay}>1000000) gt1m, count(*) FILTER (WHERE {pay} IS NOT NULL) n FROM {E}").df())
print(con.sql(f"SELECT pay_plan_code, count(*) n, min({pay}) mn, max({pay}) mx FROM {E} WHERE {pay}>400000 GROUP BY 1 ORDER BY 2 DESC LIMIT 10").df())
print("--- yearly salary redaction for agencies 2-20% (stability check)")
r = pd.read_csv(ROOT / "reports/profile/e_redaction_by_agency_year.csv")
r["pct"] = 100*r.pay_red/r.n
tot = r.groupby("agency_code").agg(n=("n","sum"), red=("pay_red","sum")); tot["pct"]=100*tot.red/tot.n
mid = tot[(tot.pct>2)&(tot.pct<20)].index
print(r[r.agency_code.isin(mid)].pivot_table(index="agency_code", columns="file_year", values="pct").round(1).to_string())
for thr in (5, 10):
    keep = tot[tot.pct < thr]
    print(f"thr {thr}%: residual redaction inside kept agencies = {100*keep.red.sum()/keep.n.sum():.2f}%")
print("--- separations: occupational_category missing by year")
print(con.sql(f"""SELECT file_year, count(*) n, round(100*avg((occupational_category IS NULL)::int),1) pct_null,
  round(100*avg((trim(coalesce(occupational_category_code,''))='')::int),1) pct_code_blank FROM {S} GROUP BY 1 ORDER BY 1""").df().to_string(index=False))
print(con.sql(f"""SELECT occupational_category, occupational_category_code, count(*) n FROM {S}
  WHERE occupational_category IS NULL OR trim(coalesce(occupational_category_code,''))='' GROUP BY ALL ORDER BY n DESC LIMIT 8""").df())
print("--- employment occupational_category values")
print(con.sql(f"SELECT occupational_category, occupational_category_code, count(*) n FROM {E} WHERE file_ym='202608' GROUP BY ALL ORDER BY n DESC").df())
print("--- late reporting: share of an effective month's separations reported k months later (eff months 2018-2024)")
f = pd.read_csv(ROOT / "reports/profile/f_effective_vs_file_month.csv", dtype=str); f["n"]=f.n.astype(int)
f = f[f.eff_ym.notna()]
f["lag"] = (pd.PeriodIndex(f.file_ym, freq="M") - pd.PeriodIndex(f.eff_ym, freq="M")).map(lambda x: x.n)
for ds in ("separations","accessions"):
    g = f[(f.dataset==ds)&(f.eff_ym>="201801")&(f.eff_ym<="202412")]
    tot = g.n.sum(); cum = g.groupby("lag").n.sum().sort_index().cumsum()/tot*100
    print(ds, "cumulative % reported by lag:", {k: round(v,2) for k,v in cum.items() if k<=6}, " negative lags:", g[g.lag<0].n.sum())

# ===== part 2: category gap timing, top/bottom pay distribution
print("--- separations occ category missing: first months")
print(con.sql(f"""SELECT file_ym, count(*) n, round(100*avg((occupational_category IS NULL OR occupational_category='NO DATA REPORTED')::int),1) pct_missing
  FROM {S} WHERE file_ym BETWEEN '202403' AND '202412' GROUP BY 1 ORDER BY 1""").df().to_string(index=False))
print("--- accessions occ category missing by year")
print(con.sql(f"""SELECT file_year, round(100*avg((occupational_category IS NULL OR occupational_category='NO DATA REPORTED')::int),2) pct_missing FROM {A} GROUP BY 1 ORDER BY 1""").df().T.to_string(header=False))
print("--- is series -> category deterministic in employment? (series with >1 category)")
m = con.sql(f"""SELECT occupational_series_code s, occupational_category_code c, count(*) n FROM {E}
  WHERE occupational_category_code NOT IN ('*','') GROUP BY 1,2""").df()
k = m.groupby("s").c.nunique()
amb = m[m.s.isin(k[k>1].index)]
print(f"series: {m.s.nunique()}, ambiguous series: {(k>1).sum()}, rows in ambiguous series: {amb.n.sum():,} of {m.n.sum():,}")
dom = amb.sort_values("n", ascending=False).groupby("s").n.agg(["sum","first"])
print(f"rows that a majority-category map would mislabel: {(dom['sum']-dom['first']).sum():,}")
print(amb.sort_values(["s","n"], ascending=[True,False]).head(12).to_string(index=False))
print("--- coverage: separations with missing category whose series is in the map")
mp = m.sort_values("n", ascending=False).drop_duplicates("s")[["s","c"]]
con.register("mp", mp)
print(con.sql(f"""SELECT count(*) n_missing, count(mp.c) recovered FROM {S} x LEFT JOIN mp ON x.occupational_series_code = mp.s
  WHERE x.occupational_category IS NULL OR x.occupational_category='NO DATA REPORTED'""").df())
print("--- top-end pay: histogram 400k-1M+ (non-null)")
print(con.sql(f"""SELECT CASE WHEN v<450000 THEN '400-450k' WHEN v<500000 THEN '450-500k' WHEN v<550000 THEN '500-550k' WHEN v<600000 THEN '550-600k' WHEN v<1000000 THEN '600k-1M' ELSE '>1M' END b,
  count(*) n, string_agg(DISTINCT pp, ',') plans FROM (SELECT {pay} v, pay_plan_code pp FROM {E}) WHERE v>=400000 GROUP BY 1 ORDER BY 1""").df().to_string(index=False))
print("--- low-end pay, PER ANNUM < 15k")
print(con.sql(f"""SELECT CASE WHEN v=0 THEN '0' WHEN v<1000 THEN '1-999' WHEN v<10000 THEN '1k-10k' ELSE '10k-15k' END b, count(*) n
  FROM (SELECT {pay} v FROM {E} WHERE pay_basis='PER ANNUM') WHERE v<15000 GROUP BY 1 ORDER BY 1""").df().to_string(index=False))

print("--- D21: (series, pay plan, grade) -> occupational category lookup")
m = con.sql(f"""SELECT occupational_series_code s, pay_plan_code pp, grade g, occupational_category_code c, count(*) n FROM {E}
  WHERE occupational_category_code NOT IN ('*','') GROUP BY ALL""").df()
k = m.groupby(["s", "pp", "g"]).c.nunique()
print(f"keys {len(k):,}; ambiguous keys {(k > 1).sum()}")
mp = m.sort_values("n", ascending=False).drop_duplicates(["s", "pp", "g"])[["s", "pp", "g", "c"]]
con.register("mp3", mp)
print(con.sql(f"""SELECT count(*) n_missing, count(mp3.c) recovered FROM {S} x LEFT JOIN mp3
  ON x.occupational_series_code = mp3.s AND x.pay_plan_code = mp3.pp AND x.grade = mp3.g
  WHERE x.occupational_category IS NULL OR x.occupational_category = 'NO DATA REPORTED'""").df())
print("backtest on separations with a known category:")
print(con.sql(f"""SELECT count(*) n, count_if(mp3.c = x.occupational_category_code) agree FROM {S} x JOIN mp3
  ON x.occupational_series_code = mp3.s AND x.pay_plan_code = mp3.pp AND x.grade = mp3.g
  WHERE x.occupational_category_code NOT IN ('*','') AND x.occupational_category IS NOT NULL
    AND x.occupational_category <> 'NO DATA REPORTED'""").df())
