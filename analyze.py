# -*- coding: utf-8 -*-
"""
Chip test data comparison analysis: MTS2000 vs STS8300
"""
import csv
import json
import statistics
import os

# ---- File paths ----
file1 = r"C:\Users\36201\Downloads\SY6541WXS_F_AA16C0_A1_JCAP_MST2000_FTQA16A_0710_20260813_105735_.csv"
file2 = r"C:\Users\36201\Desktop\GV41\16S\sample\GV41C_SAMPLE_30PCS_20251128.csv"

def parse_csv(filepath):
    """Parse the test CSV file and return headers, units, limits, and data rows."""
    with open(filepath, 'r', encoding='utf-8-sig') as f:
        lines = f.readlines()

    # Find header row (starts with SITE_NUM)
    header_idx = None
    for i, line in enumerate(lines):
        if line.startswith('SITE_NUM'):
            header_idx = i
            break

    if header_idx is None:
        raise ValueError(f"Cannot find header row in {filepath}")

    # Parse header
    reader = csv.reader([lines[header_idx]])
    headers = next(reader)

    # Parse unit row
    unit_reader = csv.reader([lines[header_idx + 1]])
    units = next(unit_reader)

    # Parse limit low
    ll_reader = csv.reader([lines[header_idx + 2]])
    limit_l = next(ll_reader)

    # Parse limit high
    lu_reader = csv.reader([lines[header_idx + 3]])
    limit_u = next(lu_reader)

    # Parse data rows
    data_rows = []
    for line in lines[header_idx + 4:]:
        line = line.strip()
        if not line:
            continue
        row = next(csv.reader([line]))
        if len(row) >= 6 and row[0].strip() and row[1].strip():
            try:
                int(row[0])  # SITE_NUM should be numeric
                data_rows.append(row)
            except ValueError:
                continue

    return headers, units, limit_l, limit_u, data_rows

def extract_numeric_values(headers, data_rows):
    """Extract numeric values for each test item column."""
    result = {}
    for col_idx in range(6, len(headers)):
        col_name = headers[col_idx].strip()
        if not col_name:
            continue
        values = []
        for row in data_rows:
            if col_idx < len(row):
                val_str = row[col_idx].strip()
                if val_str:
                    try:
                        values.append(float(val_str))
                    except ValueError:
                        pass
        if values:
            result[col_name] = values
    return result

def compute_stats(values):
    """Compute basic statistics for a list of values."""
    if not values:
        return None
    n = len(values)
    mean = statistics.mean(values)
    stdev = statistics.stdev(values) if n > 1 else 0
    return {
        'n': n,
        'mean': mean,
        'stdev': stdev,
        'min': min(values),
        'max': max(values),
        'median': statistics.median(values),
    }

# ---- Parse both files ----
print("Parsing MTS2000 file...")
h1, u1, ll1, lu1, d1 = parse_csv(file1)
print(f"  Headers: {len(h1)} columns, Data rows: {len(d1)}")

print("Parsing STS8300 file...")
h2, u2, ll2, lu2, d2 = parse_csv(file2)
print(f"  Headers: {len(h2)} columns, Data rows: {len(d2)}")

# ---- Extract pass/fail info ----
pass_count_1 = sum(1 for r in d1 if r[2].strip().upper() == 'TRUE')
fail_count_1 = sum(1 for r in d1 if r[2].strip().upper() == 'FALSE')
total_1 = len(d1)

pass_count_2 = sum(1 for r in d2 if r[2].strip().upper() == 'TRUE')
fail_count_2 = sum(1 for r in d2 if r[2].strip().upper() == 'FALSE')
total_2 = len(d2)

print(f"\nMTS2000: Total={total_1}, Pass={pass_count_1} ({pass_count_1/total_1*100:.1f}%), Fail={fail_count_1} ({fail_count_1/total_1*100:.1f}%)")
print(f"STS8300: Total={total_2}, Pass={pass_count_2} ({pass_count_2/total_2*100:.1f}%), Fail={fail_count_2} ({fail_count_2/total_2*100:.1f}%)")

