#!/usr/bin/env python3
"""把体重 / 睡眠 / 步数三类原始数据清洗、统计并画成 3 张 PNG + 一份 HTML dashboard。

输入：
  weight_data.csv       — SmartScaleConnect 输出的体脂秤 CSV
  mi_sleep.json         — sync_mi_fitness.py --keys sleep 的输出
  mi_steps.json         — sync_mi_fitness.py --keys steps 的输出

输出（写入 --out-dir）：
  stats.json
  images/weight_trend.png
  images/sleep_pattern.png
  images/steps_calendar.png
  dashboard.html
"""

import argparse
import json
import os
import sys
import warnings
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.colors import LinearSegmentedColormap

warnings.filterwarnings("ignore")


def setup_font():
    """优先用系统中文字体；找不到也不报错。"""
    candidates = [
        os.path.expanduser("~/Library/Fonts/FandolHei-Regular.otf"),
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    ]
    for p in candidates:
        if os.path.exists(p):
            try:
                font_manager.fontManager.addfont(p)
                name = font_manager.FontProperties(fname=p).get_name()
                plt.rcParams["font.family"] = name
                break
            except Exception:
                continue
    plt.rcParams.update({"axes.unicode_minus": False, "font.size": 14})


# ──────────────── data loaders ────────────────

def load_weight(csv_path):
    df = pd.read_csv(csv_path)
    df["Date"] = pd.to_datetime(df["Date"])
    df = df.sort_values("Date").reset_index(drop=True)
    df = df[df["Weight"].notna() & (df["Weight"] > 0)]
    return df


def load_sleep(json_path):
    with open(json_path) as f:
        raw = json.load(f)
    records = []
    for item in raw:
        try:
            v = json.loads(item["value"])
            v["_time"] = item["time"]
            records.append(v)
        except Exception:
            continue
    df = pd.DataFrame(records)
    if df.empty:
        return df, len(raw)
    df["wake_dt"] = (
        pd.to_datetime(df["_time"], unit="s", utc=True)
          .dt.tz_convert("Asia/Shanghai")
          .dt.tz_localize(None)
    )
    df["date"] = df["wake_dt"].dt.date

    df = df[df["duration"] > 60].copy()
    if "avg_hr" in df.columns:
        m = df["avg_hr"].isna() | ((df["avg_hr"] >= 40) & (df["avg_hr"] <= 100))
        df = df[m].copy()
    if "avg_spo2" in df.columns:
        m = df["avg_spo2"].isna() | ((df["avg_spo2"] >= 80) & (df["avg_spo2"] <= 100))
        df = df[m].copy()
    df = df.sort_values("wake_dt").reset_index(drop=True)
    return df, len(raw)


def load_steps(json_path):
    with open(json_path) as f:
        raw = json.load(f)
    records = []
    for item in raw:
        try:
            v = json.loads(item["value"])
            records.append({"time": item["time"], "steps": int(v.get("steps", 0))})
        except Exception:
            continue
    df = pd.DataFrame(records)
    if df.empty:
        return df, len(raw)
    df["dt"] = (
        pd.to_datetime(df["time"], unit="s", utc=True)
          .dt.tz_convert("Asia/Shanghai")
          .dt.tz_localize(None)
    )
    df["date"] = df["dt"].dt.date
    daily = df.groupby("date")["steps"].sum().reset_index().sort_values("date")
    return daily.reset_index(drop=True), len(raw)


# ──────────────── stats ────────────────

def first_valid(series):
    s = series[series > 0]
    return float(s.iloc[0]) if len(s) else None


def last_valid(series):
    s = series[series > 0]
    return float(s.iloc[-1]) if len(s) else None


def safe_mean(series):
    s = series.dropna()
    s = s[s > 0]
    return round(float(s.mean()), 1) if len(s) else None


