# DEM → STL v7 批处理版

先按仓库 README 创建并激活 `.venv-gui`，从仓库根目录执行命令。GUI 不读取这里的手工配置。源码版默认关闭 Logo；需要时设 `use_logo=True` 并填写自己有权使用的 PNG 路径。

v7 完整保留 v6 的双边滤波、C（Balanced）自适应网格、平顶/随形 Logo、
流体布尔融合和标准 3MF 输出，只新增批处理编排功能。

## 最常用配置

编辑 `dem_to_hollow_stl_v7.py` 顶部：

```python
"input_tif": r"dem",
"output_dir": r"output_v7",
"output_stl": None,
"batch_recursive": False,
"batch_continue_on_error": True,

"length_mm": 100.0,
"width_mm": 100.0,

# 每个 DEM 按视觉地貌独立选择高度
"z_mode": "target_height",
"relief_height_mode": "auto_visual",
"minimum_relief_height_mm": 6.0,
"maximum_relief_height_mm": 16.0,
"relief_height_search_step_mm": 0.5,
```

- `input_tif` 是目录时，处理其中全部 `.tif` 和 `.tiff`。
- `batch_recursive=False` 只扫描第一层；改为 `True` 会扫描子目录。
- `batch_continue_on_error=True` 会记录失败文件并继续下一项。
- 目录模式下 `output_stl` 会被忽略，以免文件互相覆盖。

## 自动高度模式

- `manual`：所有文件使用 `target_relief_height_mm`。
- `auto_printability`：以控制层片宽度为主要目标，缓坡可能被提高。
- `auto_visual`：批处理推荐；大面积平缓 DEM 趋向较低高度，坑缘、中央峰、
  月海边界和密集山地趋向较高高度。

`auto_visual` 会在统一参考高度下统计平坦比例、显著边缘覆盖率和多尺度局部
起伏，再将结果限制在 `minimum_relief_height_mm` 与
`maximum_relief_height_mm` 之间，并按 `relief_height_search_step_mm` 取整。
每个文件的分析依据和最终高度都会写入控制台、分析 JSON 和
`batch_report.json`。

顶部配置区提供详细的校准说明。最常调整的是：

- `visual_flat_slope_threshold` 增大：更多地形视为平缓，推荐高度降低。
- `visual_edge_slope_threshold` 减小：月海边缘等中等坡度结构更受重视。
- `visual_detail_scale_mm` 减小：更关注小型环形山；增大则关注宽阔山体。
- 三个 `visual_weight_*`：分别控制非平坦面积、显著边缘和局部起伏的权重。

## 自动文件名

规则：

```text
原始 DEM 文件名_成品长x成品宽_print_aware.stl
```

例如：

```text
5.克拉维斯环形山群_100x100_print_aware.stl
```

对应的 `.3mf` 和 `_v7_report` 分析目录使用相同文件名前缀。

## 运行

```bash
python dem_to_hollow_stl_v7.py
```

控制台会显示当前文件序号、总数、百分比、单文件耗时、累计耗时和成功/失败数量。
整批结束后生成：

```text
output_v7/batch_report.json
```

报告包含每个文件的输入输出路径、三角形数量、文件大小、耗时或错误信息。

## 单文件兼容

`input_tif` 也可以继续指定单个文件。`output_stl=None` 时采用同样的自动命名规则；
如果填写了明确的 `output_stl`，单文件模式会尊重该文件名。
