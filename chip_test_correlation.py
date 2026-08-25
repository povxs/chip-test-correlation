#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
芯片测试系统逐颗对比分析工具 (Chip Test System Correlation Tool)

功能：
  1. 解析两套测试系统的 CSV 数据（自动识别格式，动态提取测试项和芯片数）
  2. 按 PART_ID 逐颗配对，逐项计算差值
  3. 差值相对 spec 上下限窗口计算百分比
  4. Tkinter GUI：选择测试项画图、一键导出所有图表
  5. 支持 PNG / PDF / CSV / HTML / Excel 多种导出格式
  6. 相对spec%筛选（GUI手动设置阈值或CLI --rel-spec-threshold）
  7. Excel汇总表（超出spec%阈值的行标红，支持自动筛选/排序）
  8. GUI汇总表窗口（Treeview可排序，双击查看图表）

依赖：
  matplotlib  (pip install matplotlib)
  openpyxl    (pip install openpyxl)  — Excel导出

用法：
  GUI模式：  python chip_test_correlation.py
  命令行：   python chip_test_correlation.py --mts file1.csv --sts file2.csv --outdir ./output --rel-spec-threshold 10
"""

import csv
import io
import json
import math
import os
import sys
import argparse
import statistics
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from collections import defaultdict

# ============================================================================
#  常量
# ============================================================================
METADATA_COLS = {"SITE_NUM", "PART_ID", "PASSFG", "SOFT_BIN", "T_TIME", "TEST_NUM"}

# 差异颜色 (中国惯例：红=正/涨，绿=负/跌)
COLOR_POSITIVE = "#E74C3C"   # 红
COLOR_NEGATIVE = "#27AE60"   # 绿
COLOR_ZERO = "#95A5A6"       # 灰


# ============================================================================
#  CSV 解析层
# ============================================================================
def _parse_float(s):
    """安全解析浮点数，失败返回 None"""
    if s is None:
        return None
    s = s.strip()
    if not s:
        return None
    try:
        return float(s)
    except (ValueError, TypeError):
        return None


def parse_csv(filepath):
    """
    自动识别芯片测试 CSV 格式，动态提取测试项、芯片数据、限值。
    
    返回:
        {
            'system_name': str,
            'test_items': {name: {'name', 'col_idx', 'unit', 'll', 'ul'}},
            'chips': {part_id: {'site', 'part_id', 'pass', 't_time', test_name: val, ...}},
            'chip_count': int,
        }
    """
    with open(filepath, "r", encoding="utf-8-sig") as f:
        content = f.read()

    # 用 csv 模块正确解析
    reader = csv.reader(io.StringIO(content))
    all_rows = list(reader)

    if not all_rows:
        raise ValueError(f"空文件: {filepath}")

    # 1. 找 header 行（含 SITE_NUM）
    header_idx = None
    for i, row in enumerate(all_rows):
        if row and row[0].strip() == "SITE_NUM":
            header_idx = i
            break
    if header_idx is None:
        raise ValueError(f"找不到 header 行 (SITE_NUM): {filepath}")

    header = all_rows[header_idx]

    # 2. 找 Unit / LimitL / LimitU 行
    unit_idx, limitl_idx, limitu_idx = None, None, None
    for j in range(header_idx + 1, min(header_idx + 10, len(all_rows))):
        first = all_rows[j][0].strip() if all_rows[j] else ""
        if first == "Unit" and unit_idx is None:
            unit_idx = j
        elif first == "LimitL" and limitl_idx is None:
            limitl_idx = j
        elif first == "LimitU" and limitu_idx is None:
            limitu_idx = j

    units_row = all_rows[unit_idx] if unit_idx is not None else []
    limitl_row = all_rows[limitl_idx] if limitl_idx is not None else []
    limitu_row = all_rows[limitu_idx] if limitu_idx is not None else []

    # 3. 提取测试项（跳过元数据列）
    test_items = {}
    for col_idx, col_name in enumerate(header):
        col_name = col_name.strip()
        if not col_name or col_name in METADATA_COLS:
            continue
        unit = units_row[col_idx].strip() if col_idx < len(units_row) else ""
        ll = _parse_float(limitl_row[col_idx]) if col_idx < len(limitl_row) else None
        ul = _parse_float(limitu_row[col_idx]) if col_idx < len(limitu_row) else None
        test_items[col_name] = {
            "name": col_name,
            "col_idx": col_idx,
            "unit": unit,
            "ll": ll,
            "ul": ul,
        }

    # 4. 解析芯片数据
    data_start = max(filter(lambda x: x is not None, [unit_idx, limitl_idx, limitu_idx, header_idx])) + 1
    chips = {}
    for i in range(data_start, len(all_rows)):
        row = all_rows[i]
        if not row or not row[0].strip():
            continue
        try:
            part_id = int(row[1])
        except (ValueError, IndexError):
            continue

        chip = {
            "site": row[0].strip(),
            "part_id": part_id,
            "pass": row[2].strip() if len(row) > 2 else "",
            "t_time": _parse_float(row[4]) if len(row) > 4 else None,
        }
        for name, item in test_items.items():
            ci = item["col_idx"]
            chip[name] = _parse_float(row[ci]) if ci < len(row) else None
        chips[part_id] = chip

    system_name = all_rows[0][0].strip() if all_rows and all_rows[0] else "Unknown"

    return {
        "system_name": system_name,
        "test_items": test_items,
        "chips": chips,
        "chip_count": len(chips),
    }


# ============================================================================
#  对比计算层
# ============================================================================
def categorize(name):
    """按测试项名称自动分类（可扩展）"""
    n = name.lower()
    if n.startswith("os_") or "_kelvin" in n:
        return "OS 开短路"
    if "leak" in n:
        return "Leakage 漏电流"
    if n.startswith("iq_") or "delta_iq" in n:
        return "IQ 静态电流"
    if any(k in n for k in ["rds", "ron", "fet_"]):
        return "Rds/FET 导通电阻"
    if n.startswith("r_"):
        return "Resistance 电阻"
    if any(k in n for k in ["trim", "trimmed", "trim_check"]):
        return "Trim 校准"
    if any(k in n for k in ["vbg", "vref", "iztc", "clk_osc", "vptat", "spec_vbatn"]):
        return "Reference 基准"
    if any(k in n for k in ["buck", "boost", "bst", "vout", "vbus", "vusb", "vwpc", "vo1", "pmid"]):
        return "Buck/Boost 变换器"
    if any(k in n for k in ["ocp", "ovp", "uvp", "scp", "therm", "prot"]):
        return "Protection 保护"
    if any(k in n for k in ["flag", "stat", "mask", "addr", "por"]):
        return "Digital 数字"
    if any(k in n for k in ["vbat", "ibus", "voltage", "current"]):
        return "Voltage/Current 电压电流"
    return "Other 其他"


def classify_diff(positive, negative, zero, valid_rel):
    """判定差异类型"""
    total = positive + negative + zero
    if total == 0:
        return "N/A"
    consistency = max(positive, negative) / total * 100
    mean_rel = abs(statistics.mean(valid_rel)) if valid_rel else 0
    max_rel = max(abs(r) for r in valid_rel) if valid_rel else 0
    if mean_rel < 1 and max_rel < 5:
        return "高度一致"
    if consistency >= 90:
        return "系统性偏移"
    if consistency < 70:
        return "随机波动"
    return "部分一致"


def compute_correlation(mts_data, sts_data):
    """
    逐颗逐项计算差异。
    
    返回:
        {
            'results': [逐项结果],
            'meta': {系统信息、芯片数、测试项数等}
        }
    """
    # 共有芯片
    common_chips = sorted(set(mts_data["chips"].keys()) & set(sts_data["chips"].keys()))
    # 共有测试项（按 MTS 导入顺序，不排序）
    mts_names = set(mts_data["test_items"].keys())
    sts_names = set(sts_data["test_items"].keys())
    common_items = [name for name in mts_data["test_items"] if name in sts_names]

    results = []
    for item_name in common_items:
        mts_item = mts_data["test_items"][item_name]
        sts_item = sts_data["test_items"][item_name]

        ll = mts_item["ll"]
        ul = mts_item["ul"]
        unit = mts_item["unit"] or sts_item["unit"]
        spec_window = (ul - ll) if (ll is not None and ul is not None) else None

        per_chip = []
        for pid in common_chips:
            mv = mts_data["chips"][pid].get(item_name)
            sv = sts_data["chips"][pid].get(item_name)
            if mv is None or sv is None:
                per_chip.append({
                    "part_id": pid, "mts_val": None, "sts_val": None,
                    "abs_diff": None, "rel_diff_spec": None, "direction": "N/A",
                })
                continue
            diff = mv - sv
            rel = None
            if spec_window is not None and abs(spec_window) > 1e-12:
                rel = (diff / spec_window) * 100
            if abs(diff) < 1e-12:
                d = "zero"
            elif diff > 0:
                d = "positive"
            else:
                d = "negative"
            per_chip.append({
                "part_id": pid, "mts_val": mv, "sts_val": sv,
                "abs_diff": diff, "rel_diff_spec": rel, "direction": d,
            })

        # 统计
        valid_diffs = [p["abs_diff"] for p in per_chip if p["abs_diff"] is not None]
        valid_rel = [p["rel_diff_spec"] for p in per_chip if p["rel_diff_spec"] is not None]
        pos = sum(1 for p in per_chip if p["direction"] == "positive")
        neg = sum(1 for p in per_chip if p["direction"] == "negative")
        zer = sum(1 for p in per_chip if p["direction"] == "zero")

        stats = {
            "mean_diff": statistics.mean(valid_diffs) if valid_diffs else None,
            "median_diff": statistics.median(valid_diffs) if valid_diffs else None,
            "max_diff": max(valid_diffs) if valid_diffs else None,
            "min_diff": min(valid_diffs) if valid_diffs else None,
            "std_diff": statistics.stdev(valid_diffs) if len(valid_diffs) > 1 else 0,
            "mean_rel_spec": statistics.mean(valid_rel) if valid_rel else None,
            "max_rel_spec": max(abs(r) for r in valid_rel) if valid_rel else None,
            "positive": pos, "negative": neg, "zero": zer,
            "consistency": max(pos, neg) / len(valid_diffs) * 100 if valid_diffs else 0,
            "diff_type": classify_diff(pos, neg, zer, valid_rel),
        }

        # 差异程度
        if not valid_rel:
            level = "N/A"
        else:
            mr = abs(statistics.mean(valid_rel)) if valid_rel else 0
            if mr < 1:
                level = "极小(<1%)"
            elif mr < 5:
                level = "小(1-5%)"
            elif mr < 20:
                level = "中(5-20%)"
            elif mr < 100:
                level = "大(20-100%)"
            else:
                level = "极大(>100%)"

        results.append({
            "name": item_name,
            "category": categorize(item_name),
            "unit": unit,
            "ll": ll, "ul": ul,
            "sts_ll": sts_item["ll"], "sts_ul": sts_item["ul"],
            "spec_window": spec_window,
            "limit_same": (ll == sts_item["ll"] and ul == sts_item["ul"]),
            "per_chip": per_chip,
            "stats": stats,
            "level": level,
        })

    meta = {
        "mts_system": mts_data["system_name"],
        "sts_system": sts_data["system_name"],
        "common_chips": common_chips,
        "common_chip_count": len(common_chips),
        "mts_chip_count": mts_data["chip_count"],
        "sts_chip_count": sts_data["chip_count"],
        "mts_item_count": len(mts_data["test_items"]),
        "sts_item_count": len(sts_data["test_items"]),
        "common_item_count": len(common_items),
        "mts_only_count": len(mts_names - sts_names),
        "sts_only_count": len(sts_names - mts_names),
    }
    return {"results": results, "meta": meta}


# ============================================================================
#  图表工具
# ============================================================================
def _setup_chinese_font():
    """配置 matplotlib 中文字体"""
    import matplotlib
    import matplotlib.font_manager as fm
    # 尝试设置中文字体
    candidates = ["SimHei", "Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC", "SimSun", "STSong"]
    available = {f.name for f in fm.fontManager.ttflist}
    for name in candidates:
        if name in available:
            matplotlib.rcParams["font.sans-serif"] = [name, "DejaVu Sans"]
            matplotlib.rcParams["axes.unicode_minus"] = False
            return name
    # 注册字体文件
    for fpath in ["C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/NotoSansSC-VF.ttf"]:
        if os.path.isfile(fpath):
            try:
                fm.fontManager.addfont(fpath)
                prop = fm.FontProperties(fname=fpath)
                matplotlib.rcParams["font.sans-serif"] = [prop.get_name(), "DejaVu Sans"]
                matplotlib.rcParams["axes.unicode_minus"] = False
                return prop.get_name()
            except Exception:
                pass
    return None


def auto_scale_y(values):
    """根据差值数据自动选择合适的纵轴范围和刻度间隔"""
    valid = [v for v in values if v is not None]
    if not valid:
        return -1, 1, 0.5
    vmin, vmax = min(valid), max(valid)
    data_range = vmax - vmin
    if data_range < 1e-15:
        center = vmin if abs(vmin) > 1e-15 else 0
        half = max(abs(center) * 0.2, 1e-6)
    else:
        half = data_range * 0.15
    y_min = vmin - half
    y_max = vmax + half
    # 计算"漂亮"刻度
    raw_step = (y_max - y_min) / 8
    if raw_step <= 0:
        raw_step = 1
    magnitude = 10 ** math.floor(math.log10(abs(raw_step)))
    normalized = raw_step / magnitude
    for nice in [1, 2, 5, 10]:
        if normalized <= nice:
            nice_step = nice * magnitude
            break
    else:
        nice_step = 10 * magnitude
    return y_min, y_max, nice_step


def draw_chart(ax, item, meta=None, mode="diff"):
    """在给定的 ax 上绘制图表

    Args:
        ax: matplotlib axes
        item: 单个测试项字典
        meta: 元信息（暂未使用）
        mode: 图表类型
            "diff"    - 差值散点图（MTS - STS），Y 轴为绝对差值
            "pct"     - 相对 spec 偏差 % 图，Y 轴为相对 spec 百分比
            "compare" - 双平台测试值对比图（两条折线 + spec 上下限参考线）
    """
    ax.clear()
    per_chip = item["per_chip"]
    valid = [p for p in per_chip if p["abs_diff"] is not None]

    # ---- 收集5项核心统计（info box 通用） ----
    diffs = [p["abs_diff"] for p in valid]
    rels = [p["rel_diff_spec"] for p in valid if p["rel_diff_spec"] is not None]
    abs_diffs = [abs(d) for d in diffs]
    max_abs_diff = max(abs_diffs) if abs_diffs else None
    min_abs_diff = min(abs_diffs) if abs_diffs else None
    max_rel = max(rels) if rels else None
    min_rel = min(rels) if rels else None
    mean_rel = statistics.mean(rels) if rels else None
    std_rel = statistics.stdev(rels) if len(rels) > 1 else 0.0
    mean_diff = statistics.mean(diffs) if diffs else None
    std_diff = statistics.stdev(diffs) if len(diffs) > 1 else 0.0

    # ---- 不同模式的数据 ----
    if mode == "diff":
        pids = [p["part_id"] for p in valid]
        yvals = [p["abs_diff"] for p in valid]
        colors = []
        for d in yvals:
            if abs(d) < 1e-12:
                colors.append(COLOR_ZERO)
            elif d > 0:
                colors.append(COLOR_POSITIVE)
            else:
                colors.append(COLOR_NEGATIVE)
        ax.axhline(y=0, color="#FF0000", linestyle="--", linewidth=1, alpha=0.6, zorder=3)
        sw = item.get("spec_window")
        if sw is not None and abs(sw) > 1e-12:
            ax.axhline(y=sw, color="#3498DB", linestyle=":", linewidth=0.8, alpha=0.4)
            ax.axhline(y=-sw, color="#3498DB", linestyle=":", linewidth=0.8, alpha=0.4)
        ax.scatter(pids, yvals, c=colors, s=50, zorder=5, edgecolors="white", linewidth=0.5)
        ax.plot(pids, yvals, color="#BDC3C7", linewidth=0.8, alpha=0.5, zorder=4)
        u = item.get("unit", "")
        ax.set_ylabel(f"差值 (MTS - STS) [{u}]" if u else "差值 (MTS - STS)", fontsize=9)

    elif mode == "pct":
        pids = []
        yvals = []
        for p in valid:
            if p["rel_diff_spec"] is not None:
                pids.append(p["part_id"])
                yvals.append(p["rel_diff_spec"])
        colors = []
        for r in yvals:
            if abs(r) < 0.01:
                colors.append("#27AE60")   # 极小：绿
            elif abs(r) < 5:
                colors.append("#82C99B")
            elif abs(r) < 20:
                colors.append("#F1C40F")
            elif abs(r) < 100:
                colors.append("#E67E22")
            else:
                colors.append("#E74C3C")
        ax.axhline(y=0, color="#FF0000", linestyle="--", linewidth=1, alpha=0.6, zorder=3)
        ax.axhline(y=10, color="#F39C12", linestyle=":", linewidth=0.8, alpha=0.5)
        ax.axhline(y=-10, color="#F39C12", linestyle=":", linewidth=0.8, alpha=0.5)
        if yvals:
            ax.scatter(pids, yvals, c=colors, s=50, zorder=5, edgecolors="white", linewidth=0.5)
            ax.plot(pids, yvals, color="#BDC3C7", linewidth=0.8, alpha=0.5, zorder=4)
        ax.set_ylabel("相对 spec 偏差 [%]", fontsize=9)

    elif mode == "compare":
        mts_pids, mts_vals, sts_pids, sts_vals = [], [], [], []
        for p in valid:
            if p["mts_val"] is not None:
                mts_pids.append(p["part_id"])
                mts_vals.append(p["mts_val"])
            if p["sts_val"] is not None:
                sts_pids.append(p["part_id"])
                sts_vals.append(p["sts_val"])
        # spec 上下限参考线
        ll, ul = item.get("ll"), item.get("ul")
        if ll is not None and ul is not None:
            ax.axhline(y=ul, color="#E74C3C", linestyle="--", linewidth=1, alpha=0.5, label="UL")
            ax.axhline(y=ll, color="#E74C3C", linestyle="--", linewidth=1, alpha=0.5, label="LL")
        # 双平台折线（点线图）
        if mts_vals:
            ax.plot(mts_pids, mts_vals, color="#1F77B4", marker="o", markersize=6,
                    linewidth=1.5, label=f"MTS2000", zorder=5)
        if sts_vals:
            all_pids = sorted(set(mts_pids) | set(sts_pids))
            sts_dict = dict(zip(sts_pids, sts_vals))
            sts_x = [pid for pid in all_pids if pid in sts_dict]
            sts_y = [sts_dict[pid] for pid in sts_x]
            ax.plot(sts_x, sts_y, color="#FF7F0E", marker="s", markersize=6,
                    linewidth=1.5, linestyle="--", label=f"STS8300", zorder=5)
        u = item.get("unit", "")
        ax.set_ylabel(f"测试值 [{u}]" if u else "测试值", fontsize=9)
        ax.legend(loc="best", fontsize=8, frameon=True, facecolor="white", framealpha=0.85)

    if not valid:
        ax.text(0.5, 0.5, "无有效数据", ha="center", va="center",
                transform=ax.transAxes, fontsize=14)
        return

    # Y 轴范围
    y_min, y_max, tick_step = auto_scale_y(yvals if mode != "compare" else (mts_vals + sts_vals))
    # compare 模式：spec 窗口很窄时，matplotlib 自动用 +/-offset 偏移显示会让用户误判
    # 强制关闭 y 轴偏移，直接显示真实数值
    if mode == "compare":
        ax.ticklabel_format(useOffset=False, axis="y")
        # 同时强制 spec 参考线在 UL/LL 真实位置
        if ll is not None and ul is not None:
            # 让 Y 范围至少能覆盖到 spec 限值
            y_min = min(y_min, ll - (ul - ll) * 0.2)
            y_max = max(y_max, ul + (ul - ll) * 0.2)
    ax.set_ylim(y_min, y_max)
    ax.yaxis.set_major_locator(_make_ticker(tick_step))

    # X 轴
    ax.set_xticks(sorted(set(p["part_id"] for p in valid)))
    pids_sorted = sorted(set(p["part_id"] for p in valid))
    if len(pids_sorted) > 20:
        ax.xaxis.set_major_locator(_make_ticker(max(1, len(pids_sorted) // 10)))

    # 标签（不含类别）
    mode_label = {"diff": "差值散点图", "pct": "相对spec偏差%", "compare": "双平台对比"}
    ax.set_title(f"{item['name']}  ({mode_label.get(mode, '')})", fontsize=10, fontweight="bold", pad=10)
    ax.set_xlabel("DUT 编号", fontsize=9)

    # 网格
    ax.grid(True, alpha=0.2, linestyle="-")

    # ---- 统一 info box：仅保留 5 项 ----
    u = item.get("unit", "")
    unit_pct = "" if u else "%"
    ll, ul = item.get("ll"), item.get("ul")
    sw = item.get("spec_window")
    info_lines = []
    if ll is not None and ul is not None and sw is not None:
        info_lines.append(f"Spec: [{ll:.4g}, {ul:.4g}]  窗口: {sw:.4g}")
    if max_abs_diff is not None and min_abs_diff is not None:
        info_lines.append(f"|差| max/min: {max_abs_diff:.6g}{(' '+u) if u else ''} / {min_abs_diff:.6g}{(' '+u) if u else ''}")
    if max_rel is not None and min_rel is not None:
        info_lines.append(f"相对spec% max/min: {max_rel:.2f}% / {min_rel:.2f}%")
    if mean_rel is not None:
        info_lines.append(f"相对spec% 均值/标准差: {mean_rel:.2f}% / {std_rel:.2f}%")
    if mean_diff is not None:
        info_lines.append(f"差值 均值/标准差: {mean_diff:.6g}{(' '+u) if u else ''} / {std_diff:.6g}{(' '+u) if u else ''}")
    info_text = "\n".join(info_lines)
    ax.text(0.98, 0.98, info_text, transform=ax.transAxes, fontsize=8,
            verticalalignment="top", horizontalalignment="right",
            bbox=dict(boxstyle="round,pad=0.4", facecolor="white",
                      edgecolor="#888888", alpha=0.9), zorder=10)


def _make_ticker(step):
    """返回 matplotlib MultipleLocator"""
    import matplotlib.ticker as mticker
    return mticker.MultipleLocator(step)


# ============================================================================
#  导出：CSV
# ============================================================================
def export_csv(results, meta, output_dir):
    """导出逐颗逐项差值明细 CSV + 逐项汇总 CSV"""
    os.makedirs(output_dir, exist_ok=True)

    # 1. 逐颗明细
    detail_path = os.path.join(output_dir, "per_chip_diff_detail.csv")
    with open(detail_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["TestName", "Unit", "LL", "UL", "SpecWindow",
                     "PartID", "MTS_Val", "STS_Val", "AbsDiff", "RelDiffSpec(%)", "Direction"])
        for item in results:
            for p in item["per_chip"]:
                w.writerow([
                    item["name"], item["unit"],
                    item["ll"], item["ul"], item["spec_window"],
                    p["part_id"], p["mts_val"], p["sts_val"],
                    p["abs_diff"], p["rel_diff_spec"], p["direction"],
                ])

    # 2. 逐项汇总
    summary_path = os.path.join(output_dir, "item_summary.csv")
    with open(summary_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["TestName", "Unit", "LL", "UL", "SpecWindow",
                     "ChipCount", "MeanDiff", "MedianDiff", "MinDiff", "MaxDiff",
                     "StdDiff", "MeanRelSpec(%)", "MaxAbsRelSpec(%)", "MaxRelSpec(%)", "MinRelSpec(%)",
                     "StdRelSpec(%)",
                     "Positive", "Negative", "Zero", "Consistency(%)",
                     "DiffType", "Level", "LimitSame"])
        for item in results:
            s = item["stats"]
            rels = [p["rel_diff_spec"] for p in item["per_chip"]
                    if p["rel_diff_spec"] is not None]
            min_rel = min(rels) if rels else None
            max_rel = max(rels) if rels else None
            std_rel = statistics.stdev(rels) if len(rels) > 1 else 0.0
            w.writerow([
                item["name"], item["unit"],
                item["ll"], item["ul"], item["spec_window"],
                len([p for p in item["per_chip"] if p["abs_diff"] is not None]),
                s["mean_diff"], s["median_diff"], s["min_diff"], s["max_diff"],
                s["std_diff"], s["mean_rel_spec"], s["max_rel_spec"], max_rel, min_rel,
                std_rel,
                s["positive"], s["negative"], s["zero"], s["consistency"],
                s["diff_type"], item["level"], item["limit_same"],
            ])

    return detail_path, summary_path


# ============================================================================
#  导出：Excel 汇总表（带条件标红）
# ============================================================================
def export_excel_summary(results, meta, output_path,
                        rel_spec_threshold=None, red_rules=("mean",), red_rule=None):
    """
    导出汇总表到 Excel + 原始数据 sheet。

    Args:
        results: compute_correlation 返回的 results 列表
        meta: 元信息
        output_path: 输出 .xlsx 路径
        rel_spec_threshold: 相对spec%阈值（None=不标红）
        red_rules: 标红规则（可多选，取并集，任一满足即标红）
            "mean"    - |均值相对spec%| > threshold 标红
            "max_abs" - 最大绝对相对spec%（MaxAbsRelSpec） > threshold 标红（任一颗芯片超限即标红）
            空列表/元组 = 不标红
        red_rule: （兼容旧调用）字符串单规则，等价于 red_rules=[red_rule]，旧值 "max" 映射为 "max_abs"
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "汇总"

    # ── 表头 ──
    headers = [
        "TestName", "Unit", "LL", "UL", "SpecWindow",
        "ChipCount", "MeanDiff", "MaxAbsDiff", "StdDiff",
        "MeanRelSpec(%)", "MaxAbsRelSpec(%)", "MaxRelSpec(%)", "MinRelSpec(%)", "StdRelSpec(%)",
        "Positive", "Negative", "Zero", "Consistency(%)",
        "DiffType", "Level", "LimitSame",
    ]

    header_font = Font(bold=True, color="FFFFFF", size=10)
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    header_align = Alignment(horizontal="center", vertical="center")
    thin_border = Border(
        left=Side(style="thin", color="D9D9D9"),
        right=Side(style="thin", color="D9D9D9"),
        top=Side(style="thin", color="D9D9D9"),
        bottom=Side(style="thin", color="D9D9D9"),
    )

    for col, h in enumerate(headers, 1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = header_align
        cell.border = thin_border

    # ── 标红样式 ──
    red_fill = PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid")
    red_font = Font(color="9C0006")
    normal_font = Font(size=10)

    threshold = abs(rel_spec_threshold) if rel_spec_threshold is not None else 0
    # 兼容字符串（旧调用）与列表（多选并集）
    if red_rule is not None:
        rules = [red_rule]
    elif isinstance(red_rules, str):
        rules = [red_rules]
    else:
        rules = list(red_rules or [])
    # 旧值 "max" → 新语义 "max_abs"（最大绝对值）
    rules = ["max_abs" if r == "max" else r for r in rules]

    # ── 数据行 ──
    for row_idx, item in enumerate(results, 2):
        s = item["stats"]
        diffs = [p["abs_diff"] for p in item["per_chip"] if p["abs_diff"] is not None]
        rels = [p["rel_diff_spec"] for p in item["per_chip"]
                if p["rel_diff_spec"] is not None]
        max_abs = max(abs(d) for d in diffs) if diffs else None
        chip_count = len(diffs)
        max_abs_rel = s["max_rel_spec"]  # 已是非负的 max(abs(rels))
        max_rel = max(rels) if rels else None
        min_rel = min(rels) if rels else None
        std_rel = statistics.stdev(rels) if len(rels) > 1 else 0.0
        std_diff_local = statistics.stdev(diffs) if len(diffs) > 1 else 0.0

        row_data = [
            item["name"], item["unit"],
            item["ll"], item["ul"], item["spec_window"],
            chip_count,
            s["mean_diff"], max_abs, std_diff_local,
            s["mean_rel_spec"], max_abs_rel, max_rel, min_rel, std_rel,
            s["positive"], s["negative"], s["zero"], s["consistency"],
            s["diff_type"], item["level"], item["limit_same"],
        ]

        # 判断是否标红（多规则并集：任一满足即标红）
        highlight = False
        if threshold > 0:
            for r2 in rules:
                if r2 == "max_abs" and max_abs_rel is not None and max_abs_rel > threshold:
                    highlight = True
                    break
                elif r2 == "mean" and s["mean_rel_spec"] is not None and abs(s["mean_rel_spec"]) > threshold:
                    highlight = True
                    break

        for col, val in enumerate(row_data, 1):
            cell = ws.cell(row=row_idx, column=col, value=val)
            cell.border = thin_border
            if highlight:
                cell.fill = red_fill
                cell.font = red_font
            else:
                cell.font = normal_font

    # ── 自动列宽 ──
    for col in range(1, len(headers) + 1):
        max_len = len(str(headers[col - 1]))
        for row in range(2, min(len(results) + 2, 200)):
            val = ws.cell(row=row, column=col).value
            if val is not None:
                max_len = max(max_len, len(str(val)))
        ws.column_dimensions[get_column_letter(col)].width = min(max_len + 3, 55)

    # ── 冻结首行 + 自动筛选 ──
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(results) + 1}"

    # ── 第二个 sheet：差异类型统计 ──
    ws2 = wb.create_sheet("差异统计")
    from collections import Counter
    type_dist = Counter(r["stats"]["diff_type"] for r in results)
    level_dist = Counter(r["level"] for r in results)

    ws2.cell(row=1, column=1, value="差异类型").font = header_font
    ws2.cell(row=1, column=1).fill = header_fill
    ws2.cell(row=1, column=2, value="数量").font = header_font
    ws2.cell(row=1, column=2).fill = header_fill
    for i, (k, v) in enumerate(sorted(type_dist.items(), key=lambda x: -x[1]), 2):
        ws2.cell(row=i, column=1, value=k)
        ws2.cell(row=i, column=2, value=v)

    start_row = len(type_dist) + 4
    ws2.cell(row=start_row, column=1, value="差异程度").font = header_font
    ws2.cell(row=start_row, column=1).fill = header_fill
    ws2.cell(row=start_row, column=2, value="数量").font = header_font
    ws2.cell(row=start_row, column=2).fill = header_fill
    for i, (k, v) in enumerate(sorted(level_dist.items(), key=lambda x: -x[1]), start_row + 1):
        ws2.cell(row=i, column=1, value=k)
        ws2.cell(row=i, column=2, value=v)

    ws2.column_dimensions["A"].width = 20
    ws2.column_dimensions["B"].width = 10

    # ── 第三个 sheet：原始数据（MTS / STS 每颗每项） ──
    ws3 = wb.create_sheet("原始数据")
    all_chips = sorted(set(int(p["part_id"]) for r in results
                            for p in r["per_chip"]
                            if p.get("part_id") is not None))
    ws3.cell(row=1, column=1, value="TestName").font = header_font
    ws3.cell(row=1, column=1).fill = header_fill
    ws3.cell(row=1, column=2, value="Unit").font = header_font
    ws3.cell(row=1, column=2).fill = header_fill
    for i, pid in enumerate(all_chips):
        c1 = ws3.cell(row=1, column=3 + i * 2, value=f"MTS_{pid}")
        c1.font = header_font; c1.fill = header_fill
        c2 = ws3.cell(row=1, column=4 + i * 2, value=f"STS_{pid}")
        c2.font = header_font; c2.fill = header_fill

    for row_idx, item in enumerate(results, 2):
        ws3.cell(row=row_idx, column=1, value=item["name"]).border = thin_border
        ws3.cell(row=row_idx, column=2, value=item["unit"]).border = thin_border
        chip_dict = {p["part_id"]: p for p in item["per_chip"]}
        for i, pid in enumerate(all_chips):
            p = chip_dict.get(pid)
            mts_v = p["mts_val"] if p else None
            sts_v = p["sts_val"] if p else None
            c_mts = ws3.cell(row=row_idx, column=3 + i * 2, value=mts_v)
            c_mts.border = thin_border
            c_sts = ws3.cell(row=row_idx, column=4 + i * 2, value=sts_v)
            c_sts.border = thin_border

    ws3.column_dimensions["A"].width = 28
    ws3.column_dimensions["B"].width = 8
    for i in range(len(all_chips)):
        ws3.column_dimensions[get_column_letter(3 + i * 2)].width = 11
        ws3.column_dimensions[get_column_letter(4 + i * 2)].width = 11
    ws3.freeze_panes = "C2"

    wb.save(output_path)
    return output_path
