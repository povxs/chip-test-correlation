# -*- coding: utf-8 -*-
"""
Generate HTML report for chip test comparison analysis
"""
import json
import os

with open(r'C:\Users\36201\WorkBuddy\2026-08-13-17-36-01\comparison_data.json', 'r', encoding='utf-8') as f:
    data = json.load(f)

sys1 = data['system1']
sys2 = data['system2']
comparison = data['comparison']

# Categorize and prepare data
categories_order = [
    'OS (Open/Short)', 'Leakage', 'IQ (Quiescent Current)', 'Resistance',
    'VBG (Bandgap)', 'IZTC', 'VREF', 'CLK (Clock)',
    'POR/Flag', 'Address/Enable', 'VBAT/Voltage', 'Charger/Converter', 'Other'
]

cat_data = {}
for cat in categories_order:
    items = data['categories'].get(cat, [])
    cat_items = [c for c in comparison if c['item'] in items]
    if cat_items:
        avg_rel = sum(c['rel_diff_pct'] for c in cat_items) / len(cat_items)
        max_rel = max(c['rel_diff_pct'] for c in cat_items)
        cat_data[cat] = {
            'count': len(cat_items),
            'avg_rel_diff': avg_rel,
            'max_rel_diff': max_rel,
            'items': cat_items
        }

# Top different items
top_diff = sorted(comparison, key=lambda x: x['rel_diff_pct'], reverse=True)[:30]

# Items with limit differences
limit_diff = [c for c in comparison if not c['limit_same'] and c['limit_l_1'] is not None and c['limit_l_2'] is not None]

# Items with small differences
small_diff = [c for c in comparison if c['rel_diff_pct'] < 1.0]

# Distribution of relative differences
diff_ranges = {
    '<1%': 0,
    '1-5%': 0,
    '5-20%': 0,
    '20-50%': 0,
    '50-100%': 0,
    '>100%': 0,
}
for c in comparison:
    r = c['rel_diff_pct']
    if r < 1: diff_ranges['<1%'] += 1
    elif r < 5: diff_ranges['1-5%'] += 1
    elif r < 20: diff_ranges['5-20%'] += 1
    elif r < 50: diff_ranges['20-50%'] += 1
    elif r < 100: diff_ranges['50-100%'] += 1
    else: diff_ranges['>100%'] += 1