# ---- Test time comparison ----
t_time_1 = []
for r in d1:
    try:
        t_time_1.append(float(r[4]))
    except (ValueError, IndexError):
        pass

t_time_2 = []
for r in d2:
    try:
        t_time_2.append(float(r[4]))
    except (ValueError, IndexError):
        pass

print(f"\nTest Time (ms):")
print(f"  MTS2000: mean={statistics.mean(t_time_1):.1f}, min={min(t_time_1):.1f}, max={max(t_time_1):.1f}")
print(f"  STS8300: mean={statistics.mean(t_time_2):.1f}, min={min(t_time_2):.1f}, max={max(t_time_2):.1f}")

# ---- Extract numeric values for test items ----
vals1 = extract_numeric_values(h1, d1)
vals2 = extract_numeric_values(h2, d2)

# ---- Find common test items ----
common_items = set(vals1.keys()) & set(vals2.keys())
print(f"\nCommon test items: {len(common_items)}")
print(f"MTS2000 only: {len(set(vals1.keys()) - set(vals2.keys()))}")
print(f"STS8300 only: {len(set(vals2.keys()) - set(vals1.keys()))}")

# ---- Compare common test items ----
# Get limits for common items
def get_limits(headers, limit_l, limit_u, item):
    if item in headers:
        idx = headers.index(item)
        try:
            ll = float(limit_l[idx]) if idx < len(limit_l) and limit_l[idx].strip() else None
        except ValueError:
            ll = None
        try:
            lu = float(limit_u[idx]) if idx < len(limit_u) and limit_u[idx].strip() else None
        except ValueError:
            lu = None
        return ll, lu
    return None, None

def get_unit(headers, units, item):
    if item in headers:
        idx = headers.index(item)
        if idx < len(units):
            return units[idx].strip()
    return ""

comparison = []
for item in sorted(common_items):
    v1 = vals1[item]
    v2 = vals2[item]
    s1 = compute_stats(v1)
    s2 = compute_stats(v2)
    ll1_val, lu1_val = get_limits(h1, ll1, lu1, item)
    ll2_val, lu2_val = get_limits(h2, ll2, lu2, item)
    unit = get_unit(h1, u1, item)

    mean_diff = s1['mean'] - s2['mean']
    # Relative difference: use the midpoint or the mean of system 2 as reference
    if s2['mean'] != 0:
        rel_diff_pct = abs(mean_diff) / abs(s2['mean']) * 100
    else:
        rel_diff_pct = 0

    # Limit comparison
    limit_same = (ll1_val == ll2_val) and (lu1_val == lu2_val)

    comparison.append({
        'item': item,
        'unit': unit,
        'sys1_mean': s1['mean'],
        'sys1_std': s1['stdev'],
        'sys1_min': s1['min'],
        'sys1_max': s1['max'],
        'sys1_n': s1['n'],
        'sys2_mean': s2['mean'],
        'sys2_std': s2['stdev'],
        'sys2_min': s2['min'],
        'sys2_max': s2['max'],
        'sys2_n': s2['n'],
        'mean_diff': mean_diff,
        'rel_diff_pct': rel_diff_pct,
        'limit_l_1': ll1_val,
        'limit_u_1': lu1_val,
        'limit_l_2': ll2_val,
        'limit_u_2': lu2_val,
        'limit_same': limit_same,
    })

# Sort by relative difference
comparison.sort(key=lambda x: x['rel_diff_pct'], reverse=True)

# ---- Categorize test items ----
categories = {
    'OS (Open/Short)': [],
    'Leakage': [],
    'IQ (Quiescent Current)': [],
    'Resistance': [],
    'VBG (Bandgap)': [],
    'IZTC': [],
    'VREF': [],
    'CLK (Clock)': [],
    'POR/Flag': [],
    'Address/Enable': [],
    'VBAT/Voltage': [],
    'Charger/Converter': [],
    'Other': [],
}