def export_png(item, filepath, dpi=150, mode="diff"):
    """导出单个测试项的图表为 PNG"""
    import matplotlib.pyplot as plt
    _setup_chinese_font()
    fig, ax = plt.subplots(figsize=(10, 6))
    draw_chart(ax, item, mode=mode)
    fig.tight_layout()
    fig.savefig(filepath, dpi=dpi, bbox_inches="tight")
    plt.close(fig)


def export_all_png(results, output_dir, progress_callback=None, mode="diff"):
    """一键导出所有测试项图表为 PNG

    Args:
        mode: 图表模式 ("diff" / "pct" / "compare")
    """
    suffix = "" if mode == "diff" else f"_{mode}"
    charts_dir = os.path.join(output_dir, f"charts{suffix}")
    os.makedirs(charts_dir, exist_ok=True)
    _setup_chinese_font()
    total = len(results)
    for i, item in enumerate(results):
        safe_name = item["name"].replace("/", "_").replace("\\", "_").replace(":", "_")
        filepath = os.path.join(charts_dir, f"{safe_name}.png")
        export_png(item, filepath, mode=mode)
        if progress_callback:
            progress_callback(i + 1, total)
    return charts_dir


def export_pdf(results, output_dir, progress_callback=None, mode="diff"):
    """导出所有测试项图表为多页 PDF"""
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    _setup_chinese_font()
    suffix = "" if mode == "diff" else f"_{mode}"
    pdf_path = os.path.join(output_dir, f"all_charts{suffix}.pdf")
    total = len(results)
    with PdfPages(pdf_path) as pdf:
        for i, item in enumerate(results):
            fig, ax = plt.subplots(figsize=(11, 8.5))
            draw_chart(ax, item, mode=mode)
            fig.tight_layout()
            pdf.savefig(fig, bbox_inches="tight")
            plt.close(fig)
            if progress_callback:
                progress_callback(i + 1, total)
    return pdf_path


