# chip-test-correlation

芯片测试数据相关性分析工具 —— 对比两套测试系统 **MTS2000** 与 **STS8300**（SY6541 项目）的逐颗（per-chip）测试结果。

## 功能
- 解析两套测试系统的 CSV（自动检测表头 / Unit / LimitL / LimitU 行）。
- 按 PART_ID 逐颗配对，计算每颗芯片的差值、相对 spec 窗口的偏差。
- 三种图表模式：差值散点、偏差% 散点、双平台对比点线图。
- 汇总表（标红规则：均值超限 / 最大偏差超限）+ Excel 导出。
- 支持 Tkinter GUI 与命令行两种模式。

## 用法
```bash
# 命令行
python chip_test_correlation.py --mts <MTS_csv> --sts <STS_csv> --output ./out

# 或启动 GUI
python chip_test_correlation.py
```

## 主要文件
- `chip_test_correlation.py`：核心解析 / 分析 / 绘图 / GUI / 导出主脚本。
- `analyze.py`、`detail_analysis.py`、`generate_report.py`：配套分析与报告脚本。
- `comparison_data.json`、`detail_comparison.json`：分析结果数据。
- `chip_test_comparison_report.html`、`chip_test_detail_comparison.html`：HTML 报告。
