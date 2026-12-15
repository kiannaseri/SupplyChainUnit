"""Turns report data into ready-to-draw geometry (percent heights, SVG points, donut gradient) for plain HTML/SVG charts."""
from . import jdate

PALETTE = ["#0f766e", "#1d4ed8", "#d97706", "#7c3aed", "#0891b2", "#b42318", "#4d7c0f", "#be185d"]


def short(n):
    n = n or 0
    if abs(n) >= 1e9:
        return jdate.fa(f"{n / 1e9:.1f}") + " میلیارد"
    if abs(n) >= 1e6:
        return jdate.fa(f"{n / 1e6:.1f}") + " میلیون"
    return jdate.fa(f"{int(n):,}".replace(",", "٬"))


def bars(values, labels, fmt=short):
    m = max([v or 0 for v in values] + [1])
    return [{"h": round((v or 0) * 92 / m, 1), "v": fmt(v), "label": l} for v, l in zip(values, labels)]


def line(values, lo=None, hi=None):
    vals = [v for v in values if v is not None]
    if not vals:
        return {"points": "", "dots": []}
    lo = min(vals + ([lo] if lo is not None else [])) if lo is None else lo
    hi = max(vals + ([hi] if hi is not None else [1]))
    n = max(1, len(values) - 1)
    y = lambda v: round(95 - (v - lo) / ((hi - lo) or 1) * 88, 2)  # noqa: E731
    pts = [(round(i * 100 / n, 2) if len(values) > 1 else 50, y(v)) for i, v in enumerate(values) if v is not None]
    return {"points": " ".join(f"{a},{b}" for a, b in pts), "dots": [{"x": a, "y": b} for a, b in pts], "y": y}


def hbars(rows, key="value", fmt=short):
    m = max([r[key] or 0 for r in rows] + [1])
    return [{**r, "w": round((r[key] or 0) * 100 / m, 1), "v": fmt(r[key])} for r in rows]


def build(d):
    labels = [m.split(" ")[0] for m in d["months"]]
    monthly = d["monthly"]
    req_line = line([m["requests"] for m in monthly], lo=0)
    acc, stops = 0.0, []
    for i, g in enumerate(d["groups"]):
        stops.append(f"{PALETTE[i % 8]} {acc}% {acc + g['pct']}%")
        acc += g["pct"]
    trend = []
    allv = [v for t in d["trend"] for v in t["values"] if v is not None]
    for i, t in enumerate(d["trend"]):
        ln = line(t["values"], lo=min(allv) if allv else 0, hi=max(allv) if allv else 1)
        trend.append({"name": t["name"], "color": PALETTE[i], "points": ln["points"], "dots": ln["dots"],
                      "last": short(next((v for v in reversed(t["values"]) if v is not None), 0))})
    limit = d["kpi"]["limit"]
    dmg = line(d["damage"], lo=0, hi=max([v for v in d["damage"] if v is not None] + [limit * 1.5]))
    lim_y = dmg["y"](limit) if dmg.get("y") else None
    sup_lead = [s for s in d["sups"] if s["late"] is not None][:8]
    par = d["pareto"]
    pl = line([p["cum"] for p in par], lo=0, hi=100)
    pm = max([p["count"] for p in par] + [1])
    weeks = d["weeks"]
    wm = max([w["on"] + w["late"] + w["missed"] for w in weeks] + [1])
    cover = []
    for c in d["cover"]:
        cells = []
        for v in c["days"]:
            tone = "" if v is None else ("heat-red" if v < c["lead"] else "heat-amber" if v < 2 * c["lead"] else "heat-green")
            cells.append({"v": "—" if v is None else jdate.fa(v), "tone": tone})
        cover.append({"name": c["name"], "cells": cells})
    return {
        "c_monthly": bars([m["spend"] for m in monthly], labels), "c_req_line": req_line["points"], "c_req_dots": req_line["dots"],
        "c_donut": f"conic-gradient({', '.join(stops)})" if stops else "#eef1f4",
        "c_groups": [{**g, "color": PALETTE[i % 8]} for i, g in enumerate(d["groups"])],
        "c_top": hbars(d["top"]), "c_trend": trend, "c_labels": labels,
        "c_damage": dmg, "c_limit_y": lim_y,
        "c_late": hbars([{"name": s["name"], "value": max(0, s["late"]), "raw": s["late"]} for s in sup_lead], fmt=lambda v: jdate.fa(v) + " روز"),
        "c_scores": hbars([{"name": s["name"], "value": s["score"], "tone": "#0f766e" if s["score"] >= 3 else "#d97706" if s["score"] >= 2 else "#b42318"}
                           for s in d["sups"] if s["score"] is not None][:10], fmt=lambda v: jdate.fa(v) + " از ۴"),
        "c_pareto": [{"name": p["name"], "n": jdate.fa(p["count"]), "h": round(p["count"] * 92 / pm, 1)} for p in par],
        "c_pareto_line": pl["points"], "c_pareto_dots": pl["dots"],
        "c_samples": [{"name": s["name"], "total": jdate.fa(sum(s["values"])),
                       "parts": [{"w": round(v * 100 / (sum(s["values"]) or 1), 1), "c": c, "n": jdate.fa(v)} for v, c in
                                 zip(s["values"], ["#0f766e", "#d97706", "#b42318", "#94a3b8"])]} for s in d["samples"]],
        "c_aging": bars([a["count"] for a in d["aging"]], [a["name"] for a in d["aging"]], fmt=lambda v: jdate.fa(v)),
        "c_pay": hbars([{"name": jdate.fa(n), "value": v} for n, v in d["pay"]], fmt=lambda v: jdate.fa(v)),
        "c_basis": hbars([{"name": n, "value": v} for n, v in d["basis"]], fmt=lambda v: jdate.fa(v)),
        "c_weeks": [{"label": w["label"], "on": round(w["on"] * 92 / wm, 1), "late": round(w["late"] * 92 / wm, 1),
                     "missed": round(w["missed"] * 92 / wm, 1), "t": f"سر وقت {jdate.fa(w['on'])} · با تأخیر {jdate.fa(w['late'])} · ازدست‌رفته {jdate.fa(w['missed'])}"} for w in weeks],
        "c_cover": cover,
        "c_buyers": hbars([{"name": b["user"].get_full_name() or b["user"].username, "value": b["on_time"] or 0, "missed": b["missed"],
                            "score": b["score"]} for b in d["buyers"]], fmt=lambda v: jdate.fa(v) + "٪"),
        "c_response": hbars(d["response"], fmt=lambda v: jdate.fa(v) + " روز"),
        "c_decisions": [{"name": n, "n": jdate.fa(d["decisions"][k]), "w": round(d["decisions"][k] * 100 / (sum(d["decisions"].values()) or 1), 1), "c": c}
                        for k, n, c in (("approved", "تأیید", "#0f766e"), ("temporary", "موقت", "#d97706"), ("rejected", "عدم تأیید", "#b42318"))],
        "k_spend": short(d["kpi"]["spend"]),
    }