# ============================================================================
#  导出：HTML 报告
# ============================================================================
def export_html(results, meta, output_path):
    """生成交互式 HTML 报告（内嵌 Chart.js CDN）"""
    # 准备 JSON 数据
    chart_data = {}
    table_rows = []
    for idx, item in enumerate(results):
        s = item["stats"]
        valid = [p for p in item["per_chip"] if p["abs_diff"] is not None]
        chart_data[idx] = {
            "name": item["name"],
            "unit": item["unit"],
            "ll": item["ll"],
            "ul": item["ul"],
            "spec_window": item["spec_window"],
            "points": [[p["part_id"], p["abs_diff"], p["mts_val"], p["sts_val"],
                        p["rel_diff_spec"], p["direction"]] for p in valid],
        }
        table_rows.append({
            "idx": idx,
            "name": item["name"],
            "unit": item["unit"],
            "level": item["level"],
            "diff_type": s["diff_type"],
            "mean_diff": s["mean_diff"],
            "mean_rel": s["mean_rel_spec"],
            "max_rel": s["max_rel_spec"],
            "positive": s["positive"],
            "negative": s["negative"],
            "zero": s["zero"],
            "consistency": s["consistency"],
            "limit_same": item["limit_same"],
        })

    # 差异类型分布
    type_counts = defaultdict(int)
    level_counts = defaultdict(int)
    for r in results:
        type_counts[r["stats"]["diff_type"]] += 1
        level_counts[r["level"]] += 1

    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>芯片测试系统逐颗对比分析报告</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: 'Segoe UI', 'Microsoft YaHei', sans-serif; background: #f5f5f5; color: #333; }}