def compute_weight_stats(wdf):
    peak_idx = wdf["Weight"].idxmax()
    low_idx = wdf["Weight"].idxmin()
    peak_kg = float(wdf.loc[peak_idx, "Weight"])
    peak_date = wdf.loc[peak_idx, "Date"]
    last_kg = float(wdf.iloc[-1]["Weight"])
    first_kg = float(wdf.iloc[0]["Weight"])
    return {
        "first_date": str(wdf.iloc[0]["Date"].date()),
        "last_date": str(wdf.iloc[-1]["Date"].date()),
        "first_kg": round(first_kg, 1),
        "last_kg": round(last_kg, 1),
        "peak_kg": round(peak_kg, 1),
        "peak_date": str(peak_date.date()),
        "lowest_kg": round(float(wdf.loc[low_idx, "Weight"]), 1),
        "lowest_date": str(wdf.loc[low_idx, "Date"].date()),
        "drop_total_kg": round(first_kg - last_kg, 1),
        "drop_from_peak_kg": round(peak_kg - last_kg, 1),
        "days_from_peak": (wdf.iloc[-1]["Date"] - peak_date).days,
        "bmi_first": first_valid(wdf["BMI"]) if "BMI" in wdf else None,
        "bmi_last": last_valid(wdf["BMI"]) if "BMI" in wdf else None,
        "bf_first": first_valid(wdf["BodyFat"]) if "BodyFat" in wdf else None,
        "bf_last": last_valid(wdf["BodyFat"]) if "BodyFat" in wdf else None,
        "muscle_first": first_valid(wdf["MuscleMass"]) if "MuscleMass" in wdf else None,
        "muscle_last": last_valid(wdf["MuscleMass"]) if "MuscleMass" in wdf else None,
        "n_records": int(len(wdf)),
    }


def compute_sleep_stats(sdf, n_total):
    early30, late30 = sdf.head(30), sdf.tail(30)
    return {
        "first_date": str(sdf["date"].iloc[0]),
        "last_date": str(sdf["date"].iloc[-1]),
        "n_total": int(n_total),
        "n_valid": int(len(sdf)),
        "avg_duration_min": safe_mean(sdf["duration"]),
        "avg_deep_min": safe_mean(sdf.get("sleep_deep_duration", pd.Series(dtype=float))),
        "avg_rem_min": safe_mean(sdf.get("sleep_rem_duration", pd.Series(dtype=float))),
        "avg_awake_min": safe_mean(sdf.get("sleep_awake_duration", pd.Series(dtype=float))),
        "avg_hr_bpm": safe_mean(sdf.get("avg_hr", pd.Series(dtype=float))),
        "avg_spo2_pct": safe_mean(sdf.get("avg_spo2", pd.Series(dtype=float))),
        "early_30d_avg_min": round(float(early30["duration"].mean()), 1) if len(early30) else None,
        "late_30d_avg_min": round(float(late30["duration"].mean()), 1) if len(late30) else None,
    }


def compute_steps_stats(daily):
    max_idx = daily["steps"].idxmax()
    return {
        "first_date": str(daily["date"].iloc[0]),
        "last_date": str(daily["date"].iloc[-1]),
        "n_days": int(len(daily)),
        "avg_daily": int(daily["steps"].mean()),
        "max_day": int(daily.loc[max_idx, "steps"]),
        "max_day_date": str(daily.loc[max_idx, "date"]),
        "days_over_10k": int((daily["steps"] >= 10000).sum()),
        "days_over_10k_pct": round(int((daily["steps"] >= 10000).sum()) / len(daily) * 100, 1),
    }


# ──────────────── charts ────────────────

BG = "#0f1117"
PANEL = "#1a1d27"