# Build HTML
html = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>芯片测试系统对比分析报告</title>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.1/dist/chart.umd.min.js"></script>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #f5f7fa; color: #333; line-height: 1.6; }}
  .container {{ max-width: 1400px; margin: 0 auto; padding: 24px; }}
  h1 {{ font-size: 28px; color: #1a1a2e; margin-bottom: 8px; }}
  h2 {{ font-size: 22px; color: #1a1a2e; margin: 32px 0 16px; padding-bottom: 8px; border-bottom: 2px solid #4a6cf7; }}
  h3 {{ font-size: 17px; color: #333; margin: 20px 0 10px; }}
  .subtitle {{ color: #666; font-size: 14px; margin-bottom: 24px; }}

  /* Summary cards */
  .summary-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; margin-bottom: 24px; }}
  .card {{ background: #fff; border-radius: 12px; padding: 20px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); }}
  .card-title {{ font-size: 13px; color: #888; text-transform: uppercase; letter-spacing: 0.5px; margin-bottom: 12px; }}
  .system-name {{ font-size: 18px; font-weight: 700; margin-bottom: 12px; }}
  .stat-row {{ display: flex; justify-content: space-between; padding: 4px 0; font-size: 14px; }}
  .stat-label {{ color: #666; }}
  .stat-value {{ font-weight: 600; }}

  .pass-rate {{ font-size: 32px; font-weight: 800; }}
  .pass-good {{ color: #00c853; }}
  .pass-bad {{ color: #ff3d00; }}

  /* Charts */
  .chart-container {{ background: #fff; border-radius: 12px; padding: 24px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); margin-bottom: 24px; }}
  .chart-row {{ display: grid; grid-template-columns: 1fr 1fr; gap: 24px; margin-bottom: 24px; }}
  @media (max-width: 900px) {{ .chart-row {{ grid-template-columns: 1fr; }} }}
  canvas {{ max-height: 350px; }}

  /* Tables */
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th {{ background: #4a6cf7; color: #fff; padding: 10px 8px; text-align: left; position: sticky; top: 0; }}
  td {{ padding: 8px; border-bottom: 1px solid #eee; }}
  tr:hover {{ background: #f8f9ff; }}
  .table-wrap {{ background: #fff; border-radius: 12px; padding: 16px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); overflow-x: auto; max-height: 500px; overflow-y: auto; margin-bottom: 24px; }}
  .num {{ text-align: right; font-family: 'Consolas', monospace; }}
  .diff-high {{ color: #ff3d00; font-weight: 700; }}
  .diff-mid {{ color: #ff9800; }}
  .diff-low {{ color: #00c853; }}

  /* Category bars */
  .cat-bar-container {{ background: #fff; border-radius: 12px; padding: 24px; box-shadow: 0 2px 8px rgba(0,0,0,0.06); margin-bottom: 24px; }}
  .cat-bar {{ display: flex; align-items: center; margin-bottom: 10px; gap: 12px; }}
  .cat-label {{ width: 180px; font-size: 13px; font-weight: 600; text-align: right; }}
  .cat-bar-track {{ flex: 1; height: 24px; background: #f0f0f0; border-radius: 12px; overflow: hidden; position: relative; }}
  .cat-bar-fill {{ height: 100%; border-radius: 12px; display: flex; align-items: center; padding-left: 8px; color: #fff; font-size: 11px; font-weight: 600; transition: width 0.5s; }}
  .cat-count {{ width: 60px; font-size: 13px; color: #666; }}

  /* Insight box */
  .insight {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); color: #fff; border-radius: 12px; padding: 24px; margin-bottom: 24px; }}
  .insight h3 {{ color: #fff; margin-top: 0; }}
  .insight ul {{ list-style: none; padding: 0; }}
  .insight li {{ padding: 6px 0; padding-left: 24px; position: relative; }}
  .insight li::before {{ content: '→'; position: absolute; left: 0; }}

  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 11px; font-weight: 600; }}
  .badge-red {{ background: #ffebee; color: #c62828; }}
  .badge-orange {{ background: #fff3e0; color: #e65100; }}
  .badge-green {{ background: #e8f5e9; color: #2e7d32; }}
  .badge-blue {{ background: #e3f2fd; color: #1565c0; }}

  .footer {{ text-align: center; color: #999; font-size: 12px; padding: 24px 0; }}
</style>
</head>
<body>
<div class="container">

<h1>芯片测试系统对比分析报告</h1>
<p class="subtitle">SY6541 芯片 | MTS2000 vs STS8300 | 生成时间：2026-08-13</p>

<!-- Summary Cards -->
<div class="summary-grid">
  <div class="card">
    <div class="card-title">测试系统 1</div>
    <div class="system-name">MTS2000</div>
    <div class="stat-row"><span class="stat-label">测试日期</span><span class="stat-value">2026-08-13</span></div>
    <div class="stat-row"><span class="stat-label">测试数量</span><span class="stat-value">{sys1['total']} 颗</span></div>
    <div class="stat-row"><span class="stat-label">通过</span><span class="stat-value pass-good">{sys1['pass']} 颗</span></div>
    <div class="stat-row"><span class="stat-label">失败</span><span class="stat-value pass-bad">{sys1['fail']} 颗</span></div>
    <div class="stat-row"><span class="stat-label">良率</span><span class="stat-value pass {'pass-good' if sys1['pass_rate']>=90 else 'pass-bad'}">{sys1['pass_rate']:.1f}%</span></div>
    <div class="stat-row"><span class="stat-label">平均测试时间</span><span class="stat-value">{sys1['avg_test_time']:.0f} ms</span></div>
    <div class="stat-row"><span class="stat-label">测试项数</span><span class="stat-value">{sys1['test_item_count']}</span></div>
  </div>

  <div class="card">
    <div class="card-title">测试系统 2</div>
    <div class="system-name">STS8300</div>
    <div class="stat-row"><span class="stat-label">测试日期</span><span class="stat-value">2025-11-28</span></div>
    <div class="stat-row"><span class="stat-label">测试数量</span><span class="stat-value">{sys2['total']} 颗</span></div>
    <div class="stat-row"><span class="stat-label">通过</span><span class="stat-value pass-good">{sys2['pass']} 颗</span></div>
    <div class="stat-row"><span class="stat-label">失败</span><span class="stat-value pass-bad">{sys2['fail']} 颗</span></div>
    <div class="stat-row"><span class="stat-label">良率</span><span class="stat-value pass {'pass-good' if sys2['pass_rate']>=90 else 'pass-bad'}">{sys2['pass_rate']:.1f}%</span></div>
    <div class="stat-row"><span class="stat-label">平均测试时间</span><span class="stat-value">{sys2['avg_test_time']:.0f} ms</span></div>
    <div class="stat-row"><span class="stat-label">测试项数</span><span class="stat-value">{sys2['test_item_count']}</span></div>
  </div>

  <div class="card">
    <div class="card-title">关键差异对比</div>
    <div class="system-name">差异概览</div>
    <div class="stat-row"><span class="stat-label">共有测试项</span><span class="stat-value">{data['common_items']} 项</span></div>
    <div class="stat-row"><span class="stat-label">MTS2000 独有</span><span class="stat-value">{sys1['test_item_count'] - data['common_items']} 项</span></div>
    <div class="stat-row"><span class="stat-label">STS8300 独有</span><span class="stat-value">{sys2['test_item_count'] - data['common_items']} 项</span></div>
    <div class="stat-row"><span class="stat-label">限值不同项</span><span class="stat-value"><span class="badge badge-orange">{len(limit_diff)} 项</span></span></div>
    <div class="stat-row"><span class="stat-label">差异 &lt; 1% 项</span><span class="stat-value"><span class="badge badge-green">{len(small_diff)} 项</span></span></div>
    <div class="stat-row"><span class="stat-label">差异 &gt; 100% 项</span><span class="stat-value"><span class="badge badge-red">{diff_ranges['>100%']} 项</span></span></div>
  </div>
</div>

<!-- Insight Box -->
<div class="insight">
  <h3>核心发现</h3>
  <ul>
    <li><b>良率差异显著：</b>MTS2000 良率 {sys1['pass_rate']:.1f}%，STS8300 良率 {sys2['pass_rate']:.1f}%，相差 {abs(sys1['pass_rate']-sys2['pass_rate']):.1f} 个百分点。STS8300 全部通过，MTS2000 有 {sys1['fail']} 颗失败</li>
    <li><b>测试效率：</b>MTS2000 平均 {sys1['avg_test_time']:.0f}ms/颗，STS8300 平均 {sys2['avg_test_time']:.0f}ms/颗，MTS2000 快约 {((sys2['avg_test_time']-sys1['avg_test_time'])/sys2['avg_test_time']*100):.1f}%</li>
    <li><b>Leakage 类测试差异最大：</b>平均相对差异达 1250.7%，MTS2000 测得的漏电流普遍高于 STS8300，可能与测试硬件/布局有关</li>
    <li><b>90 项测试限值不同：</b>主要集中在 flag/mask/stat 类数字量测试项，MTS2000 限值 [0,10] 对应 STS8300 限值 [0.5,1.5]，属于判定逻辑差异</li>
    <li><b>OS（开短路）测试一致性较好：</b>94 项 OS 测试平均差异仅 1.9%，两套系统在此类测试上匹配度高</li>
    <li><b>447 项测试差异小于 1%：</b>占比 56.2%，说明大部分测试项两套系统测量结果高度一致</li>
  </ul>
</div>

<!-- Charts -->
<h2>可视化分析</h2>

<div class="chart-row">
  <div class="chart-container">
    <h3>良率对比</h3>
    <canvas id="passRateChart"></canvas>
  </div>
  <div class="chart-container">
    <h3>平均测试时间对比 (ms)</h3>
    <canvas id="testTimeChart"></canvas>
  </div>
</div>

<div class="chart-container">
  <h3>测试项相对差异分布</h3>
  <canvas id="diffDistChart"></canvas>
</div>

<div class="chart-container">
  <h3>各测试类别平均相对差异</h3>
  <canvas id="categoryChart"></canvas>
</div>

<!-- Category bars -->
<h2>测试项分类差异</h2>
<div class="cat-bar-container">
  <p style="margin-bottom:16px; color:#666; font-size:13px;">按测试类别统计平均相对差异（对数刻度，数值越小代表一致性越好）</p>
"""

for cat in categories_order:
    if cat in cat_data:
        cd = cat_data[cat]
        # Use log scale for bar width
        import math
        bar_pct = min(cd['avg_rel_diff'], 100) if cd['avg_rel_diff'] < 100 else 100
        if cd['avg_rel_diff'] > 100:
            color = '#e53935'
        elif cd['avg_rel_diff'] > 20:
            color = '#fb8c00'
        elif cd['avg_rel_diff'] > 5:
            color = '#fdd835'
        else:
            color = '#43a047'
        html += f"""
    <div class="cat-bar">
      <div class="cat-label">{cat}</div>
      <div class="cat-bar-track">
        <div class="cat-bar-fill" style="width:{bar_pct}%; background:{color};">
          {cd['avg_rel_diff']:.1f}%
        </div>
      </div>
      <div class="cat-count">{cd['count']}项</div>
    </div>
"""

html += f"""
</div>

<!-- Top different items table -->
<h2>差异最大的测试项 TOP 30</h2>
<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th>#</th>
        <th>测试项</th>
        <th>单位</th>
        <th class="num">MTS2000 均值</th>
        <th class="num">STS8300 均值</th>
        <th class="num">差值</th>
        <th class="num">相对差异%</th>
        <th>差异等级</th>
      </tr>
    </thead>
    <tbody>
"""

for i, c in enumerate(top_diff, 1):
    diff_class = 'diff-high' if c['rel_diff_pct'] > 100 else ('diff-mid' if c['rel_diff_pct'] > 10 else 'diff-low')
    badge_class = 'badge-red' if c['rel_diff_pct'] > 100 else ('badge-orange' if c['rel_diff_pct'] > 10 else 'badge-green')
    badge_text = '极大' if c['rel_diff_pct'] > 100 else ('较大' if c['rel_diff_pct'] > 10 else '较小')
    html += f"""
      <tr>
        <td>{i}</td>
        <td style="font-family:monospace; font-size:12px;">{c['item']}</td>
        <td>{c['unit']}</td>
        <td class="num">{c['sys1_mean']:.6f}</td>
        <td class="num">{c['sys2_mean']:.6f}</td>
        <td class="num {diff_class}">{c['mean_diff']:.6f}</td>
        <td class="num {diff_class}">{c['rel_diff_pct']:.1f}%</td>
        <td><span class="badge {badge_class}">{badge_text}</span></td>
      </tr>
"""

html += f"""
    </tbody>
  </table>
</div>

<!-- Limit differences -->
<h2>测试限值差异项 ({len(limit_diff)}项)</h2>
<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th>#</th>
        <th>测试项</th>
        <th>单位</th>
        <th class="num">MTS2000 下限</th>
        <th class="num">MTS2000 上限</th>
        <th class="num">STS8300 下限</th>
        <th class="num">STS8300 上限</th>
        <th>差异说明</th>
      </tr>
    </thead>
    <tbody>
"""

for i, c in enumerate(limit_diff, 1):
    ll1, lu1 = c['limit_l_1'], c['limit_u_1']
    ll2, lu2 = c['limit_l_2'], c['limit_u_2']
    # Categorize the type of difference
    if lu1 == 10.0 or lu1 == 10.1:
        diff_note = '<span class="badge badge-blue">数字量判定逻辑差异</span>'
    elif abs(lu1 - lu2) / max(abs(lu1), abs(lu2), 0.001) < 0.1 and abs(ll1 - ll2) / max(abs(ll1), abs(ll2), 0.001) < 0.1:
        diff_note = '<span class="badge badge-green">微小差异</span>'
    else:
        diff_note = '<span class="badge badge-orange">限值范围不同</span>'
    html += f"""
      <tr>
        <td>{i}</td>
        <td style="font-family:monospace; font-size:12px;">{c['item']}</td>
        <td>{c['unit']}</td>
        <td class="num">{ll1}</td>
        <td class="num">{lu1}</td>
        <td class="num">{ll2}</td>
        <td class="num">{lu2}</td>
        <td>{diff_note}</td>
      </tr>
"""

html += f"""
    </tbody>
  </table>
</div>

<!-- Most consistent items -->
<h2>一致性最好的测试项 TOP 20（差异&lt;1%）</h2>
<div class="table-wrap">
  <table>
    <thead>
      <tr>
        <th>#</th>
        <th>测试项</th>
        <th>单位</th>
        <th class="num">MTS2000 均值</th>
        <th class="num">STS8300 均值</th>
        <th class="num">差值</th>
        <th class="num">相对差异%</th>
      </tr>
    </thead>
    <tbody>
"""

consistent_items = sorted(small_diff, key=lambda x: x['rel_diff_pct'])[:20]
for i, c in enumerate(consistent_items, 1):
    html += f"""
      <tr>
        <td>{i}</td>
        <td style="font-family:monospace; font-size:12px;">{c['item']}</td>
        <td>{c['unit']}</td>
        <td class="num">{c['sys1_mean']:.6f}</td>
        <td class="num">{c['sys2_mean']:.6f}</td>
        <td class="num diff-low">{c['mean_diff']:.6f}</td>
        <td class="num diff-low">{c['rel_diff_pct']:.2f}%</td>
      </tr>
"""

html += """
    </tbody>
  </table>
</div>

<h2>结论与建议</h2>
<div class="card" style="padding:28px;">
  <h3>1. 整体一致性评估</h3>
  <p style="margin-bottom:16px; color:#555;">
    两套测试系统共有 <b>795</b> 项相同测试项，其中 <b>447 项（56.2%）</b>差异小于1%，说明<b>大部分测试项的测量结果高度一致</b>。
    特别是 OS（开短路）、电阻（Resistance）、地址/使能（Address/Enable）类测试，平均差异均在 2% 以内，两套系统在这些基础测试上具备良好的匹配度。
  </p>

  <h3>2. 主要差异来源</h3>
  <ul style="margin-bottom:16px; color:#555; padding-left:20px;">
    <li><b>Leakage（漏电流）类测试差异最大：</b>76 项 Leakage 测试平均相对差异达 1250.7%，MTS2000 测量值普遍高于 STS8300。这可能与两套系统的测试硬件板（PMU/器件连接方式）、寄生电容/电阻、测量分辨率或量程设置不同有关。</li>
    <li><b>VBG/IZTC/VREF 修调类测试差异较大：</b>这类测试涉及 trim 后的精度验证，差异可能来自 trim 算法实现或测量条件设置的不同。</li>
    <li><b>90 项测试限值不同：</b>其中大部分是 flag/mask/stat 类数字量测试项，MTS2000 使用 [0,10] 的宽限值，STS8300 使用 [0.5,1.5] 的窄限值，属于<b>判定逻辑差异而非物理量差异</b>。另有一些模拟量限值（如 OCP 电流限值、OVP 电压阈值）存在细微调整。</li>
  </ul>

  <h3>3. 良率差异分析</h3>
  <p style="margin-bottom:16px; color:#555;">
    MTS2000 良率 <b>83.3%</b>（25 Pass / 5 Fail），STS8300 良率 <b>100%</b>（30 Pass / 0 Fail）。
    良率差异可能原因：
  </p>
  <ul style="margin-bottom:16px; color:#555; padding-left:20px;">
    <li>测试芯片批次不同（MTS2000: 2026-08-13，STS8300: 2025-11-28），可能不是同一批芯片</li>
    <li>MTS2000 的 Leakage 测量值偏高，可能导致部分芯片因漏电流超限而误判为 Fail</li>
    <li>部分测试项限值不同，判定标准不一致</li>
  </ul>

  <h3>4. 建议</h3>
  <ul style="color:#555; padding-left:20px;">
    <li><b>对齐 Leakage 测试条件：</b>检查两套系统的 PMU 量程、测量时间、连接方式，确保硬件配置一致后再做对比</li>
    <li><b>统一限值标准：</b>对 90 项限值不同的测试项进行评审，确认是系统实现差异还是规格变更</li>
    <li><b>使用同批次芯片验证：</b>使用同一批芯片在两套系统上交叉测试，排除芯片批次差异的影响</li>
    <li><b>关注 MTS2000 的 Fail 项：</b>分析 5 颗 Fail 芯片的具体失败测试项，确认是否为系统误判</li>
    <li><b>Correlation Study：</b>对一致性好的 447 项测试建立 baseline，作为后续系统匹配的参考</li>
  </ul>
</div>

<div class="footer">
  芯片测试系统对比分析报告 | 数据来源：MTS2000 (SY6541WXS) & STS8300 (GV41C) | 自动生成
</div>

</div>

<script>
// Chart.js global defaults
Chart.defaults.font.family = '-apple-system, BlinkMacSystemFont, sans-serif';
Chart.defaults.color = '#666';

// 1. Pass Rate Chart
new Chart(document.getElementById('passRateChart'), {
  type: 'bar',
  data: {
    labels: ['MTS2000', 'STS8300'],
    datasets: [{
      label: '良率 (%)',
      data: [""" + f"{sys1['pass_rate']:.1f}" + """, """ + f"{sys2['pass_rate']:.1f}" + """],
      backgroundColor: ['rgba(255, 61, 0, 0.7)', 'rgba(0, 200, 83, 0.7)'],
      borderColor: ['rgba(255, 61, 0, 1)', 'rgba(0, 200, 83, 1)'],
      borderWidth: 2,
      borderRadius: 8,
    }]
  },
  options: {
    responsive: true,
    plugins: {
      legend: { display: false },
      tooltip: { callbacks: { label: (c) => c.raw + '%' } }
    },
    scales: { y: { beginAtZero: true, max: 105, ticks: { callback: (v) => v + '%' } } }
  }
});

// 2. Test Time Chart
new Chart(document.getElementById('testTimeChart'), {
  type: 'bar',
  data: {
    labels: ['MTS2000', 'STS8300'],
    datasets: [{
      label: '平均测试时间 (ms)',
      data: [""" + f"{sys1['avg_test_time']:.0f}" + """, """ + f"{sys2['avg_test_time']:.0f}" + """],
      backgroundColor: ['rgba(74, 108, 247, 0.7)', 'rgba(255, 152, 0, 0.7)'],
      borderColor: ['rgba(74, 108, 247, 1)', 'rgba(255, 152, 0, 1)'],
      borderWidth: 2,
      borderRadius: 8,
    }]
  },
  options: {
    responsive: true,
    plugins: { legend: { display: false } },
    scales: { y: { beginAtZero: true, ticks: { callback: (v) => v + 'ms' } } }
  }
});

// 3. Diff Distribution Chart
new Chart(document.getElementById('diffDistChart'), {
  type: 'bar',
  data: {
    labels: ['<1%', '1-5%', '5-20%', '20-50%', '50-100%', '>100%'],
    datasets: [{
      label: '测试项数量',
      data: [""" + f"{diff_ranges['<1%']}" + """, """ + f"{diff_ranges['1-5%']}" + """, """ + f"{diff_ranges['5-20%']}" + """, """ + f"{diff_ranges['20-50%']}" + """, """ + f"{diff_ranges['50-100%']}" + """, """ + f"{diff_ranges['>100%']}" + """],
      backgroundColor: ['rgba(67, 160, 71, 0.7)', 'rgba(129, 199, 132, 0.7)', 'rgba(253, 216, 53, 0.7)', 'rgba(251, 140, 0, 0.7)', 'rgba(229, 57, 53, 0.7)', 'rgba(183, 28, 28, 0.7)'],
      borderColor: ['rgba(67, 160, 71, 1)', 'rgba(129, 199, 132, 1)', 'rgba(253, 216, 53, 1)', 'rgba(251, 140, 0, 1)', 'rgba(229, 57, 53, 1)', 'rgba(183, 28, 28, 1)'],
      borderWidth: 2,
      borderRadius: 6,
    }]
  },
  options: {
    responsive: true,
    plugins: {
      legend: { display: false },
      title: { display: true, text: '共 795 项共有测试项的相对差异分布', font: { size: 13 } }
    },
    scales: { y: { beginAtZero: true, title: { display: true, text: '测试项数量' } } }
  }
});

// 4. Category Chart
new Chart(document.getElementById('categoryChart'), {
  type: 'bar',
  data: {
    labels: [""" + ', '.join([f"'{cat}'" for cat in categories_order if cat in cat_data]) + """],
    datasets: [{
      label: '平均相对差异 (%)',
      data: [""" + ', '.join([f"{cat_data[cat]['avg_rel_diff']:.1f}" for cat in categories_order if cat in cat_data]) + """],
      backgroundColor: [""" + ', '.join([f"'rgba(229, 57, 53, 0.7)'" if cat_data[cat]['avg_rel_diff'] > 100 else f"'rgba(251, 140, 0, 0.7)'" if cat_data[cat]['avg_rel_diff'] > 20 else f"'rgba(253, 216, 53, 0.7)'" if cat_data[cat]['avg_rel_diff'] > 5 else f"'rgba(67, 160, 71, 0.7)'" for cat in categories_order if cat in cat_data]) + """],
      borderWidth: 2,
      borderRadius: 6,
    }]
  },
  options: {
    indexAxis: 'y',
    responsive: true,
    plugins: { legend: { display: false } },
    scales: {
      x: { type: 'logarithmic', title: { display: true, text: '平均相对差异 % (对数刻度)' } }
    }
  }
});
</script>
</body>
</html>
"""

output_path = r'C:\Users\36201\WorkBuddy\2026-08-13-17-36-01\chip_test_comparison_report.html'
with open(output_path, 'w', encoding='utf-8') as f:
    f.write(html)

print(f"Report generated: {output_path}")