for c in comparison:
    item = c['item']
    if item.startswith('os_'):
        categories['OS (Open/Short)'].append(c)
    elif item.startswith('leak_'):
        categories['Leakage'].append(c)
    elif item.startswith('iq_'):
        categories['IQ (Quiescent Current)'].append(c)
    elif item.startswith('r_'):
        categories['Resistance'].append(c)
    elif item.startswith('vbg'):
        categories['VBG (Bandgap)'].append(c)
    elif item.startswith('iztc'):
        categories['IZTC'].append(c)
    elif item.startswith('vref'):
        categories['VREF'].append(c)
    elif item.startswith('clk'):
        categories['CLK (Clock)'].append(c)
    elif 'por' in item or 'flag' in item:
        categories['POR/Flag'].append(c)
    elif 'addr' in item or 'en' in item:
        categories['Address/Enable'].append(c)
    elif 'vbat' in item or 'vo1' in item or 'vout' in item:
        categories['VBAT/Voltage'].append(c)
    elif 'q' in item.lower() and ('bst' in item or 'cur' in item or 'rd' in item or 'rcp' in item or 'ucp' in item or 'fwd' in item or 'rvs' in item):
        categories['Charger/Converter'].append(c)
    else:
        categories['Other'].append(c)

# ---- Print summary ----
print("\n" + "="*80)
print("COMPARISON SUMMARY (sorted by relative difference)")
print("="*80)

# Top 20 most different items
print("\n--- Top 30 items with largest relative mean difference ---")
print(f"{'Item':<35} {'Unit':<6} {'MTS2000 mean':>14} {'STS8300 mean':>14} {'Diff':>12} {'Rel%':>8}")
print("-" * 95)
for c in comparison[:30]:
    print(f"{c['item']:<35} {c['unit']:<6} {c['sys1_mean']:>14.4f} {c['sys2_mean']:>14.4f} {c['mean_diff']:>12.4f} {c['rel_diff_pct']:>7.1f}%")

# Items with very small differences
small_diff = [c for c in comparison if c['rel_diff_pct'] < 1.0]
print(f"\n--- Items with <1% relative difference: {len(small_diff)} ---")
for c in small_diff[:10]:
    print(f"  {c['item']:<35} diff={c['mean_diff']:.6f} ({c['rel_diff_pct']:.2f}%)")

# Limit differences
limit_diff_items = [c for c in comparison if not c['limit_same'] and c['limit_l_1'] is not None]
print(f"\n--- Items with different test limits: {len(limit_diff_items)} ---")
for c in limit_diff_items:
    print(f"  {c['item']:<35} MTS2000:[{c['limit_l_1']}, {c['limit_u_1']}]  STS8300:[{c['limit_l_2']}, {c['limit_u_2']}]")

# Category summary
print("\n--- Category summary ---")
for cat, items in categories.items():
    if items:
        avg_rel_diff = sum(c['rel_diff_pct'] for c in items) / len(items)
        print(f"  {cat:<25} {len(items):>4} items  avg_rel_diff={avg_rel_diff:.1f}%")

# ---- Save results to JSON ----
output = {
    'system1': {
        'name': 'MTS2000',
        'file': os.path.basename(file1),
        'total': total_1,
        'pass': pass_count_1,
        'fail': fail_count_1,
        'pass_rate': pass_count_1 / total_1 * 100 if total_1 else 0,
        'avg_test_time': statistics.mean(t_time_1) if t_time_1 else 0,
        'test_item_count': len(vals1),
    },
    'system2': {
        'name': 'STS8300',
        'file': os.path.basename(file2),
        'total': total_2,
        'pass': pass_count_2,
        'fail': fail_count_2,
        'pass_rate': pass_count_2 / total_2 * 100 if total_2 else 0,
        'avg_test_time': statistics.mean(t_time_2) if t_time_2 else 0,
        'test_item_count': len(vals2),
    },
    'common_items': len(common_items),
    'comparison': comparison,
    'categories': {k: [c['item'] for c in v] for k, v in categories.items() if v},
}

with open(r'C:\Users\36201\WorkBuddy\2026-08-13-17-36-01\comparison_data.json', 'w', encoding='utf-8') as f:
    json.dump(output, f, ensure_ascii=False, indent=2, default=str)

print(f"\nResults saved to comparison_data.json")