def chart_weight(wdf, stats, out_path):
    fig, ax = plt.subplots(figsize=(9, 12), dpi=120)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(PANEL)

    # 将实测数据 reindex 到每日序列：无记录的日期自动为 NaN，
    # matplotlib 遇到 NaN 自然断开折线，数据缺口一目了然
    daily_idx = pd.date_range(wdf["Date"].min(), wdf["Date"].max(), freq="D")
    wts_daily = wdf.set_index("Date")["Weight"].reindex(daily_idx)

    ax.plot(wts_daily.index, wts_daily.values, color="#5b9cf6", linewidth=1.2, alpha=0.6)
    ax.scatter(wdf["Date"].values, wdf["Weight"].values, color="#5b9cf6", s=12, alpha=0.5)

    # 不做 interpolate，保留 NaN 使均线也在缺口处断开
    roll = wts_daily.rolling(30, min_periods=10).mean()
    ax.plot(roll.index, roll.values, color="#ff6b6b", linewidth=3, label="30天移动均线")

    peak_date = pd.to_datetime(stats["peak_date"])
    ax.scatter([peak_date], [stats["peak_kg"]], color="#ffd700", s=200, marker="^", zorder=6)
    ax.annotate(
        f"峰值 {stats['peak_kg']}kg\n{stats['peak_date']}",
        xy=(peak_date, stats["peak_kg"]),
        xytext=(peak_date + timedelta(days=30), stats["peak_kg"] - 1.5),
        fontsize=15, color="#ffd700", fontweight="bold",
        arrowprops=dict(arrowstyle="->", color="#ffd700", lw=1.5),
    )

    last_dt = wdf.iloc[-1]["Date"]
    ax.scatter([last_dt], [stats["last_kg"]], color="#00e5a0", s=200, zorder=6)
    ax.annotate(
        f"当前 {stats['last_kg']}kg\n{stats['last_date']}",
        xy=(last_dt, stats["last_kg"]),
        xytext=(last_dt - timedelta(days=180), stats["last_kg"] - 2),
        fontsize=15, color="#00e5a0", fontweight="bold",
        arrowprops=dict(arrowstyle="->", color="#00e5a0", lw=1.5),
    )

    ax.set_title("体重趋势", fontsize=26, color="white", fontweight="bold", pad=18)
    subtitle = f"{stats['first_kg']}→{stats['last_kg']} kg（−{stats['drop_total_kg']} kg）  峰值至今 −{stats['drop_from_peak_kg']} kg"
    ax.text(0.5, 1.01, subtitle, transform=ax.transAxes, ha="center", fontsize=14, color="#aaa")
    ax.tick_params(colors="white", labelsize=12)
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%Y-%m"))
    ax.xaxis.set_major_locator(matplotlib.dates.MonthLocator(interval=3))
    plt.xticks(rotation=30)
    ax.set_ylabel("体重（kg）", color="white", fontsize=15)
    for s in ax.spines.values():
        s.set_color("#444")
    ax.grid(True, color="#333", linestyle="--", alpha=0.5)
    ax.legend(fontsize=13, facecolor=PANEL, labelcolor="white", edgecolor="#444", loc="upper right")

    plt.tight_layout(pad=2.5)
    fig.savefig(out_path, dpi=120, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close()


def chart_sleep(sdf, stats, out_path):
    df = sdf.copy()
    df["date_dt"] = pd.to_datetime(df["date"])
    for c in ("sleep_deep_duration", "sleep_rem_duration",
              "sleep_light_duration", "sleep_awake_duration", "duration"):
        df[c + "_h"] = df[c] / 60.0 if c in df.columns else 0.0

    fig, ax = plt.subplots(figsize=(9, 12), dpi=120)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(PANEL)

    x = df["date_dt"].values
    deep = df["sleep_deep_duration_h"].fillna(0).values
    rem = df["sleep_rem_duration_h"].fillna(0).values
    light = df["sleep_light_duration_h"].fillna(0).values
    awake = df["sleep_awake_duration_h"].fillna(0).values

    ax.bar(x, deep, width=0.8, color="#1565c0", label="深睡")
    ax.bar(x, rem, width=0.8, color="#7b1fa2", label="REM", bottom=deep)
    ax.bar(x, light, width=0.8, color="#0288d1", label="浅睡", bottom=deep + rem)
    ax.bar(x, awake, width=0.8, color="#e65100", label="清醒", bottom=deep + rem + light)

    early = df.head(30)
    late = df.tail(30)
    if len(early) and len(late):
        ax.hlines(stats["early_30d_avg_min"] / 60, early["date_dt"].iloc[0], early["date_dt"].iloc[-1],
                  color="#ffd700", linewidth=2.5, linestyle="--",
                  label=f"前30天均值 {stats['early_30d_avg_min']:.0f}min")
        ax.hlines(stats["late_30d_avg_min"] / 60, late["date_dt"].iloc[0], late["date_dt"].iloc[-1],
                  color="#00e5a0", linewidth=2.5, linestyle="--",
                  label=f"近30天均值 {stats['late_30d_avg_min']:.0f}min")
        delta = stats["late_30d_avg_min"] - stats["early_30d_avg_min"]
        sign = "+" if delta >= 0 else ""
        ax.text(0.98, 0.96, f"近30天 vs 前30天\n{sign}{delta:.0f}min",
                transform=ax.transAxes, ha="right", va="top", fontsize=15,
                color="#00e5a0" if delta >= 0 else "#ff6b6b", fontweight="bold",
                bbox=dict(boxstyle="round,pad=0.4", facecolor=PANEL, edgecolor="#444"))

    ax.set_title("睡眠结构趋势", fontsize=26, color="white", fontweight="bold", pad=18)
    ax.text(0.5, 1.01, f"深睡 / REM / 浅睡 / 清醒 · 均值 {stats['avg_duration_min']:.0f}min/晚",
            transform=ax.transAxes, ha="center", fontsize=14, color="#aaa")
    ax.tick_params(colors="white", labelsize=12)
    ax.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%m-%d"))
    ax.xaxis.set_major_locator(matplotlib.dates.WeekdayLocator(interval=3))
    plt.xticks(rotation=30)
    ax.set_ylabel("睡眠时长（小时）", color="white", fontsize=15)
    for s in ax.spines.values():
        s.set_color("#444")
    ax.grid(True, color="#333", linestyle="--", alpha=0.4, axis="y")
    ax.set_ylim(0, max(df["duration_h"].max() * 1.15, 10))
    ax.legend(fontsize=12, facecolor=PANEL, labelcolor="white",
              edgecolor="#444", loc="upper left", ncol=2)

    plt.tight_layout(pad=2.5)
    fig.savefig(out_path, dpi=120, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close()


def chart_steps(daily, stats, out_path):
    first_dt = pd.Timestamp(daily["date"].iloc[0])
    last_dt = pd.Timestamp(daily["date"].iloc[-1])
    start_dt = first_dt - timedelta(days=first_dt.weekday())
    end_dt = last_dt + timedelta(days=(6 - last_dt.weekday()))
    all_dates = pd.date_range(start_dt, end_dt, freq="D")
    step_dict = {pd.Timestamp(r["date"]): r["steps"] for _, r in daily.iterrows()}
    step_vals = np.array([step_dict.get(d, 0) for d in all_dates])
    n_weeks = len(all_dates) // 7
    grid = step_vals[:n_weeks * 7].reshape(n_weeks, 7)

    fig, ax = plt.subplots(figsize=(9, 12), dpi=120)
    fig.patch.set_facecolor(BG)
    ax.set_facecolor(BG)

    cell, gap = 1.0, 0.1
    for w in range(n_weeks):
        for d in range(7):
            v = grid[w, d]
            if v == 0:
                color = "#252830"
            elif v < 5000:
                color = "#2d4a2d"
            elif v < 10000:
                color = "#43a047"
            elif v < 15000:
                color = "#2e7d32"
            else:
                color = "#1b5e20"
            ax.add_patch(plt.Rectangle(
                (w * (cell + gap), d * (cell + gap)),
                cell, cell, color=color, linewidth=0,
            ))
            this_date = start_dt + timedelta(days=w * 7 + d)
            if str(this_date.date()) == stats["max_day_date"]:
                ax.text(w * (cell + gap) + cell / 2,
                        d * (cell + gap) + cell / 2,
                        "★", ha="center", va="center",
                        fontsize=8, color="#ffd700", fontweight="bold")

    month_labels = {}
    for i, d in enumerate(all_dates[:n_weeks * 7]):
        if d.day <= 7:
            w_idx = i // 7
            month_labels.setdefault(w_idx, d.strftime("%m月"))
    for w_idx, label in month_labels.items():
        ax.text(w_idx * (cell + gap) + cell / 2, -1.2, label,
                ha="center", va="top", fontsize=11, color="#aaa")
    for d, lbl in enumerate(["一", "二", "三", "四", "五", "六", "日"]):
        ax.text(-1.5, d * (cell + gap) + cell / 2, lbl,
                ha="right", va="center", fontsize=11, color="#aaa")

    ax.set_xlim(-2, n_weeks * (cell + gap) + 0.5)
    ax.set_ylim(-2, 7 * (cell + gap) + 3)
    ax.axis("off")

    legend_x = max(n_weeks * (cell + gap) - 15, 0)
    for i, (label, color) in enumerate([
        ("<5k", "#2d4a2d"), ("5-10k", "#43a047"),
        ("10-15k", "#2e7d32"), (">15k", "#1b5e20"),
    ]):
        ax.add_patch(plt.Rectangle(
            (legend_x + i * 3.5, 7 * (cell + gap) + 0.5),
            cell, cell, color=color,
        ))
        ax.text(legend_x + i * 3.5 + cell / 2, 7 * (cell + gap) + 2.0,
                label, ha="center", fontsize=10, color="#aaa")

    ax.text(0.5, 0.97,
            f"最高记录 {stats['max_day']:,}步 · {stats['max_day_date']} ★",
            transform=ax.transAxes, ha="center", va="top",
            fontsize=14, color="#ffd700", fontweight="bold")
    ax.set_title("每日步数热力图", fontsize=24, color="white",
                 fontweight="bold", pad=18, y=1.03)
    sub = f"日均 {stats['avg_daily']:,} 步 · 万步天数 {stats['days_over_10k']}天（{stats['days_over_10k_pct']}%）"
    ax.text(0.5, 1.005, sub, transform=ax.transAxes, ha="center", fontsize=13, color="#aaa")

    plt.tight_layout(pad=1.5)
    fig.savefig(out_path, dpi=120, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close()


# ──────────────── HTML dashboard ────────────────

DASHBOARD_TPL = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>Quant Self Tracker — Dashboard</title>
<style>
  body {{ background:#0f1117; color:#e6e6e6; font-family:-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif; margin:0; padding:24px; }}
  h1 {{ color:#fff; font-size:28px; margin:0 0 8px; }}
  .meta {{ color:#888; font-size:13px; margin-bottom:24px; }}
  .grid {{ display:grid; grid-template-columns: repeat(3, 1fr); gap:16px; margin-bottom:24px; }}
  .card {{ background:#1a1d27; border:1px solid #2a2d37; border-radius:8px; padding:16px; }}
  .card h2 {{ color:#fff; font-size:15px; margin:0 0 8px; }}
  .num {{ font-size:24px; color:#00e5a0; font-weight:bold; }}
  .sub {{ color:#888; font-size:12px; margin-top:4px; }}
  img {{ width:100%; max-width:900px; display:block; margin:0 auto 24px; border-radius:8px; }}
  pre {{ background:#1a1d27; padding:16px; border-radius:8px; overflow:auto; font-size:12px; }}
</style>
</head>
<body>
<h1>Quant Self Tracker</h1>
<div class="meta">生成于 {generated_at} · {weight_range}</div>

<div class="grid">
  <div class="card"><h2>体重</h2><div class="num">{last_kg} kg</div><div class="sub">{first_kg} → {last_kg}（−{drop_total_kg} kg） · 峰值至今 −{drop_from_peak_kg} kg</div></div>
  <div class="card"><h2>体脂</h2><div class="num">{bf_last}%</div><div class="sub">{bf_first}% → {bf_last}%</div></div>
  <div class="card"><h2>BMI</h2><div class="num">{bmi_last}</div><div class="sub">{bmi_first} → {bmi_last}</div></div>
  <div class="card"><h2>日均步数</h2><div class="num">{avg_daily:,}</div><div class="sub">万步天数 {days_over_10k}/{n_days}（{days_over_10k_pct}%）</div></div>
  <div class="card"><h2>平均睡眠</h2><div class="num">{sleep_h:.1f} h</div><div class="sub">深睡 {avg_deep_min:.0f}min · REM {avg_rem_min:.0f}min</div></div>
  <div class="card"><h2>静息心率</h2><div class="num">{avg_hr_bpm} bpm</div><div class="sub">睡眠时血氧 {avg_spo2_pct}%</div></div>
</div>

<img src="images/weight_trend.png" alt="weight">
<img src="images/sleep_pattern.png" alt="sleep">
<img src="images/steps_calendar.png" alt="steps">

<details>
<summary style="color:#888; cursor:pointer">原始 stats.json</summary>
<pre>{stats_json}</pre>
</details>
</body>
</html>
"""


def write_dashboard(stats, out_path):
    w = stats["weight"]
    s = stats["sleep"]
    st = stats["steps"]
    html = DASHBOARD_TPL.format(
        generated_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
        weight_range=f"{w['first_date']} ~ {w['last_date']}",
        last_kg=w["last_kg"], first_kg=w["first_kg"],
        drop_total_kg=w["drop_total_kg"], drop_from_peak_kg=w["drop_from_peak_kg"],
        bf_first=w["bf_first"] or "-", bf_last=w["bf_last"] or "-",
        bmi_first=w["bmi_first"] or "-", bmi_last=w["bmi_last"] or "-",
        avg_daily=st["avg_daily"],
        days_over_10k=st["days_over_10k"], n_days=st["n_days"],
        days_over_10k_pct=st["days_over_10k_pct"],
        sleep_h=(s["avg_duration_min"] or 0) / 60,
        avg_deep_min=s["avg_deep_min"] or 0,
        avg_rem_min=s["avg_rem_min"] or 0,
        avg_hr_bpm=s["avg_hr_bpm"] or "-",
        avg_spo2_pct=s["avg_spo2_pct"] or "-",
        stats_json=json.dumps(stats, ensure_ascii=False, indent=2),
    )
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)


# ──────────────── main ────────────────

def main():
    ap = argparse.ArgumentParser(description="生成本地健康 dashboard（PNG + HTML）")
    ap.add_argument("--weight-csv", default=os.environ.get("WEIGHT_CSV", "data/weight_data.csv"))
    ap.add_argument("--sleep-json", default=os.environ.get("SLEEP_JSON", "data/mi_sleep.json"))
    ap.add_argument("--steps-json", default=os.environ.get("STEPS_JSON", "data/mi_steps.json"))
    ap.add_argument("--out-dir", default=os.environ.get("OUT_DIR", "out"))
    args = ap.parse_args()

    setup_font()
    out = Path(args.out_dir)
    img = out / "images"
    img.mkdir(parents=True, exist_ok=True)

    stats = {}

    if Path(args.weight_csv).exists():
        wdf = load_weight(args.weight_csv)
        if not wdf.empty:
            ws = compute_weight_stats(wdf)
            stats["weight"] = ws
            chart_weight(wdf, ws, img / "weight_trend.png")
            print(f"  ✓ weight: {ws['n_records']} 条 → images/weight_trend.png")
    else:
        print(f"  ⚠ 体重 CSV 缺失：{args.weight_csv}", file=sys.stderr)

    if Path(args.sleep_json).exists():
        sdf, n_total = load_sleep(args.sleep_json)
        if not sdf.empty:
            ss = compute_sleep_stats(sdf, n_total)
            stats["sleep"] = ss
            chart_sleep(sdf, ss, img / "sleep_pattern.png")
            print(f"  ✓ sleep: {ss['n_valid']}/{ss['n_total']} 条 → images/sleep_pattern.png")
    else:
        print(f"  ⚠ 睡眠 JSON 缺失：{args.sleep_json}", file=sys.stderr)

    if Path(args.steps_json).exists():
        stdf, _ = load_steps(args.steps_json)
        if not stdf.empty:
            sts = compute_steps_stats(stdf)
            stats["steps"] = sts
            chart_steps(stdf, sts, img / "steps_calendar.png")
            print(f"  ✓ steps: {sts['n_days']} 天 → images/steps_calendar.png")
    else:
        print(f"  ⚠ 步数 JSON 缺失：{args.steps_json}", file=sys.stderr)

    if not stats:
        print("没有任何数据可处理，退出", file=sys.stderr)
        sys.exit(1)

    with open(out / "stats.json", "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False, indent=2)
    print(f"  ✓ stats.json")

    if "weight" in stats and "sleep" in stats and "steps" in stats:
        write_dashboard(stats, out / "dashboard.html")
        print(f"  ✓ dashboard.html")

    print(f"\n完成 → {out.resolve()}")


if __name__ == "__main__":
    main()
