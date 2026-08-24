#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
逐测试项详细对比分析 - MTS2000 vs STS8300
对每一个共有测试项计算: 均值/标准差/最小最大值/均值差/相对差异/限值差/通过率差
"""
import csv
import math
import json
import os
from collections import OrderedDict

MTS_FILE = r"C:\Users\36201\Desktop\GV41\16S\sample\20260813_corr\SY6541WXS_F_AA16C0_A1_JCAP_MST2000_FTQA16A_0710_20260813_105735_.csv"
STS_FILE = r"C:\Users\36201\Desktop\GV41\16S\sample\20260813_corr\GV41C_SAMPLE_30PCS_20251128.csv"
OUTPUT_HTML = r"C:\Users\36201\WorkBuddy\2026-08-13-17-36-01\chip_test_detail_comparison.html"
OUTPUT_JSON = r"C:\Users\36201\WorkBuddy\2026-08-13-17-36-01\detail_comparison.json"

def parse_csv(filepath):
    """Parse the test CSV file, return header, units, limits, data rows."""
    with open(filepath, 'r', encoding='utf-8-sig') as f:
        reader = csv.reader(f)
        rows = list(reader)
    
    # Find header row (contains SITE_NUM)
    header_idx = None
    for i, row in enumerate(rows):
        if len(row) > 0 and row[0].strip() == 'SITE_NUM':
            header_idx = i
            break
    
    if header_idx is None:
        raise ValueError(f"Cannot find header in {filepath}")
    
    headers = [h.strip() for h in rows[header_idx]]
    units = rows[header_idx + 1] if header_idx + 1 < len(rows) else [''] * len(headers)
    limit_l = rows[header_idx + 2] if header_idx + 2 < len(rows) else [''] * len(headers)
    limit_u = rows[header_idx + 3] if header_idx + 3 < len(rows) else [''] * len(headers)
    
    # Data rows
    data_rows = []
    for i in range(header_idx + 4, len(rows)):
        row = rows[i]
        if len(row) < 2 or not row[0].strip():
            continue
        data_rows.append(row)
    
    # Pad units/limits to match headers length
    while len(units) < len(headers):
        units.append('')
    while len(limit_l) < len(headers):
        limit_l.append('')
    while len(limit_u) < len(headers):
        limit_u.append('')
    
    return {
        'headers': headers,
        'units': [u.strip() for u in units[:len(headers)]],
        'limit_l': [l.strip() for l in limit_l[:len(headers)]],
        'limit_u': [l.strip() for l in limit_u[:len(headers)]],
        'data': data_rows
    }

def safe_float(val):
    """Try to parse a float, return None if not possible."""
    if val is None:
        return None
    val = val.strip()
    if val == '' or val.upper() == 'NAN':
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None

def compute_stats(values):
    """Compute mean, std, min, max, median for a list of numeric values."""
    nums = [v for v in values if v is not None and not (isinstance(v, float) and math.isnan(v))]
    if not nums:
        return None
    n = len(nums)
    mean = sum(nums) / n
    if n > 1:
        variance = sum((x - mean) ** 2 for x in nums) / (n - 1)
        std = math.sqrt(variance)
    else:
        std = 0.0
    return {
        'n': n,
        'mean': mean,
        'std': std,
        'min': min(nums),
        'max': max(nums),
        'median': sorted(nums)[n // 2]
    }

def classify_test(name):
    """Classify test item by name prefix."""
    name_lower = name.lower()
    if name_lower.startswith('os_') or name_lower.startswith('os_'):
        return 'OS (开短路)'
    elif name_lower.startswith('r_') or '_r_' in name_lower:
        return 'Resistance (电阻)'
    elif name_lower.startswith('leak_'):
        return 'Leakage (漏电流)'
    elif name_lower.startswith('iq_') or name_lower.startswith('delta_iq'):
        return 'IQ (静态电流)'
    elif name_lower.startswith('vbg') or name_lower.startswith('iztc') or name_lower.startswith('vref') or name_lower.startswith('clk') or name_lower.startswith('vbat') or name_lower.startswith('vptat') or name_lower.startswith('spec_'):
        return 'Trim/Reference (校准/基准)'
    elif name_lower.startswith('por_') or name_lower.startswith('addr_') or name_lower.startswith('ovp_g_') or name_lower.startswith('wpc_g_') or name_lower.startswith('vih_') or name_lower.startswith('vil_'):
        return 'Digital/Flag (数字/标志)'
    elif name_lower.startswith('fwd_') or name_lower.startswith('rvs_') or name_lower.startswith('otg_'):
        return 'Buck/Boost (变换器)'
    elif name_lower.startswith('rds_') or name_lower.startswith('q1') or name_lower.startswith('q2') or name_lower.startswith('q3') or name_lower.startswith('q4') or name_lower.startswith('q5') or name_lower.startswith('q6') or name_lower.startswith('q7') or name_lower.startswith('q8') or name_lower.startswith('q9') or name_lower.startswith('q10') or name_lower.startswith('q11') or name_lower.startswith('q12') or name_lower.startswith('qb_'):
        return 'Rds/FET (导通电阻)'
    elif name_lower.startswith('lock_') or name_lower.startswith('vbus_') or name_lower.startswith('ibus_') or name_lower.startswith('vout_') or name_lower.startswith('vusb_') or name_lower.startswith('vwpc_') or name_lower.startswith('vbus_') or name_lower.startswith('pmid_'):
        return 'Voltage/Current (电压/电流)'
    elif 'ovp' in name_lower or 'uvp' in name_lower or 'ocp' in name_lower or 'ucp' in name_lower or 'rcp' in name_lower:
        return 'Protection (保护功能)'
    elif '_kelvin' in name_lower:
        return 'Kelvin (开尔文连接)'
    elif name_lower.startswith('tm_') or name_lower.startswith('gs_') or name_lower.startswith('ovst_'):
        return 'Other Function (其他功能)'
    elif name_lower.startswith('ovst') or name_lower.startswith('stress') or name_lower.startswith('post'):
        return 'Stress/Post (应力/后测)'
    else:
        return 'Other (其他)'

def main():
    print("Parsing MTS2000 file...")
    mts = parse_csv(MTS_FILE)
    print(f"  Headers: {len(mts['headers'])}, Data rows: {len(mts['data'])}")
    
    print("Parsing STS8300 file...")
    sts = parse_csv(STS_FILE)
    print(f"  Headers: {len(sts['headers'])}, Data rows: {len(sts['data'])}")
    
    # Build column maps (test name -> column index)
    mts_cols = {}
    for i, h in enumerate(mts['headers']):
        if h and h not in ('SITE_NUM', 'PART_ID', 'PASSFG', 'SOFT_BIN', 'T_TIME', 'TEST_NUM'):
            mts_cols[h] = i
    
    sts_cols = {}
    for i, h in enumerate(sts['headers']):
        if h and h not in ('SITE_NUM', 'PART_ID', 'PASSFG', 'SOFT_BIN', 'T_TIME', 'TEST_NUM'):
            sts_cols[h] = i
    
    # Common test items
    common = sorted(set(mts_cols.keys()) & set(sts_cols.keys()))
    mts_only = sorted(set(mts_cols.keys()) - set(sts_cols.keys()))
    sts_only = sorted(set(sts_cols.keys()) - set(mts_cols.keys()))
    
    print(f"  Common test items: {len(common)}")
    print(f"  MTS2000 only: {len(mts_only)}")
    print(f"  STS8300 only: {len(sts_only)}")
    
    # System info
    # Parse pass/fail counts
    mts_pass = sum(1 for row in mts['data'] if len(row) > 2 and row[2].strip().upper() in ('TRUE', '1', 'PASS'))
    mts_fail = len(mts['data']) - mts_pass
    sts_pass = sum(1 for row in sts['data'] if len(row) > 2 and row[2].strip().upper() in ('TRUE', '1', 'PASS'))
    sts_fail = len(sts['data']) - sts_pass
    
    mts_times = [safe_float(row[4]) for row in mts['data'] if len(row) > 4 and safe_float(row[4]) is not None]
    sts_times = [safe_float(row[4]) for row in sts['data'] if len(row) > 4 and safe_float(row[4]) is not None]
    
    mts_avg_time = sum(mts_times) / len(mts_times) if mts_times else 0
    sts_avg_time = sum(sts_times) / len(sts_times) if sts_times else 0
    
    # Analyze each common test item
    results = []
    for test_name in common:
        mts_idx = mts_cols[test_name]
        sts_idx = sts_cols[test_name]
        
        # Extract values
        mts_vals = []
        for row in mts['data']:
            if mts_idx < len(row):
                v = safe_float(row[mts_idx])
                if v is not None:
                    mts_vals.append(v)
        
        sts_vals = []
        for row in sts['data']:
            if sts_idx < len(row):
                v = safe_float(row[sts_idx])
                if v is not None:
                    sts_vals.append(v)
        
        mts_stats = compute_stats(mts_vals)
        sts_stats = compute_stats(sts_vals)
        
        # Get unit and limits
        unit = mts['units'][mts_idx] if mts_idx < len(mts['units']) else ''
        if not unit and sts_idx < len(sts['units']):
            unit = sts['units'][sts_idx]
        
        mts_ll = safe_float(mts['limit_l'][mts_idx]) if mts_idx < len(mts['limit_l']) else None
        mts_ul = safe_float(mts['limit_u'][mts_idx]) if mts_idx < len(mts['limit_u']) else None
        sts_ll = safe_float(sts['limit_l'][sts_idx]) if sts_idx < len(sts['limit_l']) else None
        sts_ul = safe_float(sts['limit_u'][sts_idx]) if sts_idx < len(sts['limit_u']) else None
        
        # Compute differences
        mean_diff = None
        rel_diff_pct = None
        if mts_stats and sts_stats and mts_stats['mean'] != 0:
            mean_diff = mts_stats['mean'] - sts_stats['mean']
            rel_diff_pct = abs(mean_diff / abs(mts_stats['mean'])) * 100 if mts_stats['mean'] != 0 else None
        elif mts_stats and sts_stats and mts_stats['mean'] == 0 and sts_stats['mean'] == 0:
            mean_diff = 0.0
            rel_diff_pct = 0.0
        
        # Limit differences
        ll_diff = None
        ul_diff = None
        if mts_ll is not None and sts_ll is not None:
            ll_diff = mts_ll - sts_ll
        if mts_ul is not None and sts_ul is not None:
            ul_diff = mts_ul - sts_ul
        
        limit_same = (ll_diff == 0 or ll_diff is None) and (ul_diff == 0 or ul_diff is None)
        
        # Pass rate for this test (count how many values are within limits)
        def pass_rate(vals, ll, ul):
            if not vals or ll is None or ul is None:
                return None
            passed = sum(1 for v in vals if ll <= v <= ul)
            return passed / len(vals) * 100
        
        mts_pr = pass_rate(mts_vals, mts_ll, mts_ul)
        sts_pr = pass_rate(sts_vals, sts_ll, sts_ul)
        
        category = classify_test(test_name)
        
        # Determine difference level
        if rel_diff_pct is None:
            diff_level = 'N/A'
        elif rel_diff_pct < 1:
            diff_level = '极小 (<1%)'
        elif rel_diff_pct < 5:
            diff_level = '小 (1-5%)'
        elif rel_diff_pct < 20:
            diff_level = '中 (5-20%)'
        elif rel_diff_pct < 100:
            diff_level = '大 (20-100%)'
        else:
            diff_level = '极大 (>100%)'
        
        results.append({
            'test_name': test_name,
            'category': category,
            'unit': unit,
            'mts_mean': mts_stats['mean'] if mts_stats else None,
            'mts_std': mts_stats['std'] if mts_stats else None,
            'mts_min': mts_stats['min'] if mts_stats else None,
            'mts_max': mts_stats['max'] if mts_stats else None,
            'mts_n': mts_stats['n'] if mts_stats else 0,
            'sts_mean': sts_stats['mean'] if sts_stats else None,
            'sts_std': sts_stats['std'] if sts_stats else None,
            'sts_min': sts_stats['min'] if sts_stats else None,
            'sts_max': sts_stats['max'] if sts_stats else None,
            'sts_n': sts_stats['n'] if sts_stats else 0,
            'mean_diff': mean_diff,
            'rel_diff_pct': rel_diff_pct,
            'diff_level': diff_level,
            'mts_ll': mts_ll,
            'mts_ul': mts_ul,
            'sts_ll': sts_ll,
            'sts_ul': sts_ul,
            'll_diff': ll_diff,
            'ul_diff': ul_diff,
            'limit_same': limit_same,
            'mts_pass_rate': mts_pr,
            'sts_pass_rate': sts_pr,
        })
    
    # Sort by relative difference (descending), None last
    results.sort(key=lambda x: (x['rel_diff_pct'] is None, -(x['rel_diff_pct'] or 0)))
    
    # Summary stats
    total = len(results)
    by_level = {}
    for r in results:
        by_level.setdefault(r['diff_level'], []).append(r)
    
    by_category = {}
    for r in results:
        by_category.setdefault(r['category'], []).append(r)
    
    # Category summary
    cat_summary = []
    for cat, items in sorted(by_category.items()):
        rel_diffs = [r['rel_diff_pct'] for r in items if r['rel_diff_pct'] is not None]
        cat_summary.append({
            'category': cat,
            'count': len(items),
            'avg_rel_diff': sum(rel_diffs) / len(rel_diffs) if rel_diffs else 0,
            'max_rel_diff': max(rel_diffs) if rel_diffs else 0,
            'limit_diff_count': sum(1 for r in items if not r['limit_same']),
        })
    
    # Limit diff count
    limit_diff_count = sum(1 for r in results if not r['limit_same'])
    
    # Save JSON
    with open(OUTPUT_JSON, 'w', encoding='utf-8') as f:
        json.dump({
            'system_info': {
                'mts_pass': mts_pass, 'mts_fail': mts_fail, 'mts_total': len(mts['data']),
                'sts_pass': sts_pass, 'sts_fail': sts_fail, 'sts_total': len(sts['data']),
                'mts_avg_time': mts_avg_time, 'sts_avg_time': sts_avg_time,
                'common_count': len(common), 'mts_only_count': len(mts_only), 'sts_only_count': len(sts_only),
            },
            'results': results,
            'cat_summary': cat_summary,
        }, f, ensure_ascii=False, indent=2, default=str)
    
    print(f"\nResults saved to {OUTPUT_JSON}")
    print(f"Total common items: {total}")
    print(f"Limit different: {limit_diff_count}")
    print("\nGenerating HTML report...")
    
    # Generate HTML
    generate_html(results, cat_summary, {
        'mts_pass': mts_pass, 'mts_fail': mts_fail, 'mts_total': len(mts['data']),
        'sts_pass': sts_pass, 'sts_fail': sts_fail, 'sts_total': len(sts['data']),
        'mts_avg_time': mts_avg_time, 'sts_avg_time': sts_avg_time,
        'common_count': len(common), 'mts_only_count': len(mts_only), 'sts_only_count': len(sts_only),
        'mts_only': mts_only, 'sts_only': sts_only,
    })

def fmt(val, decimals=4):
    if val is None:
        return '-'
    if isinstance(val, float):
        if abs(val) < 0.0001 and val != 0:
            return f"{val:.2e}"
        return f"{val:.{decimals}f}"
    return str(val)

def fmt_pct(val):
    if val is None:
        return '-'
    return f"{val:.2f}%"

def diff_color(level):
    colors = {
        '极小 (<1%)': '#52c41a',
        '小 (1-5%)': '#73d13d',
        '中 (5-20%)': '#faad14',
        '大 (20-100%)': '#fa8c16',
        '极大 (>100%)': '#f5222d',
        'N/A': '#bfbfbf',
    }
    return colors.get(level, '#bfbfbf')

def generate_html(results, cat_summary, sys_info):
    
    # Build table rows
    rows_html = []
    for i, r in enumerate(results):
        bg = '#fff' if i % 2 == 0 else '#fafafa'
        dc = diff_color(r['diff_level'])
        
        limit_str = ''
        if not r['limit_same']:
            limit_str = f'<span style="color:#f5222d;font-weight:bold;">LL:{fmt(r["ll_diff"])} UL:{fmt(r["ul_diff"])}</span>'
        else:
            limit_str = '<span style="color:#52c41a;">一致</span>'
        
        mts_range = f"{fmt(r['mts_min'])} ~ {fmt(r['mts_max'])}" if r['mts_min'] is not None else '-'
        sts_range = f"{fmt(r['sts_min'])} ~ {fmt(r['sts_max'])}" if r['sts_min'] is not None else '-'
        
        rows_html.append(f"""
        <tr style="background:{bg};">
            <td style="text-align:center;">{i+1}</td>
            <td style="font-family:monospace;font-size:12px;">{r['test_name']}</td>
            <td>{r['category']}</td>
            <td style="text-align:center;">{r['unit'] or '-'}</td>
            <td style="text-align:right;">{fmt(r['mts_mean'])}</td>
            <td style="text-align:right;">{fmt(r['mts_std'])}</td>
            <td style="text-align:right;font-size:11px;color:#666;">{mts_range}</td>
            <td style="text-align:right;">{fmt(r['sts_mean'])}</td>
            <td style="text-align:right;">{fmt(r['sts_std'])}</td>
            <td style="text-align:right;font-size:11px;color:#666;">{sts_range}</td>
            <td style="text-align:right;font-weight:bold;color:{'#f5222d' if r['mean_diff'] and abs(r['mean_diff']) > 0.001 else '#666'};">{fmt(r['mean_diff'])}</td>
            <td style="text-align:right;font-weight:bold;color:{dc};">{fmt(r['rel_diff_pct'], 2)}</td>
            <td style="text-align:center;"><span style="background:{dc};color:#fff;padding:2px 6px;border-radius:3px;font-size:11px;">{r['diff_level']}</span></td>
            <td style="text-align:right;font-size:11px;">LL:{fmt(r['mts_ll'])}/{fmt(r['sts_ll'])}<br>UL:{fmt(r['mts_ul'])}/{fmt(r['sts_ul'])}</td>
            <td style="text-align:center;font-size:11px;">{limit_str}</td>
            <td style="text-align:right;font-size:11px;">{fmt_pct(r['mts_pass_rate'])}</td>
            <td style="text-align:right;font-size:11px;">{fmt_pct(r['sts_pass_rate'])}</td>
        </tr>""")
    
    rows_html_str = '\n'.join(rows_html)
    
    # Category summary table
    cat_rows = []
    for c in cat_summary:
        cat_rows.append(f"""
        <tr>
            <td>{c['category']}</td>
            <td style="text-align:right;">{c['count']}</td>
            <td style="text-align:right;">{fmt(c['avg_rel_diff'], 2)}%</td>
            <td style="text-align:right;">{fmt(c['max_rel_diff'], 2)}%</td>
            <td style="text-align:right;">{c['limit_diff_count']}</td>
        </tr>""")
    cat_rows_str = '\n'.join(cat_rows)
    
    # MTS only / STS only lists
    mts_only_html = '<br>'.join(f'<span style="font-family:monospace;font-size:11px;">{n}</span>' for n in sys_info.get('mts_only', []))
    sts_only_html = '<br>'.join(f'<span style="font-family:monospace;font-size:11px;">{n}</span>' for n in sys_info.get('sts_only', []))
    
    html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<title>芯片测试逐项对比分析报告 - MTS2000 vs STS8300</title>
<style>
    * {{ margin: 0; padding: 0; box-sizing: border-box; }}
    body {{ font-family: 'Microsoft YaHei', 'Segoe UI', sans-serif; background: #f0f2f5; color: #333; line-height: 1.6; }}
    .container {{ max-width: 1800px; margin: 0 auto; padding: 20px; }}
    h1 {{ color: #1a1a2e; text-align: center; margin: 20px 0 10px; font-size: 24px; }}
    h2 {{ color: #1a1a2e; margin: 25px 0 12px; font-size: 18px; border-left: 4px solid #1890ff; padding-left: 10px; }}
    .subtitle {{ text-align: center; color: #666; margin-bottom: 25px; font-size: 14px; }}
    
    .info-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-bottom: 20px; }}
    .info-card {{ background: #fff; border-radius: 8px; padding: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.08); }}
    .info-card h3 {{ font-size: 16px; margin-bottom: 12px; color: #1890ff; }}
    .info-card.mts h3 {{ color: #722ed1; }}
    .info-card.sts h3 {{ color: #13c2c2; }}
    .info-row {{ display: flex; justify-content: space-between; padding: 4px 0; border-bottom: 1px solid #f0f0f0; }}
    .info-row:last-child {{ border-bottom: none; }}
    .info-label {{ color: #666; }}
    .info-value {{ font-weight: bold; }}
    .pass {{ color: #52c41a; }}
    .fail {{ color: #f5222d; }}
    
    .summary-box {{ background: #fff; border-radius: 8px; padding: 20px; margin-bottom: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.08); display: grid; grid-template-columns: repeat(5, 1fr); gap: 15px; text-align: center; }}
    .summary-item {{ padding: 10px; }}
    .summary-item .num {{ font-size: 28px; font-weight: bold; color: #1890ff; }}
    .summary-item .label {{ font-size: 12px; color: #999; margin-top: 4px; }}
    
    table {{ width: 100%; border-collapse: collapse; background: #fff; border-radius: 8px; overflow: hidden; box-shadow: 0 2px 8px rgba(0,0,0,0.08); font-size: 13px; }}
    th {{ background: #1890ff; color: #fff; padding: 10px 8px; text-align: center; font-weight: 600; white-space: nowrap; position: sticky; top: 0; }}
    th.mts {{ background: #722ed1; }}
    th.sts {{ background: #13c2c2; }}
    th.diff {{ background: #fa541c; }}
    td {{ padding: 6px 8px; border-bottom: 1px solid #f0f0f0; }}
    
    .table-container {{ overflow-x: auto; max-height: 800px; overflow-y: auto; }}
    
    .filter-bar {{ background: #fff; padding: 15px 20px; border-radius: 8px; margin-bottom: 15px; box-shadow: 0 2px 8px rgba(0,0,0,0.08); display: flex; gap: 15px; align-items: center; flex-wrap: wrap; }}
    .filter-bar label {{ font-size: 13px; color: #666; }}
    .filter-bar select, .filter-bar input {{ padding: 5px 10px; border: 1px solid #d9d9d9; border-radius: 4px; font-size: 13px; }}
    .filter-bar button {{ padding: 5px 15px; background: #1890ff; color: #fff; border: none; border-radius: 4px; cursor: pointer; font-size: 13px; }}
    
    .legend {{ display: flex; gap: 15px; margin-bottom: 15px; flex-wrap: wrap; }}
    .legend-item {{ display: flex; align-items: center; gap: 5px; font-size: 12px; }}
    .legend-color {{ width: 16px; height: 16px; border-radius: 3px; }}
    
    .only-list {{ background: #fff; border-radius: 8px; padding: 20px; margin-bottom: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.08); }}
    .only-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; }}
    
    footer {{ text-align: center; padding: 20px; color: #999; font-size: 12px; }}
</style>
</head>
<body>
<div class="container">
    <h1>芯片测试逐项对比分析报告</h1>
    <p class="subtitle">MTS2000 vs STS8300 | 同一芯片型号 SY6541 | 逐测试项详细差异分析</p>
    
    <!-- System Info -->
    <div class="info-grid">
        <div class="info-card mts">
            <h3>🔵 MTS2000 系统</h3>
            <div class="info-row"><span class="info-label">测试日期</span><span class="info-value">2026-08-13</span></div>
            <div class="info-row"><span class="info-label">程序版本</span><span class="info-value" style="font-size:11px;">SY6541WXS_F_AA16C0_A1_JCAP_MST2000_FTQA16A_0710</span></div>
            <div class="info-row"><span class="info-label">测试数量</span><span class="info-value">{sys_info['mts_total']} 颗</span></div>
            <div class="info-row"><span class="info-label">通过</span><span class="info-value pass">{sys_info['mts_pass']} ({sys_info['mts_pass']/sys_info['mts_total']*100:.1f}%)</span></div>
            <div class="info-row"><span class="info-label">失败</span><span class="info-value fail">{sys_info['mts_fail']} ({sys_info['mts_fail']/sys_info['mts_total']*100:.1f}%)</span></div>
            <div class="info-row"><span class="info-label">平均测试时间</span><span class="info-value">{sys_info['mts_avg_time']:.1f} ms</span></div>
        </div>
        <div class="info-card sts">
            <h3>🟢 STS8300 系统</h3>
            <div class="info-row"><span class="info-label">测试日期</span><span class="info-value">2025-11-28</span></div>
            <div class="info-row"><span class="info-label">程序版本</span><span class="info-value" style="font-size:11px;">SY6541CWXS_F_AA16C0_A2_JCAP_ST30F_FTQA4D</span></div>
            <div class="info-row"><span class="info-label">测试数量</span><span class="info-value">{sys_info['sts_total']} 颗</span></div>
            <div class="info-row"><span class="info-label">通过</span><span class="info-value pass">{sys_info['sts_pass']} ({sys_info['sts_pass']/sys_info['sts_total']*100:.1f}%)</span></div>
            <div class="info-row"><span class="info-label">失败</span><span class="info-value fail">{sys_info['sts_fail']} ({sys_info['sts_fail']/sys_info['sts_total']*100:.1f}%)</span></div>
            <div class="info-row"><span class="info-label">平均测试时间</span><span class="info-value">{sys_info['sts_avg_time']:.1f} ms</span></div>
        </div>
    </div>
    
    <!-- Summary -->
    <div class="summary-box">
        <div class="summary-item"><div class="num">{sys_info['common_count']}</div><div class="label">共有测试项</div></div>
        <div class="summary-item"><div class="num" style="color:#52c41a;">{sum(1 for r in results if r['diff_level'] == '极小 (<1%)')}</div><div class="label">差异极小(&lt;1%)</div></div>
        <div class="summary-item"><div class="num" style="color:#faad14;">{sum(1 for r in results if r['diff_level'] in ('小 (1-5%)', '中 (5-20%)'))}</div><div class="label">差异中小(1-20%)</div></div>
        <div class="summary-item"><div class="num" style="color:#f5222d;">{sum(1 for r in results if r['diff_level'] in ('大 (20-100%)', '极大 (>100%)'))}</div><div class="label">差异大(>20%)</div></div>
        <div class="summary-item"><div class="num" style="color:#fa541c;">{sum(1 for r in results if not r['limit_same'])}</div><div class="label">限值不同项</div></div>
    </div>
    
    <!-- Legend -->
    <div class="legend">
        <div class="legend-item"><div class="legend-color" style="background:#52c41a;"></div>极小(&lt;1%)</div>
        <div class="legend-item"><div class="legend-color" style="background:#73d13d;"></div>小(1-5%)</div>
        <div class="legend-item"><div class="legend-color" style="background:#faad14;"></div>中(5-20%)</div>
        <div class="legend-item"><div class="legend-color" style="background:#fa8c16;"></div>大(20-100%)</div>
        <div class="legend-item"><div class="legend-color" style="background:#f5222d;"></div>极大(&gt;100%)</div>
        <div class="legend-item"><div class="legend-color" style="background:#bfbfbf;"></div>N/A</div>
    </div>
    
    <!-- Category Summary -->
    <h2>📊 按测试类别汇总</h2>
    <table>
        <thead>
            <tr>
                <th>测试类别</th>
                <th>测试项数</th>
                <th>平均相对差异</th>
                <th>最大相对差异</th>
                <th>限值不同数</th>
            </tr>
        </thead>
        <tbody>
            {cat_rows_str}
        </tbody>
    </table>
    
    <!-- Detailed Table -->
    <h2>📋 逐测试项详细对比（按相对差异降序排列）</h2>
    <div class="table-container">
    <table id="detailTable">
        <thead>
            <tr>
                <th rowspan="2">#</th>
                <th rowspan="2">测试项名称</th>
                <th rowspan="2">类别</th>
                <th rowspan="2">单位</th>
                <th colspan="3" class="mts">MTS2000</th>
                <th colspan="3" class="sts">STS8300</th>
                <th colspan="3" class="diff">差异分析</th>
                <th colspan="2">限值对比</th>
                <th colspan="2">通过率</th>
            </tr>
            <tr>
                <th class="mts">均值</th>
                <th class="mts">标准差</th>
                <th class="mts">范围(min~max)</th>
                <th class="sts">均值</th>
                <th class="sts">标准差</th>
                <th class="sts">范围(min~max)</th>
                <th class="diff">均值差</th>
                <th class="diff">相对差异(%)</th>
                <th class="diff">差异程度</th>
                <th>限值(MTS/STS)</th>
                <th>限值差异</th>
                <th>MTS通过率</th>
                <th>STS通过率</th>
            </tr>
        </thead>
        <tbody>
            {rows_html_str}
        </tbody>
    </table>
    </div>
    
    <!-- MTS Only / STS Only -->
    <h2>📋 独有测试项</h2>
    <div class="only-list">
    <div class="only-grid">
        <div>
            <h3 style="color:#722ed1;margin-bottom:10px;">MTS2000 独有 ({sys_info['mts_only_count']} 项)</h3>
            <div>{mts_only_html or '无'}</div>
        </div>
        <div>
            <h3 style="color:#13c2c2;margin-bottom:10px;">STS8300 独有 ({sys_info['sts_only_count']} 项)</h3>
            <div>{sts_only_html or '无'}</div>
        </div>
    </div>
    </div>
    
    <footer>
        报告生成时间: 2026-08-13 | 数据来源: MTS2000 (2026-08-13) & STS8300 (2025-11-28) | 芯片型号: SY6541
    </footer>
</div>

<script>
// Simple filter functionality
document.addEventListener('DOMContentLoaded', function() {{
    const table = document.getElementById('detailTable');
    const tbody = table.querySelector('tbody');
    const rows = Array.from(tbody.querySelectorAll('tr'));
    
    // Add filter input
    const filterBar = document.createElement('div');
    filterBar.className = 'filter-bar';
    filterBar.innerHTML = `
        <label>搜索测试项:</label>
        <input type="text" id="searchInput" placeholder="输入测试项名称..." style="width:250px;">
        <label>差异程度:</label>
        <select id="levelFilter">
            <option value="">全部</option>
            <option value="极小">极小 (<1%)</option>
            <option value="小">小 (1-5%)</option>
            <option value="中">中 (5-20%)</option>
            <option value="大">大 (20-100%)</option>
            <option value="极大">极大 (>100%)</option>
            <option value="N/A">N/A</option>
        </select>
        <label>类别:</label>
        <select id="catFilter">
            <option value="">全部</option>
        </select>
        <button onclick="applyFilter()">筛选</button>
        <button onclick="resetFilter()" style="background:#666;">重置</button>
    `;
    
    table.parentElement.insertBefore(filterBar, table.parentElement.firstChild);
    
    // Populate category filter
    const cats = new Set();
    rows.forEach(row => {{
        const catCell = row.cells[2];
        if (catCell) cats.add(catCell.textContent.trim());
    }});
    const catFilter = document.getElementById('catFilter');
    cats.forEach(c => {{
        const opt = document.createElement('option');
        opt.value = c;
        opt.textContent = c;
        catFilter.appendChild(opt);
    }});
    
    window.applyFilter = function() {{
        const search = document.getElementById('searchInput').value.toLowerCase();
        const level = document.getElementById('levelFilter').value;
        const cat = document.getElementById('catFilter').value;
        
        rows.forEach(row => {{
            const name = row.cells[1].textContent.toLowerCase();
            const catText = row.cells[2].textContent.trim();
            const levelText = row.cells[12].textContent.trim();
            
            let show = true;
            if (search && !name.includes(search)) show = false;
            if (level && !levelText.includes(level)) show = false;
            if (cat && catText !== cat) show = false;
            
            row.style.display = show ? '' : 'none';
        }});
    }};
    
    window.resetFilter = function() {{
        document.getElementById('searchInput').value = '';
        document.getElementById('levelFilter').value = '';
        document.getElementById('catFilter').value = '';
        rows.forEach(row => row.style.display = '');
    }};
}});
</script>
</body>
</html>"""
    
    with open(OUTPUT_HTML, 'w', encoding='utf-8') as f:
        f.write(html)
    print(f"HTML report saved to {OUTPUT_HTML}")

if __name__ == '__main__':
    main()
