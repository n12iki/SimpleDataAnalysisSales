"""Which products are sold together on the same day?

Every order in VENTAS has a single line, so there are no real multi-item baskets: 'sold together' can only mean
'sold on the same day'. The module builds a day x product matrix and, for every pair of products, measures

  days together     days on which both sold
  expected days     days both would sell together if they sold independently over the whole period
  lift              days together / expected days          (> 1: they tend to sell on the same days)
  similarity        days together / sqrt(days A x days B)   (0..1, used for the clusters)
  adjusted lift/z   the same, but each product is only 'at risk' of selling inside its own selling window (first to last
                    sale) and busier days make every product likelier to sell. This removes the effect of
                    launches in the same drop, which otherwise looks like 'bought together'.

Products are then grouped with hierarchical clustering (average linkage on 1 - similarity); k is chosen by silhouette.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import fcluster, leaves_list, linkage
from scipy.spatial.distance import squareform

import settings as S


def day_matrix(sales: pd.DataFrame, level: str, cutoff: pd.Timestamp | None = None) -> pd.DataFrame:
    """Units per day (rows: every calendar day) x item (columns). Influencer gifts and returns are left out."""
    d = sales[(sales["Unidades"] > 0)].copy()
    if "price_bucket" not in d.columns and "Etiquetas" in d.columns:
        d = d[~d["Etiquetas"].astype(str).str.contains("influencer", case=False, na=False)]
    if cutoff is not None:
        d = d[d["Fecha"] <= pd.Timestamp(cutoff)]
    d = d.dropna(subset=[level, "Fecha"])
    m = d.groupby([d["Fecha"].dt.normalize(), level])["Unidades"].sum().unstack(fill_value=0)
    return m.reindex(pd.date_range(m.index.min(), m.index.max()), fill_value=0)


def _silhouette(D: np.ndarray, labels: np.ndarray) -> float:
    ks = np.unique(labels)
    if len(ks) < 2:
        return -1.0
    s = []
    for i in range(len(labels)):
        same = labels == labels[i]
        same[i] = False
        if not same.any():
            s.append(0.0)
            continue
        a = D[i, same].mean()
        b = min(D[i, labels == k].mean() for k in ks if k != labels[i])
        s.append((b - a) / max(a, b, 1e-12))
    return float(np.mean(s))


def _merge_small(labels: np.ndarray, D: np.ndarray, min_size: int) -> np.ndarray:
    labels = labels.copy()
    while True:
        counts = pd.Series(labels).value_counts()
        small = counts[counts < min_size]
        if small.empty or len(counts) <= 1:
            return labels
        c = small.index[0]
        members = labels == c
        others = [k for k in counts.index if k != c]
        nearest = min(others, key=lambda k: D[np.ix_(members, labels == k)].mean())
        labels[members] = nearest


def _renumber(labels: np.ndarray, units: np.ndarray) -> np.ndarray:
    """Cluster 1 = the cluster with the most units sold."""
    order = pd.Series(units).groupby(labels).sum().sort_values(ascending=False).index.tolist()
    mapping = {old: new + 1 for new, old in enumerate(order)}
    return np.array([mapping[x] for x in labels])


def compute_basket_clusters(sales: pd.DataFrame, prod: pd.DataFrame, level: str | None = None,
                            cutoff: pd.Timestamp | None = None, k: int | None = None,
                            min_days: int | None = None) -> dict | None:
    """Returns None if there is not enough data. See the module docstring."""
    level = level or S.BASKET_LEVEL
    min_days = S.BASKET_MIN_DAYS if min_days is None else min_days
    if level not in sales.columns:
        meta = prod.drop_duplicates("SKU")[["SKU", level]]
        sales = sales.merge(meta, on="SKU", how="left")
    M = day_matrix(sales, level, cutoff)
    if M.shape[0] < 30 or M.shape[1] < 4:
        return None
    days_sold = (M > 0).sum()
    keep = days_sold[days_sold >= min_days].index
    if len(keep) < 4:
        return None
    M = M[keep]
    items = list(M.columns)
    B = (M.values > 0).astype(float)
    U = M.values.astype(float)
    n_d, n_i = B.shape
    n = B.sum(0)
    co = B.T @ B
    expected = np.outer(n, n) / n_d
    lift = np.divide(co, expected, out=np.zeros_like(co), where=expected > 0)
    sim = co / np.sqrt(np.outer(n, n))
    np.fill_diagonal(sim, 1.0)

    # --- adjusted for selling window and daily traffic ---------------------------------------------------------
    N = U.sum(axis=1)
    first = (U > 0).argmax(axis=0)
    last = n_d - 1 - (U[::-1] > 0).argmax(axis=0)
    P = np.zeros_like(U)
    for j in range(n_i):
        win = np.zeros(n_d, bool)
        win[first[j]:last[j] + 1] = True
        share = U[win, j].sum() / max(N[win].sum(), 1.0)
        P[win, j] = 1 - (1 - share) ** N[win]
    E_adj = P.T @ P
    V_adj = E_adj - (P ** 2).T @ (P ** 2)
    lift_adj = np.divide(co, E_adj, out=np.full_like(co, np.nan), where=E_adj > 1e-9)
    z_adj = (co - E_adj) / np.sqrt(np.maximum(V_adj, 1e-9))

    # --- clusters -------------------------------------------------------------------------------------------------
    D = 1 - sim
    np.fill_diagonal(D, 0.0)
    # Ward on the similarity profiles gives balanced groups (average linkage just splits 'old vs new collection')
    Z = linkage(sim, method="ward")
    scores = {}
    labs = {}
    for kk in range(2, min(8, n_i - 1) + 1):
        lab = _merge_small(fcluster(Z, kk, criterion="maxclust"), D, S.BASKET_MIN_CLUSTER_SIZE)
        scores[kk], labs[kk] = _silhouette(D, lab), lab
    k = k or S.BASKET_DEFAULT_K
    if k is None or k not in labs:
        k = max(scores, key=scores.get)                      # automatic: best silhouette
    labels, sil = labs[k], scores[k]
    k_used = len(set(labels))
    k_scores = pd.DataFrame({"Requested clusters": list(scores), "Silhouette": [round(v, 3) for v in scores.values()],
                             "Clusters after merging tiny ones": [len(set(labs[x])) for x in scores]})
    labels = _renumber(labels, U.sum(0))
    order = leaves_list(Z)

    # --- tables ---------------------------------------------------------------------------------------------------
    pm = prod.drop_duplicates(level).set_index(level) if level in prod.columns else pd.DataFrame()
    info = pd.DataFrame({level: items, "cluster": labels, "days_sold": n.astype(int), "units": U.sum(0).astype(int)})
    for c in ("Categoría", "Drop", "Sección"):
        info[c] = [pm[c].get(i, "") if c in pm.columns else "" for i in items]
    info["first_sale"] = [M.index[first[j]] for j in range(n_i)]
    info["last_sale"] = [M.index[last[j]] for j in range(n_i)]

    iu = np.triu_indices(n_i, 1)
    pairs = pd.DataFrame({
        "Product A": np.array(items)[iu[0]], "Product B": np.array(items)[iu[1]],
        "Days A": n[iu[0]].astype(int), "Days B": n[iu[1]].astype(int), "Days together": co[iu].astype(int),
        "Expected days (independent)": expected[iu].round(1), "Lift": lift[iu].round(2),
        "Similarity (0-1)": sim[iu].round(3),
        "Confidence A->B %": (co[iu] / n[iu[0]] * 100).round(1), "Confidence B->A %": (co[iu] / n[iu[1]] * 100).round(1),
        "Adjusted lift": np.round(lift_adj[iu], 2), "Adjusted z-score": np.round(z_adj[iu], 2),
    })
    pairs["Same cluster"] = labels[iu[0]] == labels[iu[1]]
    pairs["Bundle signal (adj. z > 3)"] = pairs["Adjusted z-score"] > 3
    pairs = pairs.sort_values(["Similarity (0-1)", "Days together"], ascending=False).reset_index(drop=True)

    rows = []
    for c in sorted(set(labels)):
        idx = np.where(labels == c)[0]
        mem = info.iloc[idx].sort_values("units", ascending=False)
        inner = sim[np.ix_(idx, idx)]
        avg_in = (inner.sum() - len(idx)) / max(len(idx) * (len(idx) - 1), 1)
        rows.append({"Cluster": c, "Products": len(idx), "Units": int(mem["units"].sum()),
                     "Avg similarity inside": round(float(avg_in), 3),
                     "Main drops": ", ".join(mem["Drop"].astype(str).value_counts().head(2).index) if "Drop" in mem else "",
                     "Main categories": ", ".join(mem["Categoría"].astype(str).value_counts().head(3).index) if "Categoría" in mem else "",
                     "Members": ", ".join(mem[level].astype(str))})
    clusters = pd.DataFrame(rows)

    n_bundle = int(pairs["Bundle signal (adj. z > 3)"].sum())
    best_k = max(scores, key=scores.get)
    best_note = ("" if len(set(labs[best_k])) == k_used else
                 f"; the best silhouette alone picks {len(set(labs[best_k]))} clusters - usually just the 2024 vs 2025 collections - so {k_used} are shown, see the cluster-count table")
    note = (f"{len(items)} {"products" if level == "Producto" else "models"} grouped in {k_used} clusters (silhouette {sil:.2f}{best_note}). "
            + (f"{n_bundle} pairs sell together more than their launch window and the day's traffic explain."
               if n_bundle else
               "After removing the effect of selling windows (launches in the same drop) and daily traffic, NO pair sells "
               "together more than chance (no adjusted z-score above 3): the clusters reflect WHEN products are on sale "
               "(drop / season), not customers buying them in the same basket."))
    return {"level": level, "items": items, "labels": labels, "info": info.sort_values(["cluster", "units"], ascending=[True, False]).reset_index(drop=True),
            "pairs": pairs, "clusters": clusters, "similarity": pd.DataFrame(sim, index=items, columns=items),
            "order": order, "linkage": Z, "silhouette": sil, "k": int(k_used), "note": note, "day_matrix": M,
            "cutoff": cutoff, "n_bundle_pairs": n_bundle, "k_scores": k_scores}