.header {{ background: linear-gradient(135deg, #1a237e, #283593); color: white; padding: 20px 30px; }}
.header h1 {{ font-size: 22px; margin-bottom: 5px; }}
.header .meta {{ font-size: 13px; opacity: 0.85; }}
.container {{ max-width: 1400px; margin: 0 auto; padding: 20px; }}
.summary {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 15px; margin-bottom: 20px; }}
.card {{ background: white; border-radius: 8px; padding: 15px 20px; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
.card h3 {{ font-size: 13px; color: #666; margin-bottom: 8px; }}
.card .value {{ font-size: 24px; font-weight: bold; color: #1a237e; }}
.card .sub {{ font-size: 12px; color: #999; margin-top: 3px; }}
.dist-row {{ display: flex; align-items: center; gap: 10px; margin: 4px 0; }}
.dist-label {{ width: 120px; font-size: 13px; }}
.dist-bar {{ flex: 1; height: 20px; background: #e0e0e0; border-radius: 10px; overflow: hidden; }}
.dist-fill {{ height: 100%; border-radius: 10px; transition: width 0.5s; }}
.dist-count {{ width: 60px; text-align: right; font-size: 13px; font-weight: bold; }}
.toolbar {{ background: white; border-radius: 8px; padding: 12px 20px; margin-bottom: 15px; display: flex; gap: 15px; align-items: center; box-shadow: 0 1px 3px rgba(0,0,0,0.1); }}
.toolbar input, .toolbar select {{ padding: 6px 12px; border: 1px solid #ddd; border-radius: 4px; font-size: 13px; }}
.toolbar input {{ flex: 1; }}
table {{ width: 100%; border-collapse: collapse; background: white; border-radius: 8px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.1); font-size: 13px; }}
thead {{ background: #1a237e; color: white; }}
th {{ padding: 10px 8px; text-align: left; cursor: pointer; white-space: nowrap; }}
td {{ padding: 8px; border-bottom: 1px solid #eee; }}
tr:hover {{ background: #f0f4ff; }}
.level-badge {{ display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 11px; font-weight: bold; white-space: nowrap; }}
.lv-极小 {{ background: #c8e6c9; color: #1b5e20; }}
.lv-小 {{ background: #dcedc8; color: #33691e; }}
.lv-中 {{ background: #fff9c4; color: #f57f17; }}
.lv-大 {{ background: #ffccbc; color: #bf360c; }}
.lv-极大 {{ background: #ffcdd2; color: #b71c1c; }}
.lv-NA {{ background: #e0e0e0; color: #666; }}
.type-badge {{ display: inline-block; padding: 2px 8px; border-radius: 10px; font-size: 11px; }}
.ty-系统性偏移 {{ background: #e3f2fd; color: #0d47a1; }}
.ty-随机波动 {{ background: #fce4ec; color: #880e4f; }}
.ty-高度一致 {{ background: #e8f5e9; color: #1b5e20; }}
.ty-部分一致 {{ background: #fff3e0; color: #e65100; }}
.expand-row {{ display: none; }}
.expand-row.active {{ display: table-row; }}
.chart-container {{ padding: 15px; background: #fafafa; }}
canvas {{ max-height: 400px; }}
.footer {{ text-align: center; padding: 20px; color: #999; font-size: 12px; }}
</style>
</head>
<body>
<div class="header">
  <h1>芯片测试系统逐颗对比分析报告</h1>
  <div class="meta">
    MTS: {meta['mts_system']} ({meta['mts_chip_count']}颗) |
    STS: {meta['sts_system']} ({meta['sts_chip_count']}颗) |
    共有芯片: {meta['common_chip_count']}颗 |
    共有测试项: {meta['common_item_count']}项 |
    MTS独有: {meta['mts_only_count']}项 | STS独有: {meta['sts_only_count']}项
  </div>
</div>
<div class="container">
  <div class="summary">
    <div class="card"><h3>共有测试项</h3><div class="value">{meta['common_item_count']}</div><div class="sub">逐颗逐项对比</div></div>
    <div class="card"><h3>共有芯片</h3><div class="value">{meta['common_chip_count']}</div><div class="sub">按 PART_ID 配对</div></div>
    <div class="card"><h3>系统性偏移</h3><div class="value" style="color:#0d47a1">{type_counts.get('系统性偏移',0)}</div><div class="sub">方向一致率≥90%</div></div>
    <div class="card"><h3>高度一致</h3><div class="value" style="color:#1b5e20">{type_counts.get('高度一致',0)}</div><div class="sub">相对spec<1%</div></div>
    <div class="card"><h3>随机波动</h3><div class="value" style="color:#880e4f">{type_counts.get('随机波动',0)}</div><div class="sub">方向不一致</div></div>
  </div>
  <div class="card" style="margin-bottom:20px">
    <h3 style="margin-bottom:10px">差异程度分布</h3>
"""
    # 分布条
    level_colors = {"极小(<1%)": "#66BB6A", "小(1-5%)": "#9CCC65", "中(5-20%)": "#FFEE58",
                    "大(20-100%)": "#FF7043", "极大(>100%)": "#EF5350", "N/A": "#BDBDBD"}
    total_items = len(results)
    for lv in ["极小(<1%)", "小(1-5%)", "中(5-20%)", "大(20-100%)", "极大(>100%)", "N/A"]:
        cnt = level_counts.get(lv, 0)
        pct = cnt / total_items * 100 if total_items else 0
        color = level_colors.get(lv, "#999")
        html += f"""    <div class="dist-row">
      <span class="dist-label">{lv}</span>
      <div class="dist-bar"><div class="dist-fill" style="width:{pct:.1f}%;background:{color}"></div></div>
      <span class="dist-count">{cnt} 项</span>
    </div>
"""
    html += """  </div>
  <div class="toolbar">
    <input type="text" id="search" placeholder="搜索测试项名称..." oninput="filterTable()">
    <select id="filterLevel" onchange="filterTable()">
      <option value="">全部差异程度</option>
      <option value="极小(<1%)">极小(<1%)</option>
      <option value="小(1-5%)">小(1-5%)</option>
      <option value="中(5-20%)">中(5-20%)</option>
      <option value="大(20-100%)">大(20-100%)</option>
      <option value="极大(>100%)">极大(>100%)</option>
    </select>
    <select id="filterType" onchange="filterTable()">
      <option value="">全部类型</option>
      <option value="系统性偏移">系统性偏移</option>
      <option value="随机波动">随机波动</option>
      <option value="高度一致">高度一致</option>
      <option value="部分一致">部分一致</option>
    </select>
    <span id="rowCount" style="font-size:13px;color:#999"></span>
  </div>
  <table id="dataTable">
    <thead>
      <tr>
        <th>#</th>
        <th>测试项名称</th>
        <th>单位</th>
        <th>差异程度</th>
        <th>差异类型</th>
        <th>均值差</th>
        <th>均值相对spec(%)</th>
        <th>最大绝对相对(%)</th>
        <th>正/负/零</th>
        <th>一致率(%)</th>
        <th>限值同</th>
      </tr>
    </thead>
    <tbody id="tableBody">
"""
    for r in table_rows:
        lv_class = r["level"].split("(")[0].rstrip("极小大中NA") or "NA"
        if "极小" in r["level"]: lv_class = "极小"
        elif "小" in r["level"]: lv_class = "小"
        elif "中" in r["level"]: lv_class = "中"
        elif "大" in r["level"] and "极" not in r["level"]: lv_class = "大"
        elif "极大" in r["level"]: lv_class = "极大"
        else: lv_class = "NA"
        
        ty_class = r["diff_type"]
        
        mean_diff_str = f"{r['mean_diff']:.6g}" if r["mean_diff"] is not None else "N/A"
        mean_rel_str = f"{r['mean_rel']:.2f}" if r["mean_rel"] is not None else "N/A"
        max_rel_str = f"{r['max_rel']:.2f}" if r["max_rel"] is not None else "N/A"
        limit_str = "✓" if r["limit_same"] else "✗"
        
        html += f"""      <tr class="data-row" data-idx="{r['idx']}" data-name="{r['name'].lower()}" data-level="{r['level']}" data-type="{r['diff_type']}" onclick="toggleChart({r['idx']}, this)" style="cursor:pointer">
        <td>{r['idx']+1}</td>
        <td style="font-family:monospace;font-size:12px">{r['name']}</td>
        <td>{r['unit']}</td>
        <td><span class="level-badge lv-{lv_class}">{r['level']}</span></td>
        <td><span class="type-badge ty-{ty_class}">{r['diff_type']}</span></td>
        <td style="font-family:monospace">{mean_diff_str}</td>
        <td style="font-family:monospace">{mean_rel_str}</td>
        <td style="font-family:monospace">{max_rel_str}</td>
        <td>{r['positive']}/{r['negative']}/{r['zero']}</td>
        <td>{r['consistency']:.1f}</td>
        <td style="text-align:center">{limit_str}</td>
      </tr>
      <tr class="expand-row" id="expand-{r['idx']}">
        <td colspan="11"><div class="chart-container"><canvas id="canvas-{r['idx']}"></canvas></div></td>
      </tr>
"""
    html += f"""    </tbody>
  </table>
  <div class="footer">由芯片测试系统逐颗对比分析工具生成 | 共 {total_items} 项 × {meta['common_chip_count']} 颗</div>
</div>
<script>
const chartData = {json.dumps(chart_data, ensure_ascii=False, default=str)};
const charts = {{}};

function toggleChart(idx, rowEl) {{
  const expandRow = document.getElementById('expand-' + idx);
  if (expandRow.classList.contains('active')) {{
    expandRow.classList.remove('active');
    if (charts[idx]) {{ charts[idx].destroy(); charts[idx] = null; }}
    return;
  }}
  expandRow.classList.add('active');
  const data = chartData[idx];
  if (!data || !data.points.length) return;
  
  const pids = data.points.map(p => p[0]);
  const diffs = data.points.map(p => p[1]);
  const colors = diffs.map(d => Math.abs(d) < 1e-12 ? '#95A5A6' : (d > 0 ? '#E74C3C' : '#27AE60'));
  
  // auto scale Y
  let vmin = Math.min(...diffs), vmax = Math.max(...diffs);
  let range = vmax - vmin;
  let half = range < 1e-15 ? Math.max(Math.abs(vmin)*0.2, 1e-6) : range * 0.15;
  let yMin = vmin - half, yMax = vmax + half;
  
  const ctx = document.getElementById('canvas-' + idx).getContext('2d');
  charts[idx] = new Chart(ctx, {{
    type: 'scatter',
    data: {{
      datasets: [{{
        data: pids.map((p,i) => ({{x: p, y: diffs[i]}})),
        backgroundColor: colors,
        borderColor: colors,
        pointRadius: 5,
        pointHoverRadius: 8,
      }}]
    }},
    options: {{
      responsive: true,
      plugins: {{
        title: {{ display: true, text: data.name, font: {{size: 14, weight: 'bold'}} }},
        subtitle: {{ display: true, text: '最大绝对差值: ' + Math.max(...diffs.map(d => Math.abs(d))).toExponential(4) + (data.unit ? ' ' + data.unit : ''), font: {{size: 11, weight: 'bold'}}, color: '#E65100', padding: {{bottom: 10}} }},
        tooltip: {{
          callbacks: {{
            label: function(ctx) {{
              const p = data.points[ctx.dataIndex];
              let u = data.unit ? ' ' + data.unit : '';
              return [
                'DUT#' + p[0],
                'MTS: ' + p[2] + u,
                'STS: ' + p[3] + u,
                '差值: ' + p[1] + u,
                p[4] !== null ? '相对spec: ' + p[4].toFixed(2) + '%' : '',
              ];
            }}
          }}
        }},
        legend: {{ display: false }}
      }},
      scales: {{
        x: {{ title: {{ display: true, text: 'DUT 编号' }} }},
        y: {{
          title: {{ display: true, text: '差值 (MTS-STS)' + (data.unit ? ' [' + data.unit + ']' : '') }},
          min: yMin, max: yMax,
        }}
      }}
    }}
  }});
}}

function filterTable() {{
  const search = document.getElementById('search').value.toLowerCase();
  const fLevel = document.getElementById('filterLevel').value;
  const fType = document.getElementById('filterType').value;
  let visible = 0;
  document.querySelectorAll('.data-row').forEach(row => {{
    const name = row.dataset.name;
    const level = row.dataset.level;
    const type = row.dataset.type;
    const matchSearch = !search || name.includes(search);
    const matchLevel = !fLevel || level === fLevel;
    const matchType = !fType || type === fType;
    if (matchSearch && matchLevel && matchType) {{
      row.style.display = '';
      visible++;
    }} else {{
      row.style.display = 'none';
      // close expanded chart
      const idx = row.dataset.idx;
      const expand = document.getElementById('expand-' + idx);
      if (expand.classList.contains('active')) {{
        expand.classList.remove('active');
        if (charts[idx]) {{ charts[idx].destroy(); charts[idx] = null; }}
      }}
    }}
  }});
  document.getElementById('rowCount').textContent = visible + ' 项';
}}
filterTable();
</script>
</body>
</html>"""

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html)
    return output_path


# ============================================================================
#  GUI 应用 (Tkinter)
# ============================================================================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("芯片测试系统逐颗对比分析工具")
        self.geometry("1280x820")
        
        # 数据
        self.mts_data = None
        self.sts_data = None
        self.results = None
        self.meta = None
        self.filtered_items = []  # 当前列表显示的 items
        self.current_chart_item = None
        
        # matplotlib
        import matplotlib
        matplotlib.use("TkAgg")
        import matplotlib.pyplot as plt
        from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        self.plt = plt
        self.FigureCanvasTkAgg = FigureCanvasTkAgg
        _setup_chinese_font()
        
        self._build_ui()
    
    def _build_ui(self):
        # ---- 文件选择区 ----
        file_frame = ttk.LabelFrame(self, text="数据文件选择")
        file_frame.grid(row=0, column=0, sticky="ew", padx=10, pady=5)
        
        ttk.Label(file_frame, text="MTS数据:").grid(row=0, column=0, padx=5, pady=3, sticky="w")
        self.mts_entry = ttk.Entry(file_frame, width=70)
        self.mts_entry.grid(row=0, column=1, padx=5, pady=3)
        ttk.Button(file_frame, text="选择...", command=self._select_mts).grid(row=0, column=2, padx=5)
        
        ttk.Label(file_frame, text="STS数据:").grid(row=1, column=0, padx=5, pady=3, sticky="w")
        self.sts_entry = ttk.Entry(file_frame, width=70)
        self.sts_entry.grid(row=1, column=1, padx=5, pady=3)
        ttk.Button(file_frame, text="选择...", command=self._select_sts).grid(row=1, column=2, padx=5)
        
        ttk.Label(file_frame, text="输出目录:").grid(row=2, column=0, padx=5, pady=3, sticky="w")
        self.outdir_entry = ttk.Entry(file_frame, width=70)
        self.outdir_entry.grid(row=2, column=1, padx=5, pady=3)
        ttk.Button(file_frame, text="选择...", command=self._select_outdir).grid(row=2, column=2, padx=5)
        self.outdir_entry.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "output"))
        
        self.analyze_btn = ttk.Button(file_frame, text="▶ 开始分析", command=self._on_analyze)
        self.analyze_btn.grid(row=2, column=3, padx=15)
        
        self.progress = ttk.Progressbar(file_frame, mode="determinate", length=500)
        self.progress.grid(row=3, column=0, columnspan=4, padx=5, pady=5, sticky="ew")
        self.status_label = ttk.Label(file_frame, text="请选择两份 CSV 数据文件后点击「开始分析」")
        self.status_label.grid(row=4, column=0, columnspan=4, padx=5)
        
        # ---- 主区域 ----
        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.grid(row=1, column=0, sticky="nsew", padx=10, pady=5)
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)
        
        # 左：测试项列表
        left = ttk.Frame(paned)
        paned.add(left, weight=1)
        
        ttk.Label(left, text="测试项列表", font=("", 10, "bold")).pack(pady=(5,2))
        
        # 搜索
        sf = ttk.Frame(left)
        sf.pack(fill="x", padx=3)
        ttk.Label(sf, text="搜索:").pack(side="left")
        self.search_var = tk.StringVar()
        self.search_var.trace("w", lambda *_: self._filter_list())
        ttk.Entry(sf, textvariable=self.search_var).pack(side="left", fill="x", expand=True, padx=3)
        
        # 筛选
        ff = ttk.Frame(left)
        ff.pack(fill="x", padx=3, pady=2)
        ttk.Label(ff, text="筛选:").pack(side="left")
        self.filter_var = tk.StringVar(value="全部")
        ttk.Combobox(ff, textvariable=self.filter_var, width=14, state="readonly",
                      values=["全部", "极小(<1%)", "小(1-5%)", "中(5-20%)", "大(20-100%)", "极大(>100%)",
                              "系统性偏移", "随机波动", "高度一致", "部分一致"]).pack(side="left", padx=3)
        self.filter_var.trace("w", lambda *_: self._filter_list())

        # 相对spec% 筛选
        ff2 = ttk.Frame(left)
        ff2.pack(fill="x", padx=3, pady=2)
        ttk.Label(ff2, text="|相对spec%| >").pack(side="left")
        self.relspec_var = tk.StringVar(value="")
        ttk.Entry(ff2, textvariable=self.relspec_var, width=8).pack(side="left", padx=3)
        ttk.Label(ff2, text="%  (留空=不筛选)").pack(side="left")
        ttk.Button(ff2, text="应用", command=self._filter_list).pack(side="left", padx=5)
        
        # Listbox
        lf = ttk.Frame(left)
        lf.pack(fill="both", expand=True, padx=3)
        sb = ttk.Scrollbar(lf)
        sb.pack(side="right", fill="y")
        self.item_listbox = tk.Listbox(lf, yscrollcommand=sb.set, selectmode=tk.EXTENDED,
                                        font=("Consolas", 9), width=40)
        self.item_listbox.pack(side="left", fill="both", expand=True)
        sb.config(command=self.item_listbox.yview)
        self.item_listbox.bind("<<ListboxSelect>>", self._on_select_item)
        
        # 选择按钮
        bf = ttk.Frame(left)
        bf.pack(fill="x", padx=3, pady=3)
        ttk.Button(bf, text="全选", command=self._select_all).pack(side="left", padx=2)
        ttk.Button(bf, text="清选", command=self._clear_selection).pack(side="left", padx=2)
        ttk.Separator(bf, orient="vertical").pack(side="left", fill="y", padx=4)
        ttk.Label(bf, text="导出:").pack(side="left")
        ttk.Button(bf, text="选中项PNG", command=self._export_selected_png).pack(side="left", padx=2)
        ttk.Button(bf, text="全部PNG", command=self._export_all_png).pack(side="left", padx=2)
        ttk.Button(bf, text="PDF", command=self._export_pdf).pack(side="left", padx=2)
        ttk.Button(bf, text="CSV", command=self._export_csv).pack(side="left", padx=2)
        ttk.Button(bf, text="HTML", command=self._export_html).pack(side="left", padx=2)
        ttk.Button(bf, text="Excel", command=self._export_excel).pack(side="left", padx=2)
        ttk.Button(bf, text="汇总表", command=self._show_summary).pack(side="left", padx=2)
        
        # 右：图表 + 统计
        right = ttk.Frame(paned)
        paned.add(right, weight=3)

        # 顶部：图表模式 + 标红规则
        ctrl_bar = ttk.Frame(right)
        ctrl_bar.pack(fill="x", padx=5, pady=(5, 2))
        ttk.Label(ctrl_bar, text="图表模式:", font=("", 9, "bold")).pack(side="left", padx=(5, 5))
        self.chart_mode_var = tk.StringVar(value="diff")
        for label, val in [("差值图", "diff"), ("偏差%图", "pct"), ("双平台对比", "compare")]:
            ttk.Radiobutton(ctrl_bar, text=label, variable=self.chart_mode_var,
                            value=val, command=self._refresh_chart).pack(side="left", padx=3)
        ttk.Separator(ctrl_bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(ctrl_bar, text="标红规则:", font=("", 9, "bold")).pack(side="left", padx=(5, 5))
        self.red_rules = {
            "mean": tk.BooleanVar(value=True),      # 均值相对spec%
            "max_abs": tk.BooleanVar(value=False),  # 最大绝对相对spec%
        }
        ttk.Checkbutton(ctrl_bar, text="均值相对spec%",
                        variable=self.red_rules["mean"]).pack(side="left", padx=3)
        ttk.Checkbutton(ctrl_bar, text="最大绝对相对spec%",
                        variable=self.red_rules["max_abs"]).pack(side="left", padx=3)

        self.fig = self.plt.Figure(figsize=(8, 5), dpi=100)
        self.canvas_fig = self.FigureCanvasTkAgg(self.fig, master=right)
        self.canvas_fig.get_tk_widget().pack(fill="both", expand=True)

        stats_frame = ttk.LabelFrame(right, text="统计信息")
        stats_frame.pack(fill="x", padx=5, pady=5)
        self.stats_text = tk.Text(stats_frame, height=7, font=("Consolas", 9), wrap=tk.WORD)
        self.stats_text.pack(fill="x", padx=5, pady=5)
    
    # ---- 文件选择 ----
    def _select_mts(self):
        p = filedialog.askopenfilename(title="选择 MTS 数据文件",
                                        filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if p:
            self.mts_entry.delete(0, tk.END)
            self.mts_entry.insert(0, p)
    
    def _select_sts(self):
        p = filedialog.askopenfilename(title="选择 STS 数据文件",
                                        filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if p:
            self.sts_entry.delete(0, tk.END)
            self.sts_entry.insert(0, p)
    
    def _select_outdir(self):
        p = filedialog.askdirectory(title="选择输出目录")
        if p:
            self.outdir_entry.delete(0, tk.END)
            self.outdir_entry.insert(0, p)
    
    # ---- 分析 ----
    def _on_analyze(self):
        mts_path = self.mts_entry.get().strip()
        sts_path = self.sts_entry.get().strip()
        if not mts_path or not sts_path:
            messagebox.showwarning("提示", "请先选择两份数据文件")
            return
        if not os.path.isfile(mts_path) or not os.path.isfile(sts_path):
            messagebox.showerror("错误", "文件不存在，请检查路径")
            return
        
        self.analyze_btn.config(state="disabled")
        self.progress["value"] = 0
        self.status_label.config(text="正在解析 MTS 数据...")
        self.update()
        
        try:
            self.mts_data = parse_csv(mts_path)
            self.progress["value"] = 20
            self.status_label.config(text=f"MTS: {self.mts_data['system_name']}, {self.mts_data['chip_count']}颗, {len(self.mts_data['test_items'])}项")
            self.update()
            
            self.sts_data = parse_csv(sts_path)
            self.progress["value"] = 40
            self.status_label.config(text=f"STS: {self.sts_data['system_name']}, {self.sts_data['chip_count']}颗, {len(self.sts_data['test_items'])}项")
            self.update()
            
            self.status_label.config(text="正在计算逐颗逐项差异...")
            self.update()
            corr = compute_correlation(self.mts_data, self.sts_data)
            self.results = corr["results"]
            self.meta = corr["meta"]
            self.progress["value"] = 100
            
            n = self.meta["common_item_count"]
            chips = self.meta["common_chip_count"]
            self.status_label.config(text=f"分析完成: {n}项 × {chips}颗")
            
            # 填充列表
            self._populate_list()
            
        except Exception as e:
            messagebox.showerror("分析失败", str(e))
            self.status_label.config(text=f"分析失败: {e}")
        finally:
            self.analyze_btn.config(state="normal")
    
    def _populate_list(self):
        self.item_listbox.delete(0, tk.END)
        self.filtered_items = list(self.results)
        for i, item in enumerate(self.results):
            level = item["level"]
            icon = {"极小(<1%)": "🟢", "小(1-5%)": "🟢", "中(5-20%)": "🟡",
                    "大(20-100%)": "🟠", "极大(>100%)": "🔴", "N/A": "⚪"}.get(level, "⚪")
            self.item_listbox.insert(tk.END, f" {icon} {item['name']}")
        self.status_label.config(text=f"共 {len(self.results)} 项，点击列表项查看图表")
    
    def _filter_list(self):
        search = self.search_var.get().lower()
        filt = self.filter_var.get()
        # 相对spec% 筛选
        relspec_raw = self.relspec_var.get().strip()
        relspec_threshold = None
        if relspec_raw:
            try:
                relspec_threshold = abs(float(relspec_raw))
            except ValueError:
                relspec_threshold = None

        self.item_listbox.delete(0, tk.END)
        self.filtered_items = []
        for item in self.results:
            name_l = item["name"].lower()
            if search and search not in name_l:
                continue
            if filt and filt != "全部":
                if filt in ["极小(<1%)", "小(1-5%)", "中(5-20%)", "大(20-100%)", "极大(>100%)"]:
                    if item["level"] != filt:
                        continue
                else:
                    if item["stats"]["diff_type"] != filt:
                        continue
            # 相对spec% 筛选
            if relspec_threshold is not None:
                mrs = item["stats"]["mean_rel_spec"]
                if mrs is None or abs(mrs) <= relspec_threshold:
                    continue
            self.filtered_items.append(item)
            level = item["level"]
            icon = {"极小(<1%)": "🟢", "小(1-5%)": "🟢", "中(5-20%)": "🟡",
                    "大(20-100%)": "🟠", "极大(>100%)": "🔴", "N/A": "⚪"}.get(level, "⚪")
            self.item_listbox.insert(tk.END, f" {icon} {item['name']}")
        self.status_label.config(text=f"显示 {len(self.filtered_items)}/{len(self.results)} 项")
    
    # ---- 图表显示 ----
    def _select_all(self):
        self.item_listbox.select_set(0, tk.END)

    def _clear_selection(self):
        self.item_listbox.selection_clear(0, tk.END)

    def _on_select_item(self, event):
        sel = self.item_listbox.curselection()
        if not sel:
            return
        idx = sel[-1]  # 多选模式下取最后点击的项显示图表
        if idx >= len(self.filtered_items):
            return
        item = self.filtered_items[idx]
        self.current_chart_item = item
        self._redraw_chart()

    def _redraw_chart(self):
        """用当前图表模式重绘 current_chart_item"""
        if not getattr(self, "current_chart_item", None):
            return
        item = self.current_chart_item
        mode = self.chart_mode_var.get()
        ax = self.fig.clear()
        ax = self.fig.add_subplot(111)
        draw_chart(ax, item, self.meta, mode=mode)
        self.fig.tight_layout()
        self.canvas_fig.draw()
        self._render_stats_text(item)

    def _refresh_chart(self):
        """图表模式/标红规则切换时重绘"""
        self._redraw_chart()

    def _render_stats_text(self, item):
        """根据当前图表项目的实际数据生成 5 行核心统计文本（与图表 info box 一致）"""
        import statistics as _st
        per_chip = item["per_chip"]
        valid = [p for p in per_chip if p["abs_diff"] is not None]
        diffs = [p["abs_diff"] for p in valid]
        rels = [p["rel_diff_spec"] for p in valid if p["rel_diff_spec"] is not None]
        abs_diffs = [abs(d) for d in diffs]
        u = item.get("unit", "")
        unit_s = f" {u}" if u else ""
        ll, ul, sw = item.get("ll"), item.get("ul"), item.get("spec_window")
        lines = []
        lines.append(f"测试项: {item['name']}")
        lines.append(f"Spec: [{ll:.4g}, {ul:.4g}]  窗口: {sw:.4g}" if ll is not None else "Spec: N/A")
        if abs_diffs:
            lines.append(f"|差| max/min: {max(abs_diffs):.6g}{unit_s} / {min(abs_diffs):.6g}{unit_s}")
        if rels:
            lines.append(f"相对spec% max/min: {max(rels):.2f}% / {min(rels):.2f}%")
            lines.append(f"相对spec% 均值/标准差: {_st.mean(rels):.2f}% / {(_st.stdev(rels) if len(rels)>1 else 0):.2f}%")
        if diffs:
            lines.append(f"差值 均值/标准差: {_st.mean(diffs):.6g}{unit_s} / {(_st.stdev(diffs) if len(diffs)>1 else 0):.6g}{unit_s}")
        s = item["stats"]
        lines.append(f"类型: {s['diff_type']} | 一致率: {s['consistency']:.1f}% ({s['positive']}正/{s['negative']}负/{s['zero']}零)")
        self.stats_text.delete("1.0", tk.END)
        self.stats_text.insert("1.0", "\n".join(lines))
    
    # ---- 导出 ----
    def _get_outdir(self):
        d = self.outdir_entry.get().strip()
        if not d:
            d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "output")
        os.makedirs(d, exist_ok=True)
        return d
    
    def _export_selected_png(self):
        sel = self.item_listbox.curselection()
        if not sel:
            messagebox.showwarning("提示", "请先在列表中选择测试项（按住 Ctrl/Shift 可多选）")
            return
        outdir = self._get_outdir()
        mode = self.chart_mode_var.get()
        suffix = "" if mode == "diff" else f"_{mode}"
        charts_dir = os.path.join(outdir, f"charts{suffix}")
        os.makedirs(charts_dir, exist_ok=True)

        items_to_export = []
        for idx in sel:
            if idx < len(self.filtered_items):
                items_to_export.append(self.filtered_items[idx])

        if not items_to_export:
            return

        if len(items_to_export) == 1:
            item = items_to_export[0]
            safe = item["name"].replace("/", "_").replace("\\", "_").replace(":", "_")
            path = os.path.join(charts_dir, f"{safe}.png")
            export_png(item, path, mode=mode)
            messagebox.showinfo("成功", f"图表已导出:\n{path}")
        else:
            self._run_with_progress(
                f"正在导出 {len(items_to_export)} 张 PNG ({mode})...",
                lambda pc: self._batch_export_png(items_to_export, charts_dir, pc, mode=mode))

    def _batch_export_png(self, items, charts_dir, progress_callback, mode="diff"):
        total = len(items)
        paths = []
        for i, item in enumerate(items):
            safe = item["name"].replace("/", "_").replace("\\", "_").replace(":", "_")
            path = os.path.join(charts_dir, f"{safe}.png")
            export_png(item, path, mode=mode)
            paths.append(path)
            if progress_callback:
                progress_callback(i + 1, total)
        self.after(0, lambda: messagebox.showinfo("成功", f"已导出 {len(paths)} 张图表到:\n{charts_dir}"))
    
    def _export_all_png(self):
        if not self.results:
            messagebox.showwarning("提示", "请先分析数据")
            return
        outdir = self._get_outdir()
        mode = self.chart_mode_var.get()
        self._run_with_progress(f"正在导出全部 PNG ({mode})...",
            lambda pc: export_all_png(self.results, outdir, progress_callback=pc, mode=mode))
        suffix = "" if mode == "diff" else f"_{mode}"
        charts_dir = os.path.join(outdir, f"charts{suffix}")
        messagebox.showinfo("成功", f"全部图表已导出到:\n{charts_dir}")

    def _export_pdf(self):
        if not self.results:
            messagebox.showwarning("提示", "请先分析数据")
            return
        outdir = self._get_outdir()
        mode = self.chart_mode_var.get()
        self._run_with_progress(f"正在导出 PDF ({mode})...",
            lambda pc: export_pdf(self.results, outdir, progress_callback=pc, mode=mode))
        suffix = "" if mode == "diff" else f"_{mode}"
        path = os.path.join(outdir, f"all_charts{suffix}.pdf")
        messagebox.showinfo("成功", f"PDF 已导出:\n{path}")
    
    def _export_csv(self):
        if not self.results:
            messagebox.showwarning("提示", "请先分析数据")
            return
        outdir = self._get_outdir()
        detail, summary = export_csv(self.results, self.meta, outdir)
        messagebox.showinfo("成功", f"CSV 已导出:\n{detail}\n{summary}")
    
    def _export_html(self):
        if not self.results:
            messagebox.showwarning("提示", "请先分析数据")
            return
        outdir = self._get_outdir()
        path = os.path.join(outdir, "correlation_report.html")
        export_html(self.results, self.meta, path)
        # 尝试自动打开
        try:
            os.startfile(path)
        except:
            pass
        messagebox.showinfo("成功", f"HTML 报告已导出:\n{path}")

    def _get_relspec_threshold(self):
        """从输入框读取相对spec%阈值，返回 float 或 None"""
        raw = self.relspec_var.get().strip()
        if not raw:
            return None
        try:
            return abs(float(raw))
        except ValueError:
            return None

    def _export_excel(self):
        if not self.results:
            messagebox.showwarning("提示", "请先分析数据")
            return
        outdir = self._get_outdir()
        path = os.path.join(outdir, "summary.xlsx")
        threshold = self._get_relspec_threshold()
        rules = [k for k, v in self.red_rules.items() if v.get()]
        try:
            export_excel_summary(self.results, self.meta, path,
                                 rel_spec_threshold=threshold, red_rules=rules)
            if threshold and rules:
                names = {"mean": "均值", "max_abs": "最大绝对"}
                tag = " 标红规则: " + "+".join(names[r] for r in rules) + f"相对spec% > {threshold}%"
            else:
                tag = " (未启用标红)"
            messagebox.showinfo("成功", f"Excel 汇总表已导出:\n{path}\n{tag}")
        except Exception as e:
            messagebox.showerror("导出失败", str(e))

    def _show_summary(self):
        if not self.results:
            messagebox.showwarning("提示", "请先分析数据")
            return

        win = tk.Toplevel(self)
        win.title("汇总表 — 所有测试项统计")
        win.geometry("1500x720")

        # 顶部工具栏
        toolbar = ttk.Frame(win)
        toolbar.pack(fill="x", padx=5, pady=3)
        ttk.Label(toolbar, text="标红规则:").pack(side="left")
        rule_mean_var = tk.BooleanVar(value=bool(self.red_rules.get("mean").get()) if hasattr(self, "red_rules") else True)
        rule_maxabs_var = tk.BooleanVar(value=bool(self.red_rules.get("max_abs").get()) if hasattr(self, "red_rules") else False)
        ttk.Checkbutton(toolbar, text="均值相对spec%",
                        variable=rule_mean_var).pack(side="left", padx=2)
        ttk.Checkbutton(toolbar, text="最大绝对相对spec%（任一芯片超限）",
                        variable=rule_maxabs_var).pack(side="left", padx=2)
        ttk.Separator(toolbar, orient="vertical").pack(side="left", fill="y", padx=4)
        ttk.Label(toolbar, text="|相对spec%| >").pack(side="left")
        thresh_var = tk.StringVar(value=str(self._get_relspec_threshold() or ""))
        ttk.Entry(toolbar, textvariable=thresh_var, width=8).pack(side="left", padx=3)
        ttk.Label(toolbar, text="%  的行标红（多选取并集）").pack(side="left")

        def do_export():
            p = filedialog.asksaveasfilename(
                title="保存 Excel", defaultextension=".xlsx",
                filetypes=[("Excel files", "*.xlsx")],
                initialdir=self._get_outdir(),
                initialfile="summary.xlsx")
            if p:
                try:
                    t = None
                    try:
                        t = abs(float(thresh_var.get()))
                    except (ValueError, TypeError):
                        pass
                    rules = []
                    if rule_mean_var.get():
                        rules.append("mean")
                    if rule_maxabs_var.get():
                        rules.append("max_abs")
                    export_excel_summary(self.results, self.meta, p,
                                         rel_spec_threshold=t, red_rules=rules)
                    messagebox.showinfo("成功", f"已导出:\n{p}", parent=win)
                except Exception as e:
                    messagebox.showerror("失败", str(e), parent=win)

        ttk.Button(toolbar, text="导出Excel", command=do_export).pack(side="right", padx=5)

        # Treeview（均值/最大绝对/最大/最小相对spec%列）
        cols = ("name", "unit", "ll", "ul", "sw", "cnt",
                "mean_diff", "max_abs", "std",
                "mean_rel", "max_abs_rel", "max_rel", "min_rel",
                "pos", "neg", "zero", "cons", "type", "level")
        headers_disp = ("测试项", "单位", "LL", "UL", "Spec窗口",
                        "芯片数", "均值差", "最大绝对差", "差标准差",
                        "均值相对spec%", "最大绝对相对spec%", "最大相对spec%", "最小相对spec%",
                        "正", "负", "零", "一致率%", "类型", "程度")

        tree_frame = ttk.Frame(win)
        tree_frame.pack(fill="both", expand=True, padx=5, pady=3)

        tree = ttk.Treeview(tree_frame, columns=cols, show="headings", height=25)
        for c, h in zip(cols, headers_disp):
            tree.heading(c, text=h, command=lambda _c=c: self._sort_treeview(tree, _c, False))
            if c == "name":
                tree.column(c, width=180, minwidth=80)
            elif c in ("mean_diff", "max_abs", "std"):
                tree.column(c, width=110, minwidth=60)
            else:
                tree.column(c, width=78, minwidth=50)

        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        tree.pack(side="left", fill="both", expand=True)
        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")

        # 标红 tag
        tree.tag_configure("red", background="#FFC7CE", foreground="#9C0006")
        tree.tag_configure("yellow", background="#FFF2CC", foreground="#7F6000")

        # 填充数据
        def populate():
            tree.delete(*tree.get_children())
            try:
                t = abs(float(thresh_var.get()))
            except (ValueError, TypeError):
                t = None
            rules = []
            if rule_mean_var.get():
                rules.append("mean")
            if rule_maxabs_var.get():
                rules.append("max_abs")

            for item in self.results:
                s = item["stats"]
                diffs = [p["abs_diff"] for p in item["per_chip"] if p["abs_diff"] is not None]
                rels = [p["rel_diff_spec"] for p in item["per_chip"]
                        if p["rel_diff_spec"] is not None]
                max_abs = max(abs(d) for d in diffs) if diffs else None
                max_abs_rel = s["max_rel_spec"]  # 已是非负的 max(abs(rels))
                max_rel = max(rels) if rels else None
                min_rel = min(rels) if rels else None

                def fmt(v, p=4):
                    if v is None:
                        return "N/A"
                    if isinstance(v, float):
                        return f"{v:.{p}g}"
                    return str(v)

                vals = (
                    item["name"], item["unit"],
                    fmt(item["ll"]), fmt(item["ul"]), fmt(item["spec_window"]),
                    len(diffs),
                    fmt(s["mean_diff"]), fmt(max_abs), fmt(s["std_diff"]),
                    fmt(s["mean_rel_spec"], 2), fmt(max_abs_rel, 2), fmt(max_rel, 2), fmt(min_rel, 2),
                    s["positive"], s["negative"], s["zero"],
                    fmt(s["consistency"], 1), s["diff_type"], item["level"],
                )

                tags = ()
                if t:
                    for r2 in rules:
                        if r2 == "max_abs" and max_abs_rel is not None and max_abs_rel > t:
                            tags = ("red",)
                            break
                        elif r2 == "mean" and s["mean_rel_spec"] is not None and abs(s["mean_rel_spec"]) > t:
                            tags = ("red",)
                            break
                    if not tags and t > 0:
                        for r2 in rules:
                            if r2 == "max_abs" and max_abs_rel is not None and max_abs_rel > t * 0.5:
                                tags = ("yellow",)
                                break
                            elif r2 == "mean" and s["mean_rel_spec"] is not None and abs(s["mean_rel_spec"]) > t * 0.5:
                                tags = ("yellow",)
                                break

                tree.insert("", tk.END, values=vals, tags=tags)

            # 状态栏
            names = {"mean": "均值", "max_abs": "最大绝对"}
            rule_label = "+".join(names[r2] for r2 in rules) if rules else "无"
            cnt_label.config(text=f"共 {len(self.results)} 项"
                                   + (f"  |  标红 = ({rule_label})相对spec% > {t}%" if t else "  |  未启用标红"))

        # 刷新按钮
        ttk.Button(toolbar, text="刷新", command=populate).pack(side="right", padx=5)

        # 绑定刷新事件：改动规则 / 阈值后自动刷新
        rule_mean_var.trace_add("write", lambda *_: populate())
        rule_maxabs_var.trace_add("write", lambda *_: populate())
        thresh_var.trace_add("write", lambda *_: populate())

        # 底部状态
        cnt_label = ttk.Label(win, text="")
        cnt_label.pack(pady=2)

        # 双击查看图表（用当前模式）
        def on_dblclick(event):
            sel = tree.selection()
            if not sel:
                return
            vals = tree.item(sel[0], "values")
            name = vals[0]
            for item in self.results:
                if item["name"] == name:
                    self.current_chart_item = item
                    self._redraw_chart()
                    win.destroy()
                    break

        tree.bind("<Double-1>", on_dblclick)

        populate()

    def _sort_treeview(self, tree, col, descending):
        """Treeview 点击列头排序"""
        data = [(tree.set(child, col), child) for child in tree.get_children("")]
        try:
            data.sort(key=lambda x: float(x[0]) if x[0] not in ("N/A", "", None) else 0,
                      reverse=descending)
        except ValueError:
            data.sort(reverse=descending)
        for i, (val, child) in enumerate(data):
            tree.move(child, "", i)
        tree.heading(col, command=lambda: self._sort_treeview(tree, col, not descending))
    
    def _run_with_progress(self, label, func):
        """在后台线程运行耗时操作，同时更新进度条"""
        import threading
        
        def pc(done, total):
            self.progress["value"] = done / total * 100
            self.status_label.config(text=f"{label} {done}/{total}")
            self.update_idletasks()
        
        def worker():
            try:
                func(pc)
                self.progress["value"] = 100
                self.status_label.config(text="导出完成")
            except Exception as e:
                self.status_label.config(text=f"导出失败: {e}")
                messagebox.showerror("导出失败", str(e))
        
        t = threading.Thread(target=worker, daemon=True)
        t.start()
        self.after(100, lambda: self._check_thread(t))
    
    def _check_thread(self, t):
        if t.is_alive():
            self.after(100, lambda: self._check_thread(t))


# ============================================================================
#  命令行模式
# ============================================================================
def cli_main(args):
    print(f"[1/5] 解析 MTS 数据: {args.mts}")
    mts_data = parse_csv(args.mts)
    print(f"      {mts_data['system_name']}, {mts_data['chip_count']}颗, {len(mts_data['test_items'])}项")

    print(f"[2/5] 解析 STS 数据: {args.sts}")
    sts_data = parse_csv(args.sts)
    print(f"      {sts_data['system_name']}, {sts_data['chip_count']}颗, {len(sts_data['test_items'])}项")

    print("[3/5] 计算逐颗逐项差异...")
    corr = compute_correlation(mts_data, sts_data)
    results = corr["results"]
    meta = corr["meta"]
    print(f"      共有: {meta['common_item_count']}项 × {meta['common_chip_count']}颗")

    outdir = args.outdir or os.path.join(os.path.dirname(os.path.abspath(args.mts)), "output")
    os.makedirs(outdir, exist_ok=True)

    print(f"[4/5] 导出 CSV + HTML + Excel 到: {outdir}")
    detail, summary = export_csv(results, meta, outdir)
    html_path = os.path.join(outdir, "correlation_report.html")
    export_html(results, meta, html_path)
    excel_path = os.path.join(outdir, "summary.xlsx")
    rules = list(args.red_rules) if args.red_rules else ["mean"]
    export_excel_summary(results, meta, excel_path,
                         rel_spec_threshold=args.rel_spec_threshold, red_rules=rules)
    if args.rel_spec_threshold and rules:
        names = {"mean": "均值", "max_abs": "最大绝对"}
        rule_label = "+".join(names[r] for r in rules)
        thresh_tag = f" (标红阈值: ({rule_label})相对spec% > {args.rel_spec_threshold}%)"
    else:
        thresh_tag = ""

    if args.png:
        print(f"[5/5] 导出全部 PNG 图表 (模式: {args.chart_mode})...")
        suffix = "" if args.chart_mode == "diff" else f"_{args.chart_mode}"
        charts_dir = os.path.join(outdir, f"charts{suffix}")
        export_all_png(results, outdir,
                       progress_callback=lambda d, t: print(f"\r      {d}/{t}", end="", flush=True),
                       mode=args.chart_mode)
        print()
    elif args.pdf:
        print(f"[5/5] 导出 PDF (模式: {args.chart_mode})...")
        suffix = "" if args.chart_mode == "diff" else f"_{args.chart_mode}"
        pdf_path = os.path.join(outdir, f"all_charts{suffix}.pdf")
        export_pdf(results, outdir,
                   progress_callback=lambda d, t: print(f"\r      {d}/{t}", end="", flush=True),
                   mode=args.chart_mode)
        print()
    else:
        print("[5/5] 跳过图表导出（使用 --png 或 --pdf 启用）")

    # 打印摘要
    print("\n" + "=" * 60)
    print("分析摘要")
    print("=" * 60)
    print(f"MTS: {meta['mts_system']} ({meta['mts_chip_count']}颗)")
    print(f"STS: {meta['sts_system']} ({meta['sts_chip_count']}颗)")
    print(f"共有芯片: {meta['common_chip_count']}颗")
    print(f"共有测试项: {meta['common_item_count']}项")
    print(f"MTS独有: {meta['mts_only_count']}项, STS独有: {meta['sts_only_count']}项")

    from collections import Counter
    type_dist = Counter(r["stats"]["diff_type"] for r in results)
    level_dist = Counter(r["level"] for r in results)
    print(f"\n差异类型: {dict(type_dist)}")
    print(f"差异程度: {dict(level_dist)}")
    print(f"\n输出文件:")
    print(f"  明细CSV: {detail}")
    print(f"  汇总CSV: {summary}")
    print(f"  HTML报告: {html_path}")
    print(f"  Excel汇总: {excel_path}{thresh_tag}")
    if args.png:
        print(f"  PNG图表 ({args.chart_mode}): {charts_dir}/")
    if args.pdf:
        print(f"  PDF ({args.chart_mode}): {pdf_path}")


# ============================================================================
#  入口
# ============================================================================
def main():
    parser = argparse.ArgumentParser(description="芯片测试系统逐颗对比分析工具")
    parser.add_argument("--mts", help="MTS 系统 CSV 文件路径")
    parser.add_argument("--sts", help="STS 系统 CSV 文件路径")
    parser.add_argument("--outdir", help="输出目录（默认: CSV同目录/output）")
    parser.add_argument("--png", action="store_true", help="导出全部 PNG 图表")
    parser.add_argument("--pdf", action="store_true", help="导出 PDF 图表")
    parser.add_argument("--excel", action="store_true", help="导出 Excel 汇总表（带标红）")
    parser.add_argument("--rel-spec-threshold", type=float, default=None,
                        help="相对spec%%标红阈值，|相对spec%| > 此值的行标红（如 10 表示 10%%）")
    parser.add_argument("--red-rules", nargs="+", choices=["mean", "max_abs"], default=None,
                        help="标红规则（可多选取并集）: mean=均值相对spec%, max_abs=最大绝对相对spec%。例: --red-rules mean max_abs")
    parser.add_argument("--chart-mode", choices=["diff", "pct", "compare"], default="diff",
                        help="图表模式: diff=差值散点 / pct=相对spec偏差%% / compare=双平台对比")
    args = parser.parse_args()
    
    if args.mts and args.sts:
        cli_main(args)
    else:
        app = App()
        app.mainloop()


if __name__ == "__main__":
    main()
