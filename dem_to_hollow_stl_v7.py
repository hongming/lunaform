"""
月球 DEM -> 打印感知的闭合地形 STL / 批处理与分析报告（v7）

一、用途
--------
把 GeoTIFF DEM 转换成适合 FDM 打印的月面浮雕。正式模式默认使用双边滤波：

* 月海、坑底等缓变区域：抑制 DEM 噪声和无法打印的细碎纹理。
* 环形山坑缘、中央峰、月谷和断崖：尽量保留明显的高程突变。

输出的是单一、闭合、流形的“实心几何体”。这不代表必须 100% 填充；
实际耗材应在 Bambu Studio 中用稀疏填充控制。

二、首次安装
------------
在本脚本所在目录执行：

    venv/bin/python -m pip install -r requirements-v7.txt

三、日常使用
------------
1. 修改下方 CONFIG：
   * input_tif：可以是单个 GeoTIFF，也可以是包含多个 .tif/.tiff 的目录。
   * output_dir：批处理结果目录。
   * profile：0.4 mm 喷嘴用 balanced；0.2 mm 喷嘴用 fine。
   * length_mm / width_mm：成品平面尺寸。
   * relief_height_mode：选择固定高度、打印优先自动高度或视觉优先自动高度。
   * base_thickness_mm：底板厚度。
   * Logo 参数：尺寸、位置、旋转和凸起高度。
2. 保持正式模式：

       "research_mode": False
       "surface_filter": "bilateral"

3. 运行：

       venv/bin/python dem_to_hollow_stl_v7.py

目录模式会逐个处理所有 GeoTIFF，并显示 `[当前/总数]`、百分比、单文件耗时、
累计耗时和成功/失败汇总。默认文件名为：

    原始文件名_成品长x成品宽_print_aware.stl

例如：

    5.克拉维斯环形山群_158x158_print_aware.stl

4. 高度运行模式：

   * 每个文件统一使用固定高度：

         "relief_height_mode": "manual"
         "target_relief_height_mm": 10.0

   * 每个 DEM 按层片可打印性独立选高度：

         "relief_height_mode": "auto_printability"

   * 每个 DEM 按视觉地貌独立选高度（批处理推荐）：

         "relief_height_mode": "auto_visual"

     `auto_visual` 会让大面积平缓地形趋向较低高度，让坑缘、中央峰、月海
     边界和密集山地趋向较高高度。最终结果始终限制在
     minimum_relief_height_mm 与 maximum_relief_height_mm 之间。

5. 把输出 STL 导入 Bambu Studio。建议先尝试 0.4 mm 喷嘴、变量层高、
   3 道墙和 6%～10% Gyroid/Adaptive Cubic 填充。

四、Research 模式
----------------
把 research_mode 改为 True 后，脚本会自动生成：

* gaussian：普通高斯平滑对照组；
* bilateral：正式推荐的双边滤波组；
* error_budget：在误差阈值内自动选择较粗网格的实验组；
* JSON、CSV 和 Markdown 对比报告。

Research 模式用于技术比较，不是日常批量生成的默认方式。

五、v7 第一阶段的主要处理流程
--------------------
NoData 修复 -> 抗混叠面积重采样 -> 单像素异常点过滤 -> 双边滤波
-> 打印层片风险预测 -> 自动浮雕高度建议 -> 最终 Z 高度映射
-> 闭合地形实体 -> PNG Logo 轮廓生成 -> Logo/地形布尔并集
-> 流形 STL + JSON/PNG 打印分析报告。

重要说明：
* v7 不会通过“高度取整”把连续 DEM 主动变成台阶。
* 自动高度模式只在配置给定的上下限内选择高度。
* 层片预测用于比较方案，不等同于切片器的完整运动仿真。
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
import struct
import time
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

import cv2
import manifold3d as manifold
import numpy as np
import rasterio
import trimesh
from rasterio.enums import Resampling
from rasterio.fill import fillnodata
from shapely.geometry import GeometryCollection, MultiPolygon, Polygon
from shapely.ops import unary_union


# ============================================================
# 推荐预设
# ============================================================
#
# balanced:
#   面向 0.4 mm 喷嘴。网格明显更小，通常是优先选择。
# fine:
#   面向 0.2 mm 喷嘴。保留更多小型月面结构，但切片和打印更慢。
#
PROFILES = {
    "balanced": {
        "xy_resolution_mm": 0.36,
        "surface_smoothing_mm": 0.18,
    },
    "fine": {
        "xy_resolution_mm": 0.22,
        "surface_smoothing_mm": 0.11,
    },
}


# ============================================================
# 配置区
# ============================================================
CONFIG = {
    # ========================================================
    # 1. 输入、输出与成品尺寸
    # ========================================================
    # 可以指定单个 .tif/.tiff 文件，也可以直接指定一个目录。
    # 目录模式会处理其中所有 GeoTIFF；是否搜索子目录由 batch_recursive 控制。
    #"input_tif": r"dem",  
      "input_tif": r"dem/test.tif",
    # 所有自动命名的 STL、3MF 和分析报告都写到这个目录。
    "output_dir": r"output_v7",

    # 单文件模式下可在这里指定完整文件名；None 时也使用自动命名规则。
    # 目录批处理模式始终忽略此项，防止多个 DEM 相互覆盖。
    "output_stl": None,

    # False：只处理 input_tif 目录的第一层；True：同时搜索所有子目录。
    "batch_recursive": False,

    # True：某个文件失败后记录错误并继续；False：遇到第一个错误立即停止。
    "batch_continue_on_error": True,

    # 同时输出带明确毫米单位和生成参数元数据的标准 3MF。
    "write_3mf": True,
    # None 时自动使用与 STL 相同的文件名，仅扩展名改为 .3mf。
    "output_3mf": None,

    # balanced = 0.4 mm 喷嘴推荐；fine = 0.2 mm 喷嘴精细模式。
    # 预设只决定默认 XY 网格间距和平滑尺度，下面仍可手动覆盖。
    "profile": "balanced",

    # 成品 XY 尺寸，单位 mm
    "length_mm": 208.0, #158.0,
    "width_mm": 208.0, #158.0,

    # True: X/Y 分别缩放并铺满指定尺寸
    # False: 保持 DEM 原始长宽比并居中
    "force_fit_size": False,

    # ========================================================
    # 2. Z 轴表现与底板
    # ========================================================
    # Z 轴控制模式：
    # "target_height": 直接指定最低点到最高点的最终浮雕高度（推荐）
    # "exaggeration":  按真实水平比例乘以 z_exaggeration
    "z_mode": "target_height",
    "target_relief_height_mm": 15,
    "z_exaggeration": 3,

    # v7：浮雕高度选择方式（目录批处理时每个 DEM 都会独立计算）。
    # "manual"：所有文件都使用 target_relief_height_mm。
    # "auto_printability"：主要抑制可见层片；缓坡可能因此被选得较高。
    # "auto_visual"：综合平坦比例、坑缘/断崖、局部起伏和层片风险，
    #                  平缓地形趋向较低，显著地貌趋向较高（批处理推荐）。
    # 无论选择哪种方式，报告都会给出科学/平衡/展示三档建议。
    #"relief_height_mode": "auto_visual",
    "relief_height_mode": "manual",
    "minimum_relief_height_mm": 6.0,
    "maximum_relief_height_mm": 16.0,
    "relief_height_search_step_mm": 0.5,

    # 希望至少 target_surface_coverage 比例的有效坡面，其理论台阶宽度
    # 不大于 target_terrace_width_mm。该指标用于选择“打印平衡推荐”。
    "target_terrace_width_mm": 0.8,
    "target_surface_coverage": 0.90,

    # --------------------------------------------------------
    # auto_visual 的视觉判定参数
    # --------------------------------------------------------
    # 所有 DEM 先在这个统一参考高度下比较地貌，避免“候选高度越高，评分也
    # 自动越高”的循环。一般保持 10 mm；它不是最终输出高度。
    "visual_reference_height_mm": 10.0,

    # 参考模型局部坡度低于 0.08（Z/XY=8%）视为视觉平缓区域。
    # 增大：更多区域被视为平坦，推荐高度整体降低。
    # 减小：弱缓坡也被当作有效地貌，推荐高度整体升高。
    "visual_flat_slope_threshold": 0.08,

    # 达到 0.15 的坡度视为明显坑缘、断崖或峰体边缘。
    # 减小会提高月海边缘等中等坡度结构的权重。
    "visual_edge_slope_threshold": 0.15,

    # 当显著边缘约占画面 8% 时，边缘“面积分”达到满分。
    # 环形山很多时可适当降低；密集山地可适当提高。
    "visual_edge_target_fraction": 0.08,

    # 用该物理尺度分离局部起伏；以及局部起伏 P95 达到多少毫米时满分。
    # 减小 scale 会更关注小坑，增大则更关注宽阔山体和月海边界。
    "visual_detail_scale_mm": 3.0,
    "visual_detail_target_mm": 0.25,

    # 三类视觉信息的权重，程序会自动归一化，总和不必等于 1。
    "visual_weight_nonflat": 0.35,
    "visual_weight_edges": 0.45,
    "visual_weight_detail": 0.20,

    # 底板厚度。模型最低地形点位于 base_thickness_mm 之上。
    "base_thickness_mm": 0.8,

    # 可选高程裁切，单位与源 DEM 一致；不裁切填 None。
    "min_elevation": None,
    "max_elevation": None,

    # ========================================================
    # 3. XY 网格与月面滤波
    # ========================================================
    # 可覆盖预设。None 表示采用 PROFILES 中的值。
    # 不建议设置得远小于喷嘴直径，否则只会增大 STL 和切片负担。
    "xy_resolution_mm": None,
    "surface_smoothing_mm": None,

    # 先用 3x3 中值滤波移除单像素异常点。
    # 月球 DEM 通常可开启；若必须保留所有单像素尖峰则关闭。
    "remove_single_pixel_spikes": True,

    # 是否上下翻转，保持与 v4 相同的朝向。
    "flip_vertical": True,

    # 诊断阈值：输出网格比喷嘴线宽还密时给出提示。
    # balanced 对应常见 0.4 mm 喷嘴；fine 对应 0.2 mm 喷嘴。
    "nozzle_diameter_mm": 0.4,

    # 正式默认：双边滤波。
    # gaussian 会同时软化坑缘；none 会保留更多 DEM 噪声，仅供诊断。
    "surface_filter": "bilateral",

    # 双边滤波的两个核心参数：
    # spatial：在多大的模型平面范围内寻找邻居，单位 mm。
    # height：允许互相平滑的高差，占 DEM 总高差的比例。
    # 增大参数会更光滑；过大会开始削弱小型环形山。
    "bilateral_spatial_sigma_mm": 0.36,
    "bilateral_height_sigma_fraction": 0.015,

    # ========================================================
    # 4. v7 打印层片预测
    # ========================================================
    # 同时评估这些层高。第一个值是自动高度推荐的主要依据。
    "candidate_layer_heights_mm": [0.08, 0.12, 0.16],

    # 报告理论水平台阶宽度超过这些阈值的坡面比例。
    "terrace_warning_widths_mm": [0.5, 1.0, 2.0],

    # 排除数值上近乎完全水平的像素；真正水平面本身不会形成连续坡面层片。
    "terrace_minimum_slope": 1e-5,

    # JSON 和风险热图目录。None 时在 STL 同目录创建“文件名_v7_report”。
    "analysis_output_dir": None,

    # ========================================================
    # 5. 打印感知的局部 Z 增强（正式默认关闭）
    # ========================================================
    # 该功能不压平月海，而是在严格误差限制内增强原本只有少量打印层的
    # 中小尺度起伏。虹湾实体测试中基线观感更好，因此正式流程继续关闭；
    # 仅保留代码和报告能力用于后续研究。
    "local_relief_enhancement_enabled": False,

    # 用多大的模型空间尺度分离“整体地势”和“局部山峰/坑谷”。
    "local_relief_scale_mm": 3.0,

    # 局部细节最多放大多少倍，以及单点最多允许修改多少最终 Z 毫米。
    "local_relief_gain_max": 1.6,
    "local_relief_error_limit_mm": 0.30,

    # 坡度达到该值时完全退出增强，保护陡峭坑缘、中央峰和断崖。
    "local_relief_protection_slope": 0.25,

    # 小于多少个主要层高的局部起伏优先增强。
    "local_relief_target_layers": 4.0,

    # ========================================================
    # 6. 误差约束自适应网格（当前实验功能）
    # ========================================================
    # "regular"：Scientific 基线，严格保留规则 DEM 网格。
    # "error_bounded"：Balanced 默认。虹湾实体测试中 0.04 mm 平衡档
    # 比 0.02 mm 精细档更自然；后者保留过多弱小不规则面并出现三角折面。
    "mesh_mode": "error_bounded",

    # 自适应网格相对规则高度场允许的最大最终 Z 偏差。
    "mesh_max_z_error_mm": 0.040,

    # 一个自适应块在模型平面上的最大和最小边长。
    "mesh_min_cell_mm": 0.36,
    "mesh_max_cell_mm": 3.5,

    # 块内坡度变化超过该值时继续细分，保护坑缘和弱地形。
    "mesh_max_slope_change": 0.16,

    # ========================================================
    # 7. 小型 A/B 验证片
    # ========================================================
    "validation_mode": False,
    "validation_output_dir": r"validation_v7",
    # 100 mm 方形可在 P2S 平台上按 2×2 同时放置四个对比版本。
    "validation_size_mm": 100.0,

    # ========================================================
    # 8. Research 实验模式（日常生成保持 False）
    # ========================================================
    # True 时自动生成 gaussian / bilateral / error_budget 三个版本，
    # 并输出 JSON、CSV 对比报告。普通单文件生成时设为 False。
    "research_mode": False,
    "research_output_dir": r"research_v7_comparison",

    # 误差约束网格从细到粗测试这些物理间距。
    "error_budget_candidate_pitches_mm": [0.22, 0.28, 0.36, 0.45, 0.55],
    "error_budget_reference_pitch_mm": 0.18,
    "error_budget_p95_mm": 0.06,
    "error_budget_rim_p95_mm": 0.10,

    # ========================================================
    # 9. 角落 Logo
    # ========================================================
    # 直接从 PNG 生成 Logo，再与月面执行真正的布尔并集。
    "use_logo": False,
    "logo_png": r"logo.png",

    # 推荐按俯视画面方位使用：
    # bottom_left / bottom_right / top_left / top_right / center
    # 兼容旧名称：front=bottom，back=top。
    "logo_anchor": "top_left",
    "logo_margin_x_mm": 1.0,
    "logo_margin_y_mm": 1.0,

    # 绕 Logo 自身 XY 中心旋转。
    #"logo_rotation_deg": 0.0,
    "logo_rotation_deg": -20.0,

    # PNG 白色图案的目标宽度，以及高出覆盖区域最高月面的 Z 向高度。
    # 不生成圆形底牌，每一笔图案都直接延伸进月面并与主体融合。
    "logo_graphic_width_mm": 16.0,
    "logo_raise_height_mm": 0.5,

    # 是否让 Logo 顶面和底面跟随局部月面起伏：
    # False（默认、推荐）：采用 v5 风格的插入式实体。Logo 顶部保持为同一个
    # 水平面，底部延伸进覆盖区域的最低月面以下，再与主体做流体布尔并集。
    # True：采用 v7 随形方式。Logo 每一点相对当地月面的凸起和嵌入深度一致，
    # 因此 Logo 顶面也会复制月面起伏。
    "logo_follow_terrain": True,

    # 随形 Logo 三角网最大边长。None 时采用当前 DEM 的实际 XY 网格间距。
    "logo_conformal_mesh_pitch_mm": None,

    # 过滤 PNG 小噪点并简化小于喷嘴表达能力的轮廓锯齿。
    "logo_alpha_threshold": 1,
    "logo_min_area_px": 20.0,
    "logo_simplify_mm": 0.03,

    # 图案隐藏部分向覆盖区域最低月面以下继续延伸的深度。
    "logo_embed_depth_mm": 0.4,

    # True: cut a standard flat Logo pocket from the terrain and export the
    # Logo as a separate interchangeable insert STL. False preserves the
    # original Logo/terrain union behavior.
    "logo_modular": False,
    "logo_insert_thickness_mm": 2.0,
    "logo_insert_clearance_mm": 0.25,
    "logo_pocket_depth_mm": 2.5,
    "logo_magnet_holes": False,
}


STL_DTYPE = np.dtype(
    [
        ("normal", "<f4", (3,)),
        ("vectors", "<f4", (3, 3)),
        ("attr", "<u2"),
    ]
)


# ============================================================
# 配置解析与物理尺寸换算
# ============================================================
def resolved_config(config: dict) -> dict:
    """合并预设和用户配置，并进行尽可能早的参数检查。"""
    out = dict(config)
    profile_name = out.get("profile", "balanced")
    if profile_name not in PROFILES:
        raise ValueError(
            f"Unknown profile {profile_name!r}; choose from {tuple(PROFILES)}"
        )

    profile = PROFILES[profile_name]
    for key in ("xy_resolution_mm", "surface_smoothing_mm"):
        if out.get(key) is None:
            out[key] = profile[key]

    positive_keys = (
        "length_mm",
        "width_mm",
        "base_thickness_mm",
        "xy_resolution_mm",
        "nozzle_diameter_mm",
    )
    for key in positive_keys:
        if float(out[key]) <= 0:
            raise ValueError(f"{key} must be > 0")

    if float(out["surface_smoothing_mm"]) < 0:
        raise ValueError("surface_smoothing_mm must be >= 0")

    surface_filter = out.get("surface_filter", "gaussian")
    if surface_filter not in {"gaussian", "bilateral", "none"}:
        raise ValueError("surface_filter must be 'gaussian', 'bilateral', or 'none'")
    if float(out.get("bilateral_spatial_sigma_mm", 0.36)) <= 0:
        raise ValueError("bilateral_spatial_sigma_mm must be > 0")
    if float(out.get("bilateral_height_sigma_fraction", 0.015)) <= 0:
        raise ValueError("bilateral_height_sigma_fraction must be > 0")

    z_mode = out.get("z_mode", "target_height")
    if z_mode not in {"target_height", "exaggeration"}:
        raise ValueError("z_mode must be 'target_height' or 'exaggeration'")
    if z_mode == "target_height" and float(out["target_relief_height_mm"]) <= 0:
        raise ValueError("target_relief_height_mm must be > 0")
    if z_mode == "exaggeration" and float(out["z_exaggeration"]) <= 0:
        raise ValueError("z_exaggeration must be > 0")

    relief_height_mode = out.get("relief_height_mode", "manual")
    if relief_height_mode not in {
        "manual",
        "auto_printability",
        "auto_visual",
    }:
        raise ValueError(
            "relief_height_mode must be 'manual', 'auto_printability', "
            "or 'auto_visual'"
        )
    if (
        relief_height_mode in {"auto_printability", "auto_visual"}
        and z_mode != "target_height"
    ):
        raise ValueError(
            f"{relief_height_mode} requires z_mode='target_height'"
        )
    for key in (
        "minimum_relief_height_mm",
        "maximum_relief_height_mm",
        "relief_height_search_step_mm",
        "target_terrace_width_mm",
        "target_surface_coverage",
        "terrace_minimum_slope",
        "visual_reference_height_mm",
        "visual_flat_slope_threshold",
        "visual_edge_slope_threshold",
        "visual_edge_target_fraction",
        "visual_detail_scale_mm",
        "visual_detail_target_mm",
    ):
        if float(out[key]) <= 0:
            raise ValueError(f"{key} must be > 0")
    if (
        float(out["minimum_relief_height_mm"])
        > float(out["maximum_relief_height_mm"])
    ):
        raise ValueError(
            "minimum_relief_height_mm must be <= maximum_relief_height_mm"
        )
    if float(out["target_surface_coverage"]) > 1:
        raise ValueError("target_surface_coverage must be <= 1")
    if float(out["visual_edge_target_fraction"]) > 1:
        raise ValueError("visual_edge_target_fraction must be <= 1")
    visual_weights = [
        float(out[key])
        for key in (
            "visual_weight_nonflat",
            "visual_weight_edges",
            "visual_weight_detail",
        )
    ]
    if any(value < 0 for value in visual_weights) or sum(visual_weights) <= 0:
        raise ValueError("visual weights must be >= 0 and have a positive sum")
    for key in (
        "local_relief_scale_mm",
        "local_relief_gain_max",
        "local_relief_error_limit_mm",
        "local_relief_protection_slope",
        "local_relief_target_layers",
        "validation_size_mm",
    ):
        if float(out[key]) <= 0:
            raise ValueError(f"{key} must be > 0")
    if float(out["local_relief_gain_max"]) < 1:
        raise ValueError("local_relief_gain_max must be >= 1")
    mesh_mode = out.get("mesh_mode", "regular")
    if mesh_mode not in {"regular", "error_bounded"}:
        raise ValueError("mesh_mode must be 'regular' or 'error_bounded'")
    for key in (
        "mesh_max_z_error_mm",
        "mesh_min_cell_mm",
        "mesh_max_cell_mm",
        "mesh_max_slope_change",
    ):
        if float(out[key]) <= 0:
            raise ValueError(f"{key} must be > 0")
    if float(out["mesh_min_cell_mm"]) > float(out["mesh_max_cell_mm"]):
        raise ValueError("mesh_min_cell_mm must be <= mesh_max_cell_mm")

    layer_heights = [float(value) for value in out["candidate_layer_heights_mm"]]
    warning_widths = [float(value) for value in out["terrace_warning_widths_mm"]]
    if not layer_heights or any(value <= 0 for value in layer_heights):
        raise ValueError("candidate_layer_heights_mm must contain positive values")
    if not warning_widths or any(value <= 0 for value in warning_widths):
        raise ValueError("terrace_warning_widths_mm must contain positive values")
    out["candidate_layer_heights_mm"] = layer_heights
    out["terrace_warning_widths_mm"] = sorted(warning_widths)

    if out.get("use_logo", False):
        logo_path = Path(out["logo_png"])
        if not logo_path.is_file():
            raise FileNotFoundError(f"Logo PNG not found: {logo_path}")
        allowed_anchors = {
            "front_left",
            "front_right",
            "back_left",
            "back_right",
            "bottom_left",
            "bottom_right",
            "top_left",
            "top_right",
            "center",
        }
        if out.get("logo_anchor", "front_right") not in allowed_anchors:
            raise ValueError(
                f"logo_anchor must be one of {tuple(sorted(allowed_anchors))}"
            )
        for key in (
            "logo_graphic_width_mm",
            "logo_raise_height_mm",
        ):
            if float(out[key]) <= 0:
                raise ValueError(f"{key} must be > 0")
        if float(out.get("logo_simplify_mm", 0.03)) < 0:
            raise ValueError("logo_simplify_mm must be >= 0")
        embed = float(out.get("logo_embed_depth_mm", 0.4))
        if embed <= 0:
            raise ValueError("logo_embed_depth_mm must be > 0")
        if not isinstance(out.get("logo_follow_terrain", False), bool):
            raise ValueError("logo_follow_terrain must be True or False")
        conformal_pitch = out.get("logo_conformal_mesh_pitch_mm")
        if conformal_pitch is not None and float(conformal_pitch) <= 0:
            raise ValueError("logo_conformal_mesh_pitch_mm must be > 0 or None")

    return out


def output_geometry(
    source_rows: int,
    source_cols: int,
    pixel_x_m: float,
    pixel_y_m: float,
    length_mm: float,
    width_mm: float,
    force_fit_size: bool,
    requested_pitch_mm: float,
):
    """计算模型尺寸、输出栅格尺寸及实际网格间距。"""
    real_width_m = pixel_x_m * max(source_cols - 1, 1)
    real_height_m = pixel_y_m * max(source_rows - 1, 1)

    if force_fit_size:
        model_width_mm = length_mm
        model_height_mm = width_mm
        offset_x = 0.0
        offset_y = 0.0
    else:
        scale = min(length_mm / real_width_m, width_mm / real_height_m)
        model_width_mm = real_width_m * scale
        model_height_mm = real_height_m * scale
        offset_x = (length_mm - model_width_mm) / 2.0
        offset_y = (width_mm - model_height_mm) / 2.0

    cols = max(2, int(math.ceil(model_width_mm / requested_pitch_mm)) + 1)
    rows = max(2, int(math.ceil(model_height_mm / requested_pitch_mm)) + 1)

    # 不对 DEM 进行无意义上采样。
    cols = min(cols, source_cols)
    rows = min(rows, source_rows)

    pitch_x_mm = model_width_mm / (cols - 1)
    pitch_y_mm = model_height_mm / (rows - 1)

    return {
        "real_width_m": real_width_m,
        "real_height_m": real_height_m,
        "model_width_mm": model_width_mm,
        "model_height_mm": model_height_mm,
        "offset_x": offset_x,
        "offset_y": offset_y,
        "rows": rows,
        "cols": cols,
        "pitch_x_mm": pitch_x_mm,
        "pitch_y_mm": pitch_y_mm,
    }


# ============================================================
# DEM 读取、NoData 修复与抗混叠重采样
# ============================================================
def read_and_resample_dem(path: str, rows: int, cols: int) -> tuple[np.ndarray, dict]:
    """
    读取并以 average 重采样。

    average 在缩小 DEM 时相当于面积低通，比 v4 的固定步长抽点更不容易产生
    混叠、锯齿和偶然尖峰。
    """
    with rasterio.open(path) as src:
        source = src.read(1, masked=True).astype(np.float32)
        source_mask = np.ma.getmaskarray(source)
        source_data = np.asarray(source.filled(np.nan), dtype=np.float32)

        if np.all(source_mask):
            raise ValueError("DEM contains no valid elevation samples")

        if np.any(source_mask):
            valid = (~source_mask).astype(np.uint8)
            source_data = fillnodata(
                source_data,
                mask=valid,
                max_search_distance=max(source.shape),
                smoothing_iterations=0,
            ).astype(np.float32)

            # fillnodata 对极端孤立情况仍可能留下 NaN。
            median = float(np.nanmedian(source_data))
            source_data = np.nan_to_num(source_data, nan=median)

        # 用 MemoryFile 让 GDAL/rasterio 完成带抗混叠的面积重采样，同时保留
        # 月球 DEM 的投影和仿射信息。
        from rasterio.io import MemoryFile

        profile = src.profile.copy()
        profile.update(dtype="float32", count=1, nodata=None)
        with MemoryFile() as memfile:
            with memfile.open(**profile) as tmp:
                tmp.write(source_data, 1)
                dem = tmp.read(
                    1,
                    out_shape=(rows, cols),
                    resampling=Resampling.average,
                ).astype(np.float32)

        metadata = {
            "source_rows": src.height,
            "source_cols": src.width,
            "pixel_x_m": math.hypot(src.transform.a, src.transform.d),
            "pixel_y_m": math.hypot(src.transform.b, src.transform.e),
            "crs": str(src.crs),
        }

    return dem, metadata


# ============================================================
# 月面预处理：异常点过滤与特征保留滤波
# ============================================================
def median_filter_3x3(arr: np.ndarray) -> np.ndarray:
    """不依赖 scipy 的 3x3 中值滤波。"""
    padded = np.pad(arr, 1, mode="edge")
    windows = [
        padded[dy : dy + arr.shape[0], dx : dx + arr.shape[1]]
        for dy in range(3)
        for dx in range(3)
    ]
    return np.median(np.stack(windows, axis=0), axis=0).astype(np.float32)


def gaussian_kernel_1d(sigma_pixels: float) -> np.ndarray:
    if sigma_pixels <= 0:
        return np.array([1.0], dtype=np.float32)
    radius = max(1, int(math.ceil(3.0 * sigma_pixels)))
    x = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-(x * x) / (2.0 * sigma_pixels * sigma_pixels))
    kernel /= kernel.sum()
    return kernel.astype(np.float32)


def convolve_rows_edge(arr: np.ndarray, kernel: np.ndarray) -> np.ndarray:
    radius = len(kernel) // 2
    if radius == 0:
        return arr.copy()
    padded = np.pad(arr, ((0, 0), (radius, radius)), mode="edge")
    out = np.empty_like(arr, dtype=np.float32)
    for row in range(arr.shape[0]):
        out[row] = np.convolve(padded[row], kernel, mode="valid")
    return out


def gaussian_smooth_physical(
    arr: np.ndarray,
    sigma_mm: float,
    pitch_x_mm: float,
    pitch_y_mm: float,
) -> np.ndarray:
    """用模型毫米而不是滤波次数定义平滑强度。"""
    if sigma_mm <= 0:
        return arr.copy()

    kernel_x = gaussian_kernel_1d(sigma_mm / pitch_x_mm)
    kernel_y = gaussian_kernel_1d(sigma_mm / pitch_y_mm)
    out = convolve_rows_edge(arr, kernel_x)
    out = convolve_rows_edge(out.T, kernel_y).T
    return out.astype(np.float32)


def bilateral_smooth_physical(
    arr: np.ndarray,
    spatial_sigma_mm: float,
    height_sigma_fraction: float,
    pitch_x_mm: float,
    pitch_y_mm: float,
) -> np.ndarray:
    """
    对平缓区域降噪，同时尽量保留坑缘、山脊和断崖。

    sigmaSpace 使用输出模型像素，sigmaColor 使用 DEM 总高差，因此同一组
    参数可用于不同绝对高程和不同月面区域。
    """
    elevation_range = float(np.ptp(arr))
    if elevation_range <= 0:
        return arr.copy()
    mean_pitch = (pitch_x_mm + pitch_y_mm) / 2.0
    sigma_space_pixels = max(0.1, spatial_sigma_mm / mean_pitch)
    sigma_color = max(
        np.finfo(np.float32).eps,
        elevation_range * height_sigma_fraction,
    )
    return cv2.bilateralFilter(
        arr.astype(np.float32),
        d=0,
        sigmaColor=sigma_color,
        sigmaSpace=sigma_space_pixels,
        borderType=cv2.BORDER_REPLICATE,
    ).astype(np.float32)


def filter_dem_surface(
    dem: np.ndarray,
    config: dict,
    pitch_x_mm: float,
    pitch_y_mm: float,
) -> np.ndarray:
    method = config.get("surface_filter", "gaussian")
    if method == "none":
        return dem.copy()
    if method == "gaussian":
        return gaussian_smooth_physical(
            dem,
            sigma_mm=float(config["surface_smoothing_mm"]),
            pitch_x_mm=pitch_x_mm,
            pitch_y_mm=pitch_y_mm,
        )
    if method == "bilateral":
        return bilateral_smooth_physical(
            dem,
            spatial_sigma_mm=float(config["bilateral_spatial_sigma_mm"]),
            height_sigma_fraction=float(
                config["bilateral_height_sigma_fraction"]
            ),
            pitch_x_mm=pitch_x_mm,
            pitch_y_mm=pitch_y_mm,
        )
    raise ValueError(f"Unsupported surface_filter: {method}")


# ============================================================
# v7 打印层片预测与自动浮雕高度建议
# ============================================================
def terrain_slope(
    relief_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
) -> np.ndarray:
    """计算最终模型空间中的无量纲坡度（Z 高差 / XY 距离）。"""
    gradient_y, gradient_x = np.gradient(
        np.asarray(relief_mm, dtype=np.float32),
        float(pitch_y_mm),
        float(pitch_x_mm),
    )
    return np.hypot(gradient_x, gradient_y).astype(np.float32)


def analyze_terracing(
    relief_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
    layer_heights_mm: list[float],
    warning_widths_mm: list[float],
    minimum_slope: float,
) -> tuple[dict, dict[float, np.ndarray]]:
    """
    估算平面切片形成的水平台阶宽度。

    对局部线性坡面，理论台阶宽度约为 layer_height / slope。完全水平的
    顶面本身不会形成连续斜坡台阶，因此从统计中排除数值近零坡度。
    """
    slope = terrain_slope(relief_mm, pitch_x_mm, pitch_y_mm)
    valid = np.isfinite(slope) & (slope >= float(minimum_slope))
    valid_count = int(np.count_nonzero(valid))
    total_count = int(slope.size)

    analyses = {}
    terrace_maps = {}
    for layer_height in layer_heights_mm:
        layer_height = float(layer_height)
        terrace_width = np.full(slope.shape, np.nan, dtype=np.float32)
        terrace_width[valid] = layer_height / slope[valid]
        terrace_maps[layer_height] = terrace_width

        values = terrace_width[valid]
        if values.size:
            percentiles = {
                "p50_mm": float(np.percentile(values, 50)),
                "p75_mm": float(np.percentile(values, 75)),
                "p90_mm": float(np.percentile(values, 90)),
                "p95_mm": float(np.percentile(values, 95)),
                "p99_mm": float(np.percentile(values, 99)),
            }
            exceedance = {
                f"over_{threshold:g}_mm_fraction": float(
                    np.mean(values > float(threshold))
                )
                for threshold in warning_widths_mm
            }
        else:
            percentiles = {
                key: 0.0
                for key in ("p50_mm", "p75_mm", "p90_mm", "p95_mm", "p99_mm")
            }
            exceedance = {
                f"over_{threshold:g}_mm_fraction": 0.0
                for threshold in warning_widths_mm
            }

        analyses[f"{layer_height:g}"] = {
            "layer_height_mm": layer_height,
            "valid_slope_pixels": valid_count,
            "valid_slope_fraction": (
                float(valid_count / total_count) if total_count else 0.0
            ),
            **percentiles,
            **exceedance,
        }

    report = {
        "model": "planar_layer_linear_slope",
        "formula": "terrace_width_mm = layer_height_mm / local_slope",
        "minimum_slope": float(minimum_slope),
        "layers": analyses,
    }
    return report, terrace_maps


def _coverage_at_target_width(
    normalized_relief: np.ndarray,
    relief_height_mm: float,
    pitch_x_mm: float,
    pitch_y_mm: float,
    layer_height_mm: float,
    target_width_mm: float,
    minimum_slope: float,
) -> float:
    slope = terrain_slope(
        normalized_relief * float(relief_height_mm),
        pitch_x_mm,
        pitch_y_mm,
    )
    valid = np.isfinite(slope) & (slope >= float(minimum_slope))
    if not np.any(valid):
        return 1.0
    terrace_width = float(layer_height_mm) / slope[valid]
    return float(np.mean(terrace_width <= float(target_width_mm)))


def analyze_visual_terrain(
    normalized_relief: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
    config: dict,
) -> dict:
    """
    在统一参考高度下度量地貌的视觉复杂度。

    评分不使用地名或人工分类，而是直接测量平坦比例、显著坡缘和多尺度局部
    起伏。它是面向浮雕观感的工程启发式指标，不替代地貌学分类。
    """
    reference_height = float(config["visual_reference_height_mm"])
    reference = (
        np.asarray(normalized_relief, dtype=np.float32) * reference_height
    )
    slope = terrain_slope(reference, pitch_x_mm, pitch_y_mm)
    flat_threshold = float(config["visual_flat_slope_threshold"])
    edge_threshold = float(config["visual_edge_slope_threshold"])
    edge_target_fraction = float(config["visual_edge_target_fraction"])

    finite = np.isfinite(slope)
    valid_slope = slope[finite]
    if valid_slope.size == 0:
        raise ValueError("Cannot analyze visual terrain: no finite slopes")
    flat_fraction = float(np.mean(valid_slope < flat_threshold))
    edge_fraction = float(np.mean(valid_slope >= edge_threshold))
    slope_p95 = float(np.percentile(valid_slope, 95))
    slope_p99 = float(np.percentile(valid_slope, 99))

    local_base = gaussian_smooth_physical(
        reference,
        sigma_mm=float(config["visual_detail_scale_mm"]),
        pitch_x_mm=pitch_x_mm,
        pitch_y_mm=pitch_y_mm,
    )
    local_detail = np.abs(reference - local_base)
    detail_p95 = float(np.percentile(local_detail, 95))

    # 每个分项均压缩到 0..1。边缘同时考虑强度与覆盖面积，避免一两个
    # 异常像素把整个 DEM 误判成强地貌。
    nonflat_score = float(
        np.clip((1.0 - flat_fraction) / 0.60, 0.0, 1.0)
    )
    edge_area_score = float(
        np.clip(edge_fraction / edge_target_fraction, 0.0, 1.0)
    )
    edge_strength_score = float(
        np.clip(slope_p99 / edge_threshold, 0.0, 1.0)
    )
    edge_score = 0.55 * edge_area_score + 0.45 * edge_strength_score
    detail_score = float(
        np.clip(
            detail_p95 / float(config["visual_detail_target_mm"]),
            0.0,
            1.0,
        )
    )

    weights = np.asarray(
        [
            float(config["visual_weight_nonflat"]),
            float(config["visual_weight_edges"]),
            float(config["visual_weight_detail"]),
        ],
        dtype=np.float64,
    )
    component_scores = np.asarray(
        [nonflat_score, edge_score, detail_score], dtype=np.float64
    )
    complexity = float(np.dot(weights, component_scores) / np.sum(weights))

    reasons = []
    if flat_fraction >= 0.70:
        reasons.append("大面积平缓区域使推荐高度降低")
    elif flat_fraction <= 0.40:
        reasons.append("非平坦地形覆盖较高")
    if edge_score >= 0.60:
        reasons.append("坑缘、断崖或峰体边缘显著")
    if detail_score >= 0.60:
        reasons.append("中小尺度局部起伏丰富")
    if not reasons:
        reasons.append("整体地貌复杂度处于中等水平")

    return {
        "model": "visual_morphology_heuristic_v1",
        "reference_height_mm": reference_height,
        "flat_fraction": flat_fraction,
        "edge_fraction": edge_fraction,
        "slope_p95": slope_p95,
        "slope_p99": slope_p99,
        "detail_p95_mm": detail_p95,
        "scores": {
            "nonflat": nonflat_score,
            "edges": edge_score,
            "edge_area": edge_area_score,
            "edge_strength": edge_strength_score,
            "detail": detail_score,
            "complexity": complexity,
        },
        "reasons": reasons,
    }


def recommend_relief_heights(
    normalized_relief: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
    true_scale_relief_mm: float,
    config: dict,
) -> dict:
    """在用户允许范围内给出科学、打印平衡和展示三档高度建议。"""
    minimum = float(config["minimum_relief_height_mm"])
    maximum = float(config["maximum_relief_height_mm"])
    step = float(config["relief_height_search_step_mm"])
    layer_height = float(config["candidate_layer_heights_mm"][0])
    target_width = float(config["target_terrace_width_mm"])
    target_coverage = float(config["target_surface_coverage"])
    minimum_slope = float(config["terrace_minimum_slope"])

    candidate_count = int(math.floor((maximum - minimum) / step)) + 1
    candidates = [minimum + index * step for index in range(candidate_count)]
    if not math.isclose(candidates[-1], maximum):
        candidates.append(maximum)

    evaluations = []
    for height in candidates:
        coverage = _coverage_at_target_width(
            normalized_relief,
            height,
            pitch_x_mm,
            pitch_y_mm,
            layer_height,
            target_width,
            minimum_slope,
        )
        display_coverage = _coverage_at_target_width(
            normalized_relief,
            height,
            pitch_x_mm,
            pitch_y_mm,
            layer_height,
            target_width * 0.75,
            minimum_slope,
        )
        evaluations.append(
            {
                "relief_height_mm": float(height),
                "target_width_coverage": coverage,
                "display_width_coverage": display_coverage,
            }
        )

    scientific = float(np.clip(true_scale_relief_mm, minimum, maximum))
    balanced = maximum
    for row in evaluations:
        if row["target_width_coverage"] >= target_coverage:
            balanced = row["relief_height_mm"]
            break

    display_target_coverage = min(0.98, max(0.95, target_coverage))
    display = maximum
    for row in evaluations:
        if row["display_width_coverage"] >= display_target_coverage:
            display = row["relief_height_mm"]
            break
    display = max(display, balanced)

    visual_analysis = analyze_visual_terrain(
        normalized_relief,
        pitch_x_mm,
        pitch_y_mm,
        config,
    )
    visual_unrounded = minimum + (
        maximum - minimum
    ) * float(visual_analysis["scores"]["complexity"])
    visual = minimum + round((visual_unrounded - minimum) / step) * step
    visual = float(np.clip(visual, minimum, maximum))
    visual_candidate = min(
        evaluations,
        key=lambda row: abs(row["relief_height_mm"] - visual),
    )

    return {
        "primary_layer_height_mm": layer_height,
        "target_terrace_width_mm": target_width,
        "target_surface_coverage": target_coverage,
        "scientific_mm": scientific,
        "balanced_mm": float(balanced),
        "display_mm": float(display),
        "visual_mm": visual,
        "visual_unrounded_mm": float(visual_unrounded),
        "visual_analysis": visual_analysis,
        "visual_target_width_coverage": float(
            visual_candidate["target_width_coverage"]
        ),
        "balanced_target_met": any(
            row["target_width_coverage"] >= target_coverage
            for row in evaluations
        ),
        "display_target_met": any(
            row["display_width_coverage"] >= display_target_coverage
            for row in evaluations
        ),
        "candidates": evaluations,
    }


def write_terrace_risk_map(
    path: Path,
    terrace_width_mm: np.ndarray,
    maximum_warning_mm: float,
) -> None:
    """把理论台阶宽度保存为蓝（低风险）到红（高风险）的 PNG 热图。"""
    maximum_warning_mm = max(float(maximum_warning_mm), 1e-6)
    normalized = np.nan_to_num(
        terrace_width_mm / maximum_warning_mm,
        nan=0.0,
        posinf=1.0,
    )
    grayscale = np.round(np.clip(normalized, 0.0, 1.0) * 255).astype(np.uint8)
    color = cv2.applyColorMap(grayscale, cv2.COLORMAP_TURBO)
    color[~np.isfinite(terrace_width_mm)] = (0, 0, 0)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), color):
        raise RuntimeError(f"Failed to write terrace risk map: {path}")


def enhance_local_relief(
    relief_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
    config: dict,
) -> tuple[np.ndarray, dict, np.ndarray]:
    """
    在有界误差内增强中小尺度低起伏，并保护已经陡峭的结构。

    算法把较大尺度高斯面视为局部基准，只放大相对该基准的细节分量。
    这不是科学高程的无损操作，因此默认关闭，并始终返回逐点差值供审计。
    """
    source = np.asarray(relief_mm, dtype=np.float32)
    if not config.get("local_relief_enhancement_enabled", False):
        zero = np.zeros_like(source)
        return source.copy(), {
            "enabled": False,
            "changed_fraction": 0.0,
            "rms_adjustment_mm": 0.0,
            "max_adjustment_mm": 0.0,
            "positive_adjustment_fraction": 0.0,
            "negative_adjustment_fraction": 0.0,
        }, zero

    local_scale = float(config["local_relief_scale_mm"])
    gain = float(config["local_relief_gain_max"])
    error_limit = float(config["local_relief_error_limit_mm"])
    protected_slope = float(config["local_relief_protection_slope"])
    target_amplitude = (
        float(config["candidate_layer_heights_mm"][0])
        * float(config["local_relief_target_layers"])
    )

    local_base = gaussian_smooth_physical(
        source,
        sigma_mm=local_scale,
        pitch_x_mm=pitch_x_mm,
        pitch_y_mm=pitch_y_mm,
    )
    detail = source - local_base
    slope = terrain_slope(source, pitch_x_mm, pitch_y_mm)

    # 已经足够陡峭的结构逐渐退出处理。
    slope_weight = np.clip(
        1.0 - slope / protected_slope,
        0.0,
        1.0,
    )

    # 幅度达到目标打印层数后逐渐退出，避免继续放大高山和深坑。
    amplitude_weight = np.clip(
        1.0 - np.abs(detail) / max(target_amplitude, 1e-6),
        0.0,
        1.0,
    )
    requested = detail * (gain - 1.0) * slope_weight * amplitude_weight
    adjustment = np.clip(requested, -error_limit, error_limit)

    enhanced = source + adjustment
    source_min = float(np.min(source))
    source_max = float(np.max(source))
    enhanced = np.clip(enhanced, source_min, source_max).astype(np.float32)
    adjustment = enhanced - source

    changed = np.abs(adjustment) > 1e-5
    info = {
        "enabled": True,
        "scale_mm": local_scale,
        "gain_max": gain,
        "error_limit_mm": error_limit,
        "protection_slope": protected_slope,
        "target_amplitude_mm": target_amplitude,
        "changed_fraction": float(np.mean(changed)),
        "rms_adjustment_mm": float(np.sqrt(np.mean(adjustment**2))),
        "max_adjustment_mm": float(np.max(np.abs(adjustment))),
        "positive_adjustment_fraction": float(np.mean(adjustment > 1e-5)),
        "negative_adjustment_fraction": float(np.mean(adjustment < -1e-5)),
    }
    return enhanced, info, adjustment


def write_signed_difference_map(
    path: Path,
    difference_mm: np.ndarray,
    error_limit_mm: float,
) -> None:
    """保存以灰色为零、蓝色为降低、红色为抬高的有符号差值图。"""
    limit = max(float(error_limit_mm), 1e-6)
    normalized = np.clip(difference_mm / limit, -1.0, 1.0)
    image = np.zeros(normalized.shape + (3,), dtype=np.uint8)
    positive = normalized >= 0
    image[..., :] = 128
    image[..., 2] = np.where(
        positive, 128 + normalized * 127, 128 + normalized * 64
    ).astype(np.uint8)
    image[..., 0] = np.where(
        positive, 128 - normalized * 64, 128 - normalized * 127
    ).astype(np.uint8)
    image[..., 1] = (
        128 - np.abs(normalized) * 96
    ).astype(np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), image):
        raise RuntimeError(f"Failed to write difference map: {path}")


def write_hillshade_preview(
    path: Path,
    relief_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
) -> None:
    """用固定西北光源生成便于比较细微坡度的灰度阴影图。"""
    gradient_y, gradient_x = np.gradient(
        np.asarray(relief_mm, dtype=np.float32),
        float(pitch_y_mm),
        float(pitch_x_mm),
    )
    normal = np.dstack((-gradient_x, -gradient_y, np.ones_like(relief_mm)))
    normal /= np.maximum(
        np.linalg.norm(normal, axis=2, keepdims=True),
        1e-8,
    )
    light = np.asarray((-0.45, -0.45, 0.77), dtype=np.float32)
    light /= np.linalg.norm(light)
    intensity = np.clip(np.sum(normal * light, axis=2), 0.0, 1.0)
    image = np.round((0.18 + intensity * 0.82) * 255).astype(np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), image):
        raise RuntimeError(f"Failed to write hillshade preview: {path}")


# ============================================================
# v7 误差约束自适应地形网格
# ============================================================
def _adaptive_sample_points(
    relief_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
    max_z_error_mm: float,
    min_cell_mm: float,
    max_cell_mm: float,
    max_slope_change: float,
) -> np.ndarray:
    """用四叉树误差测试选择规则 DEM 中真正需要保留的采样点。"""
    relief = np.asarray(relief_mm, dtype=np.float32)
    rows, cols = relief.shape
    slope = terrain_slope(relief, pitch_x_mm, pitch_y_mm)
    points: set[tuple[int, int]] = set()
    stack = [(0, rows - 1, 0, cols - 1)]

    while stack:
        r0, r1, c0, c1 = stack.pop()
        points.update(((c0, r0), (c1, r0), (c0, r1), (c1, r1)))
        height = (r1 - r0) * pitch_y_mm
        width = (c1 - c0) * pitch_x_mm
        can_split_rows = r1 - r0 > 1
        can_split_cols = c1 - c0 > 1
        if not can_split_rows and not can_split_cols:
            continue

        must_split_size = max(width, height) > max_cell_mm
        at_minimum_size = (
            width <= min_cell_mm and height <= min_cell_mm
        )

        block = relief[r0 : r1 + 1, c0 : c1 + 1]
        row_t = np.linspace(0.0, 1.0, block.shape[0], dtype=np.float32)[:, None]
        col_t = np.linspace(0.0, 1.0, block.shape[1], dtype=np.float32)[None, :]
        top = relief[r0, c0] * (1.0 - col_t) + relief[r0, c1] * col_t
        bottom = relief[r1, c0] * (1.0 - col_t) + relief[r1, c1] * col_t
        estimate = top * (1.0 - row_t) + bottom * row_t
        block_error = float(np.max(np.abs(block - estimate)))
        block_slope = slope[r0 : r1 + 1, c0 : c1 + 1]
        slope_change = float(np.max(block_slope) - np.min(block_slope))

        should_split = must_split_size or (
            not at_minimum_size
            and (
                block_error > max_z_error_mm
                or slope_change > max_slope_change
            )
        )
        if not should_split:
            continue

        rm = (r0 + r1) // 2 if can_split_rows else r0
        cm = (c0 + c1) // 2 if can_split_cols else c0
        row_ranges = (
            [(r0, rm), (rm, r1)] if can_split_rows else [(r0, r1)]
        )
        col_ranges = (
            [(c0, cm), (cm, c1)] if can_split_cols else [(c0, c1)]
        )
        for child_r0, child_r1 in row_ranges:
            for child_c0, child_c1 in col_ranges:
                if child_r1 > child_r0 or child_c1 > child_c0:
                    stack.append((child_r0, child_r1, child_c0, child_c1))

    return np.asarray(sorted(points), dtype=np.float32)


def _triangulate_sample_points(
    points_xy_pixels: np.ndarray,
    relief_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """使用 OpenCV Delaunay 把自适应采样点构造成一致三角网。"""
    rows, cols = relief_mm.shape
    subdivision = cv2.Subdiv2D((0, 0, cols, rows))
    for x, y in points_xy_pixels:
        subdivision.insert((float(x), float(y)))

    triangles = subdivision.getTriangleList().reshape(-1, 3, 2)
    inside = np.all(
        (triangles[..., 0] >= -1e-4)
        & (triangles[..., 0] <= cols - 1 + 1e-4)
        & (triangles[..., 1] >= -1e-4)
        & (triangles[..., 1] <= rows - 1 + 1e-4),
        axis=1,
    )
    triangles = triangles[inside]
    triangles = np.round(triangles, decimals=5)

    vertex_lookup: dict[tuple[float, float], int] = {}
    pixel_vertices = []
    faces = []
    for triangle in triangles:
        face = []
        for x, y in triangle:
            key = (float(x), float(y))
            index = vertex_lookup.get(key)
            if index is None:
                index = len(pixel_vertices)
                vertex_lookup[key] = index
                pixel_vertices.append(key)
            face.append(index)
        if len(set(face)) < 3:
            continue
        faces.append(face)

    pixel_vertices_array = np.asarray(pixel_vertices, dtype=np.float32)
    faces_array = np.asarray(faces, dtype=np.int64)
    x_pixels = pixel_vertices_array[:, 0]
    y_pixels = pixel_vertices_array[:, 1]
    source = np.asarray(relief_mm, dtype=np.float32)
    x0 = np.clip(np.floor(x_pixels).astype(np.int64), 0, cols - 1)
    y0 = np.clip(np.floor(y_pixels).astype(np.int64), 0, rows - 1)
    x1 = np.minimum(x0 + 1, cols - 1)
    y1 = np.minimum(y0 + 1, rows - 1)
    tx = x_pixels - x0
    ty = y_pixels - y0
    z_values = (
        source[y0, x0] * (1.0 - tx) * (1.0 - ty)
        + source[y0, x1] * tx * (1.0 - ty)
        + source[y1, x0] * (1.0 - tx) * ty
        + source[y1, x1] * tx * ty
    ).astype(np.float32)
    vertices = np.column_stack(
        (
            x_pixels * float(pitch_x_mm),
            y_pixels * float(pitch_y_mm),
            z_values,
        )
    ).astype(np.float32)

    triangle_vertices = vertices[faces_array]
    signed_area = np.cross(
        triangle_vertices[:, 1] - triangle_vertices[:, 0],
        triangle_vertices[:, 2] - triangle_vertices[:, 0],
    )[:, 2]
    reverse = signed_area < 0
    faces_array[reverse] = faces_array[reverse][:, [0, 2, 1]]
    nondegenerate = np.abs(signed_area) > 1e-10
    return (
        vertices,
        faces_array[nondegenerate],
        pixel_vertices_array,
    )


def evaluate_adaptive_mesh_error(
    pixel_vertices: np.ndarray,
    faces: np.ndarray,
    vertex_heights_mm: np.ndarray,
    reference_relief_mm: np.ndarray,
) -> tuple[dict, np.ndarray]:
    """在原规则 DEM 栅格节点上评估自适应三角网的 Z 近似误差。"""
    rows, cols = reference_relief_mm.shape
    reconstructed = np.full((rows, cols), np.nan, dtype=np.float32)
    points = np.asarray(pixel_vertices, dtype=np.float64)
    heights = np.asarray(vertex_heights_mm, dtype=np.float64)

    for face in faces:
        xy = points[face]
        z = heights[face]
        min_x = max(0, int(math.floor(float(np.min(xy[:, 0])))))
        max_x = min(cols - 1, int(math.ceil(float(np.max(xy[:, 0])))))
        min_y = max(0, int(math.floor(float(np.min(xy[:, 1])))))
        max_y = min(rows - 1, int(math.ceil(float(np.max(xy[:, 1])))))
        if max_x < min_x or max_y < min_y:
            continue

        x_grid, y_grid = np.meshgrid(
            np.arange(min_x, max_x + 1),
            np.arange(min_y, max_y + 1),
        )
        denominator = (
            (xy[1, 1] - xy[2, 1]) * (xy[0, 0] - xy[2, 0])
            + (xy[2, 0] - xy[1, 0]) * (xy[0, 1] - xy[2, 1])
        )
        if abs(denominator) < 1e-12:
            continue
        w0 = (
            (xy[1, 1] - xy[2, 1]) * (x_grid - xy[2, 0])
            + (xy[2, 0] - xy[1, 0]) * (y_grid - xy[2, 1])
        ) / denominator
        w1 = (
            (xy[2, 1] - xy[0, 1]) * (x_grid - xy[2, 0])
            + (xy[0, 0] - xy[2, 0]) * (y_grid - xy[2, 1])
        ) / denominator
        w2 = 1.0 - w0 - w1
        mask = (w0 >= -1e-7) & (w1 >= -1e-7) & (w2 >= -1e-7)
        values = w0 * z[0] + w1 * z[1] + w2 * z[2]
        target = reconstructed[min_y : max_y + 1, min_x : max_x + 1]
        target[mask] = values[mask]

    missing = ~np.isfinite(reconstructed)
    reconstructed[missing] = reference_relief_mm[missing]
    error = np.abs(reconstructed - reference_relief_mm)
    metrics = {
        "rmse_mm": float(np.sqrt(np.mean(error**2))),
        "p95_mm": float(np.percentile(error, 95.0)),
        "p99_mm": float(np.percentile(error, 99.0)),
        "max_mm": float(np.max(error)),
        "missing_reconstruction_pixels": int(np.count_nonzero(missing)),
    }
    return metrics, error


def build_adaptive_terrain_mesh(
    top_z_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
    config: dict,
) -> dict:
    """生成、评估并返回不规则自适应顶面网格。"""
    points = _adaptive_sample_points(
        top_z_mm,
        pitch_x_mm,
        pitch_y_mm,
        float(config["mesh_max_z_error_mm"]),
        float(config["mesh_min_cell_mm"]),
        float(config["mesh_max_cell_mm"]),
        float(config["mesh_max_slope_change"]),
    )
    max_error = float(config["mesh_max_z_error_mm"])
    refinement_rounds = 0
    while True:
        vertices, faces, pixel_vertices = _triangulate_sample_points(
            points,
            top_z_mm,
            pitch_x_mm,
            pitch_y_mm,
        )
        error_metrics, error_map = evaluate_adaptive_mesh_error(
            pixel_vertices,
            faces,
            vertices[:, 2],
            top_z_mm,
        )
        if error_metrics["max_mm"] <= max_error + 1e-6:
            break
        if refinement_rounds >= 3:
            break
        violating_rows, violating_cols = np.nonzero(
            error_map > max_error
        )
        if violating_rows.size == 0:
            break
        added = np.column_stack((violating_cols, violating_rows)).astype(
            np.float32
        )
        points = np.unique(np.vstack((points, added)), axis=0)
        refinement_rounds += 1
    return {
        "vertices": vertices,
        "faces": faces,
        "pixel_vertices": pixel_vertices,
        "sample_count": int(len(points)),
        "refinement_rounds": refinement_rounds,
        "error": error_metrics,
        "error_map": error_map,
    }


def adaptive_boundary_edges(faces: np.ndarray) -> np.ndarray:
    edges = np.vstack(
        (faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]])
    )
    sorted_edges = np.sort(edges, axis=1)
    unique_edges, counts = np.unique(
        sorted_edges, axis=0, return_counts=True
    )
    return unique_edges[counts == 1]


def write_adaptive_solid(
    output,
    vertices: np.ndarray,
    faces: np.ndarray,
) -> int:
    """把自适应顶面写成具有匹配底面和侧壁的闭合实体。"""
    count = write_triangle_block(output, vertices[faces])

    boundary = adaptive_boundary_edges(faces)
    top_a = vertices[boundary[:, 0]]
    top_b = vertices[boundary[:, 1]]
    bottom_a = top_a.copy()
    bottom_b = top_b.copy()
    bottom_a[:, 2] = 0.0
    bottom_b[:, 2] = 0.0

    center = np.mean(vertices[:, :2], axis=0)
    edge_midpoint = (top_a[:, :2] + top_b[:, :2]) / 2.0
    edge_vector = top_b[:, :2] - top_a[:, :2]
    outward_test = (
        edge_vector[:, 0] * (edge_midpoint[:, 1] - center[1])
        - edge_vector[:, 1] * (edge_midpoint[:, 0] - center[0])
    )
    # 当前侧壁三角形的水平法向为 (dy, -dx)，因此当叉积为正时
    # 法向朝向中心，需要交换端点。
    reverse = outward_test > 0
    if np.any(reverse):
        top_a[reverse], top_b[reverse] = (
            top_b[reverse].copy(),
            top_a[reverse].copy(),
        )
        bottom_a[reverse], bottom_b[reverse] = (
            bottom_b[reverse].copy(),
            bottom_a[reverse].copy(),
        )
    side_one = np.stack((top_a, bottom_a, bottom_b), axis=1)
    side_two = np.stack((top_a, bottom_b, top_b), axis=1)
    count += write_triangle_block(output, side_one)
    count += write_triangle_block(output, side_two)

    # 底面只需要按边界扇形封口，不必复制整个自适应顶面三角网。
    bottom_center = np.asarray(
        [center[0], center[1], 0.0], dtype=np.float32
    )
    bottom_centers = np.broadcast_to(
        bottom_center, bottom_a.shape
    )
    bottom_triangles = np.stack(
        (bottom_b, bottom_a, bottom_centers),
        axis=1,
    )
    count += write_triangle_block(output, bottom_triangles)
    return count


# ============================================================
# STL 三角形写入与闭合地形几何
# ============================================================
def make_vertices(x_values, y_values, z_values):
    z_values = np.asarray(z_values, dtype=np.float32)
    vertices = np.empty(z_values.shape + (3,), dtype=np.float32)
    vertices[..., 0] = np.asarray(x_values, dtype=np.float32)[None, :]
    vertices[..., 1] = np.asarray(y_values, dtype=np.float32)[:, None]
    vertices[..., 2] = z_values
    return vertices


def write_triangle_block(f, triangles) -> int:
    triangles = np.asarray(triangles, dtype=np.float32)
    if triangles.size == 0:
        return 0

    normals = np.cross(
        triangles[:, 1] - triangles[:, 0],
        triangles[:, 2] - triangles[:, 0],
    ).astype(np.float32, copy=False)
    lengths = np.linalg.norm(normals, axis=1)
    valid = lengths > 0
    normals[valid] /= lengths[valid, None]
    normals[~valid] = 0

    records = np.empty(triangles.shape[0], dtype=STL_DTYPE)
    records["normal"] = normals
    records["vectors"] = triangles
    records["attr"] = 0
    records.tofile(f)
    return int(triangles.shape[0])


# ============================================================
# PNG Logo：轮廓提取、定位、实体化与流形布尔融合
# ============================================================
def iter_shapely_polygons(geometry):
    if geometry.is_empty:
        return []
    if isinstance(geometry, Polygon):
        return [geometry]
    if isinstance(geometry, MultiPolygon):
        return list(geometry.geoms)
    if isinstance(geometry, GeometryCollection):
        result = []
        for part in geometry.geoms:
            result.extend(iter_shapely_polygons(part))
        return result
    return []


def logo_shape_from_png(config: dict):
    """从 PNG 白色/非背景区域提取带孔洞的二维 Logo 轮廓。"""
    image = cv2.imread(config["logo_png"], cv2.IMREAD_UNCHANGED)
    if image is None:
        raise FileNotFoundError(config["logo_png"])

    height, width = image.shape[:2]
    if image.ndim == 3 and image.shape[2] == 4:
        alpha = image[:, :, 3]
        mask = (
            alpha > int(config.get("logo_alpha_threshold", 1))
        ).astype(np.uint8) * 255
    else:
        if image.ndim == 2:
            background = int(image[0, 0])
            difference = np.abs(image.astype(np.int16) - background)
        else:
            background = image[0, 0, :3].astype(np.int16)
            difference = np.linalg.norm(
                image[:, :, :3].astype(np.int16) - background, axis=2
            )
        mask = (difference > 30).astype(np.uint8) * 255

    contours, hierarchy = cv2.findContours(
        mask, cv2.RETR_TREE, cv2.CHAIN_APPROX_NONE
    )
    if hierarchy is None:
        raise ValueError("No usable contours found in logo PNG")
    hierarchy = hierarchy[0]

    scale = float(config["logo_graphic_width_mm"]) / float(width)
    minimum_area = float(config.get("logo_min_area_px", 20.0))

    def contour_depth(index: int) -> int:
        depth = 0
        parent = int(hierarchy[index][3])
        while parent != -1:
            depth += 1
            parent = int(hierarchy[parent][3])
        return depth

    depths = [contour_depth(i) for i in range(len(contours))]

    def contour_points(contour):
        points = contour[:, 0, :].astype(np.float64)
        points[:, 0] = (points[:, 0] - width / 2.0) * scale
        points[:, 1] = -(points[:, 1] - height / 2.0) * scale
        return points

    polygons = []
    for index, contour in enumerate(contours):
        if depths[index] % 2 != 0:
            continue
        if cv2.contourArea(contour) < minimum_area:
            continue

        exterior = contour_points(contour)
        if len(exterior) < 3:
            continue

        holes = []
        child = int(hierarchy[index][2])
        while child != -1:
            if (
                depths[child] == depths[index] + 1
                and cv2.contourArea(contours[child]) >= minimum_area
            ):
                hole = contour_points(contours[child])
                if len(hole) >= 3:
                    holes.append(hole)
            child = int(hierarchy[child][0])

        polygon = Polygon(exterior, holes)
        if not polygon.is_valid:
            polygon = polygon.buffer(0)
        polygons.extend(
            part for part in iter_shapely_polygons(polygon) if part.area > 0
        )

    if not polygons:
        raise ValueError("Logo PNG did not produce any valid polygons")

    shape = unary_union(polygons)
    simplify_mm = float(config.get("logo_simplify_mm", 0.03))
    if simplify_mm > 0:
        shape = shape.simplify(simplify_mm, preserve_topology=True)
    if not shape.is_valid:
        shape = shape.buffer(0)
    # Raster contours can meet at a single pixel corner. Extruding these
    # point contacts produces coincident vertical edges with four incident
    # faces after STL vertex welding, even when Manifold reports NoError.
    # Join the contacts before extrusion with a 0.1 micron overlap, safely
    # above float32 rounding at typical model sizes and below print detail.
    shape = shape.buffer(0.0001, join_style=2)
    if shape.is_empty:
        raise ValueError("Logo graphic is empty after contour processing")
    return shape


def shapely_to_cross_section(geometry) -> manifold.CrossSection:
    contours = []
    for polygon in iter_shapely_polygons(geometry):
        exterior = np.asarray(polygon.exterior.coords[:-1], dtype=np.float64)
        if len(exterior) >= 3:
            contours.append(exterior)
        for interior in polygon.interiors:
            hole = np.asarray(interior.coords[:-1], dtype=np.float64)
            if len(hole) >= 3:
                contours.append(hole)
    if not contours:
        raise ValueError("Cannot create a cross section from an empty Logo")
    section = manifold.CrossSection(contours, manifold.FillRule.EvenOdd)
    if section.is_empty():
        raise ValueError("Manifold rejected the Logo cross section")
    return section


def place_logo_cross_section(
    section: manifold.CrossSection,
    config: dict,
    geometry: dict,
) -> tuple[manifold.CrossSection, tuple[float, float, float, float]]:
    """旋转 Logo，并按旋转后的真实轮廓包围盒定位。"""
    section = section.rotate(float(config.get("logo_rotation_deg", 0.0)))
    bounds = section.bounds()
    shape_min_x, shape_min_y, shape_max_x, shape_max_y = bounds
    shape_width = shape_max_x - shape_min_x
    shape_height = shape_max_y - shape_min_y

    margin_x = float(config.get("logo_margin_x_mm", 0.0))
    margin_y = float(config.get("logo_margin_y_mm", 0.0))
    if margin_x < 0 or margin_y < 0:
        raise ValueError("Logo margins must be >= 0")

    model_min_x = geometry["offset_x"]
    model_max_x = model_min_x + geometry["model_width_mm"]
    model_min_y = geometry["offset_y"]
    model_max_y = model_min_y + geometry["model_height_mm"]
    left = config.get("logo_left_mm")
    top = config.get("logo_top_mm")
    if left is not None or top is not None:
        if left is None or top is None:
            raise ValueError("logo_left_mm and logo_top_mm must be provided together")
        left = float(left)
        top = float(top)
        if left < 0 or top < 0:
            raise ValueError("Logo left/top distances must be >= 0")
        translate_x = model_min_x + left - shape_min_x
        translate_y = model_max_y - top - shape_max_y
        placed_bounds = (
            shape_min_x + translate_x,
            shape_min_y + translate_y,
            shape_max_x + translate_x,
            shape_max_y + translate_y,
        )
        if placed_bounds[2] > model_max_x or placed_bounds[1] < model_min_y:
            raise ValueError("Logo extends outside the terrain model")
        return section.translate((translate_x, translate_y)), placed_bounds
    center_x = config.get("logo_center_x_mm")
    center_y = config.get("logo_center_y_mm")
    if center_x is not None or center_y is not None:
        if center_x is None or center_y is None:
            raise ValueError(
                "logo_center_x_mm and logo_center_y_mm must be provided together"
            )
        translate_x = float(center_x) - (shape_min_x + shape_max_x) / 2.0
        translate_y = float(center_y) - (shape_min_y + shape_max_y) / 2.0
        placed_bounds = (
            shape_min_x + translate_x,
            shape_min_y + translate_y,
            shape_max_x + translate_x,
            shape_max_y + translate_y,
        )
        if (
            placed_bounds[0] < model_min_x
            or placed_bounds[1] < model_min_y
            or placed_bounds[2] > model_max_x
            or placed_bounds[3] > model_max_y
        ):
            raise ValueError("Logo extends outside the terrain model")
        return section.translate((translate_x, translate_y)), placed_bounds
    anchor = config.get("logo_anchor", "front_right")

    # 新名称直接对应俯视画面方位；旧 front/back 名称继续兼容。
    anchor_aliases = {
        "bottom_left": "front_left",
        "bottom_right": "front_right",
        "top_left": "back_left",
        "top_right": "back_right",
    }
    placement_anchor = anchor_aliases.get(anchor, anchor)

    if "left" in placement_anchor:
        translate_x = model_min_x + margin_x - shape_min_x
    elif "right" in placement_anchor:
        translate_x = model_max_x - margin_x - shape_max_x
    else:
        translate_x = (
            (model_min_x + model_max_x) / 2.0
            - (shape_min_x + shape_max_x) / 2.0
        )

    if "front" in placement_anchor:
        translate_y = model_min_y + margin_y - shape_min_y
    elif "back" in placement_anchor:
        translate_y = model_max_y - margin_y - shape_max_y
    else:
        translate_y = (
            (model_min_y + model_max_y) / 2.0
            - (shape_min_y + shape_max_y) / 2.0
        )

    placed_bounds = (
        shape_min_x + translate_x,
        shape_min_y + translate_y,
        shape_max_x + translate_x,
        shape_max_y + translate_y,
    )
    if (
        placed_bounds[0] < model_min_x
        or placed_bounds[2] > model_max_x
        or placed_bounds[1] < model_min_y
        or placed_bounds[3] > model_max_y
        or shape_width <= 0
        or shape_height <= 0
    ):
        raise ValueError("Logo graphic and margins do not fit inside the terrain")
    return section.translate((translate_x, translate_y)), placed_bounds


def terrain_range_under_bounds(
    bounds: tuple[float, float, float, float],
    xs: np.ndarray,
    ys: np.ndarray,
    top_z: np.ndarray,
) -> tuple[float, float]:
    min_x, min_y, max_x, max_y = bounds
    c0 = max(0, int(np.searchsorted(xs, min_x, side="left")) - 1)
    c1 = min(len(xs), int(np.searchsorted(xs, max_x, side="right")) + 1)
    r0 = max(0, int(np.searchsorted(ys, min_y, side="left")) - 1)
    r1 = min(len(ys), int(np.searchsorted(ys, max_y, side="right")) + 1)
    region = top_z[r0:r1, c0:c1]
    if region.size == 0:
        raise ValueError("Logo graphic is outside the DEM model bounds")
    return float(np.min(region)), float(np.max(region))


def sample_height_grid_world(
    x_mm: np.ndarray,
    y_mm: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    height_grid: np.ndarray,
) -> np.ndarray:
    """在规则模型 XY 网格上按世界毫米坐标进行双线性高度采样。"""
    x_index = np.interp(x_mm, xs, np.arange(len(xs), dtype=np.float64))
    y_index = np.interp(y_mm, ys, np.arange(len(ys), dtype=np.float64))
    x0 = np.clip(np.floor(x_index).astype(np.int64), 0, len(xs) - 1)
    y0 = np.clip(np.floor(y_index).astype(np.int64), 0, len(ys) - 1)
    x1 = np.minimum(x0 + 1, len(xs) - 1)
    y1 = np.minimum(y0 + 1, len(ys) - 1)
    tx = x_index - x0
    ty = y_index - y0
    grid = np.asarray(height_grid, dtype=np.float64)
    return (
        grid[y0, x0] * (1.0 - tx) * (1.0 - ty)
        + grid[y0, x1] * tx * (1.0 - ty)
        + grid[y1, x0] * (1.0 - tx) * ty
        + grid[y1, x1] * tx * ty
    )


def build_logo_manifold(
    config: dict,
    xs: np.ndarray,
    ys: np.ndarray,
    top_z: np.ndarray,
    geometry: dict,
) -> tuple[manifold.Manifold, dict]:
    graphic_section = shapely_to_cross_section(logo_shape_from_png(config))
    graphic_section, xy_bounds = place_logo_cross_section(
        graphic_section, config, geometry
    )
    terrain_min, terrain_max = terrain_range_under_bounds(
        xy_bounds, xs, ys, top_z
    )

    embed = float(config["logo_embed_depth_mm"])
    graphic_height = float(config["logo_raise_height_mm"])
    follow_terrain = bool(config.get("logo_follow_terrain", False))
    surface_mode = "conformal" if follow_terrain else "flat"
    if surface_mode == "conformal":
        requested_pitch = config.get("logo_conformal_mesh_pitch_mm")
        mesh_pitch = (
            float(requested_pitch)
            if requested_pitch is not None
            else min(
                float(geometry["pitch_x_mm"]),
                float(geometry["pitch_y_mm"]),
            )
        )
        nominal = graphic_section.extrude(1.0).refine_to_length(mesh_pitch)
        nominal_mesh = nominal.to_mesh()
        properties = np.asarray(
            nominal_mesh.vert_properties, dtype=np.float32
        ).copy()
        triangles = np.asarray(
            nominal_mesh.tri_verts, dtype=np.uint32
        ).copy()
        terrain_at_vertices = sample_height_grid_world(
            properties[:, 0],
            properties[:, 1],
            xs,
            ys,
            top_z,
        )
        vertical_fraction = np.clip(properties[:, 2], 0.0, 1.0)
        properties[:, 2] = (
            terrain_at_vertices
            - embed
            + vertical_fraction * (embed + graphic_height)
        )
        top_mask = vertical_fraction >= 1.0 - 1e-5
        bottom_mask = vertical_fraction <= 1e-5
        top_offsets = (
            properties[top_mask, 2] - terrain_at_vertices[top_mask]
        )
        bottom_offsets = (
            terrain_at_vertices[bottom_mask] - properties[bottom_mask, 2]
        )
        logo = manifold.Manifold(
            manifold.Mesh(properties, triangles)
        )
        graphic_bottom = float(np.min(properties[:, 2]))
        graphic_top = float(np.max(properties[:, 2]))
    else:
        graphic_bottom = terrain_min - embed
        graphic_top = terrain_max + graphic_height
        mesh_pitch = None
        logo = graphic_section.extrude(
            graphic_top - graphic_bottom
        ).translate(
            (0.0, 0.0, graphic_bottom)
        )
        # 平顶实体相对最高月面的凸起最小；在较低月面处露出的局部高度更大。
        # 同理，水平底面在最高月面处嵌入最深。
        top_offsets = np.asarray(
            [graphic_top - terrain_max, graphic_top - terrain_min],
            dtype=np.float64,
        )
        bottom_offsets = np.asarray(
            [terrain_min - graphic_bottom, terrain_max - graphic_bottom],
            dtype=np.float64,
        )
    if logo.status() != manifold.Error.NoError or logo.is_empty():
        raise RuntimeError(f"Logo manifold construction failed: {logo.status()}")

    bounds = logo.bounding_box()
    info = {
        "path": config["logo_png"],
        "anchor": config.get("logo_anchor", "front_right"),
        "rotation_deg": float(config.get("logo_rotation_deg", 0.0)),
        "surface_mode": surface_mode,
        "follow_terrain": follow_terrain,
        "conformal_mesh_pitch_mm": mesh_pitch,
        "raise_mm": graphic_height,
        "measured_raise_min_mm": float(np.min(top_offsets)),
        "measured_raise_max_mm": float(np.max(top_offsets)),
        "measured_embed_min_mm": float(np.min(bottom_offsets)),
        "measured_embed_max_mm": float(np.max(bottom_offsets)),
        "local_solid_thickness_mm": float(graphic_height + embed),
        "embed_mm": embed,
        "terrain_min_mm": terrain_min,
        "terrain_top_mm": terrain_max,
        "final_min_mm": [
            float(value) for value in np.asarray(bounds[:3]).ravel()
        ],
        "final_max_mm": [
            float(value) for value in np.asarray(bounds[3:]).ravel()
        ],
        "final_size_mm": [
            float(value)
            for value in (
                np.asarray(bounds[3:], dtype=np.float64)
                - np.asarray(bounds[:3], dtype=np.float64)
            ).ravel()
        ],
        "triangle_count_before_terrain_union": int(logo.num_tri()),
    }
    return logo, info


def build_modular_logo_insert(
    config: dict,
    logo_solid: manifold.Manifold,
    logo_info: dict,
) -> tuple[manifold.Manifold, manifold.Manifold, dict]:
    """Return (pocket, insert, info) for a flat, replaceable Logo module."""
    bounds = np.asarray(logo_solid.bounding_box(), dtype=np.float64).reshape(2, 3)
    clearance = float(config.get("logo_insert_clearance_mm", 0.25))
    thickness = float(config.get("logo_insert_thickness_mm", 2.0))
    pocket_depth = float(config.get("logo_pocket_depth_mm", 2.5))
    center_x = float((bounds[0, 0] + bounds[1, 0]) / 2.0)
    center_y = float((bounds[0, 1] + bounds[1, 1]) / 2.0)
    radius = float(max(bounds[1, 0] - bounds[0, 0], bounds[1, 1] - bounds[0, 1]) / 2.0 + clearance)
    terrain_top = float(logo_info["terrain_top_mm"])
    pocket_bottom = terrain_top - pocket_depth
    pocket_top = terrain_top + clearance
    pocket = manifold.Manifold.cylinder(
        float(pocket_top - pocket_bottom), radius, radius, 96, True,
    ).translate((center_x, center_y, (pocket_bottom + pocket_top) / 2))

    # The insert has a flat backing plate. The existing raised Logo geometry is
    # unioned into it, allowing each event Logo to be printed independently.
    # A shallow pocket cannot accept a thicker backing plate. Keep the
    # configurable requested thickness as an upper bound, but fit the actual
    # plate into the pocket depth.
    plate_thickness = min(thickness, pocket_depth)
    plate_bottom = terrain_top - plate_thickness
    plate_radius = max(0.1, radius - clearance)
    plate = manifold.Manifold.cylinder(
        plate_thickness, plate_radius, plate_radius, 96, True,
    ).translate((center_x, center_y, plate_bottom + plate_thickness / 2))
    insert = plate + logo_solid
    if insert.status() != manifold.Error.NoError or insert.is_empty():
        raise RuntimeError(f"Modular Logo insert construction failed: {insert.status()}")
    info = {
        **logo_info,
        "surface_mode": "modular_flat_insert",
        "insert_thickness_mm": thickness,
        "actual_plate_thickness_mm": plate_thickness,
        "insert_clearance_mm": clearance,
        "pocket_shape": "circle",
        "pocket_center_mm": [center_x, center_y],
        "pocket_radius_mm": radius,
        "pocket_depth_mm": pocket_depth,
        "magnet_holes_requested": bool(config.get("logo_magnet_holes", False)),
    }
    return pocket, insert, info


def stl_to_manifold(path: str) -> manifold.Manifold:
    mesh = trimesh.load(path, force="mesh", process=True)
    if not mesh.is_watertight or not mesh.is_winding_consistent:
        raise ValueError("Terrain mesh is not closed before Logo boolean union")
    manifold_mesh = manifold.Mesh(
        np.asarray(mesh.vertices, dtype=np.float32),
        np.asarray(mesh.faces, dtype=np.uint32),
    )
    result = manifold.Manifold(manifold_mesh)
    if result.status() != manifold.Error.NoError or result.is_empty():
        raise RuntimeError(f"Terrain manifold conversion failed: {result.status()}")
    return result


def meaningful_manifold_parts(
    solid: manifold.Manifold,
    relative_volume_tolerance: float = 1e-8,
    absolute_volume_tolerance_mm3: float = 1e-6,
) -> tuple[list[manifold.Manifold], dict]:
    """过滤布尔运算产生的、相对主体体积可忽略的数值碎片。"""
    parts = list(solid.decompose())
    volumes = [abs(float(part.volume())) for part in parts]
    largest_volume = max(volumes, default=0.0)
    tolerance = max(
        float(absolute_volume_tolerance_mm3),
        largest_volume * float(relative_volume_tolerance),
    )
    meaningful = [
        part for part, volume in zip(parts, volumes) if volume >= tolerance
    ]
    discarded = [volume for volume in volumes if volume < tolerance]
    return meaningful, {
        "component_count_before_filter": len(parts),
        "component_volume_tolerance_mm3": tolerance,
        "discarded_component_count": len(discarded),
        "discarded_component_volume_mm3": float(sum(discarded)),
    }


def write_manifold_stl(path: str, solid: manifold.Manifold) -> int:
    if solid.status() != manifold.Error.NoError or solid.is_empty():
        raise RuntimeError(f"Cannot export invalid manifold: {solid.status()}")
    mesh = solid.to_mesh()
    vertices = np.asarray(mesh.vert_properties[:, :3], dtype=np.float32)
    faces = np.asarray(mesh.tri_verts, dtype=np.uint32)
    triangles = vertices[faces]
    # Distinct boolean vertices can collapse to identical STL float32
    # coordinates. Such zero-edge faces become extra incident faces when
    # readers weld the STL, making an otherwise closed surface non-manifold.
    # Remove only exact collapsed edges, preserving thin valid triangles.
    collapsed = (
        np.all(triangles[:, 0] == triangles[:, 1], axis=1)
        | np.all(triangles[:, 1] == triangles[:, 2], axis=1)
        | np.all(triangles[:, 2] == triangles[:, 0], axis=1)
    )
    triangles = triangles[~collapsed]
    return write_binary_stl_stream(
        path, lambda output: write_triangle_block(output, triangles)
    )


def write_standard_3mf_from_stl(
    stl_path: Path,
    output_path: Path,
    metadata: dict[str, object],
) -> dict:
    """把最终闭合 STL 封装为带毫米单位和参数元数据的标准 3MF。"""
    mesh = trimesh.load_mesh(stl_path, process=True)
    if not mesh.is_watertight or not mesh.is_winding_consistent:
        raise RuntimeError("Refusing to write 3MF from a non-manifold STL")

    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" '
        'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="model" '
        'ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
        "</Types>"
    )
    relationships = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships '
        'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
        "</Relationships>"
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(
        output_path,
        "w",
        compression=zipfile.ZIP_DEFLATED,
        compresslevel=6,
    ) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", relationships)
        with archive.open("3D/3dmodel.model", "w") as raw:
            def write_xml(text: str) -> None:
                raw.write(text.encode("utf-8"))

            write_xml(
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<model unit="millimeter" xml:lang="zh-CN" '
                'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
            )
            for key, value in metadata.items():
                write_xml(
                    f'<metadata name="{escape(str(key))}">'
                    f"{escape(str(value))}</metadata>"
                )
            write_xml(
                '<resources><object id="1" type="model" '
                f'name="{escape(stl_path.stem)}"><mesh><vertices>'
            )
            for x, y, z in np.asarray(mesh.vertices):
                write_xml(
                    f'<vertex x="{x:.7g}" y="{y:.7g}" z="{z:.7g}"/>'
                )
            write_xml("</vertices><triangles>")
            for v1, v2, v3 in np.asarray(mesh.faces):
                write_xml(
                    f'<triangle v1="{int(v1)}" v2="{int(v2)}" '
                    f'v3="{int(v3)}"/>'
                )
            write_xml(
                "</triangles></mesh></object></resources>"
                '<build><item objectid="1"/></build></model>'
            )

    with zipfile.ZipFile(output_path) as archive:
        bad_member = archive.testzip()
        model_xml = archive.read("3D/3dmodel.model")
    if bad_member is not None:
        raise RuntimeError(f"3MF archive integrity failure: {bad_member}")
    if b'unit="millimeter"' not in model_xml:
        raise RuntimeError("3MF millimeter unit metadata is missing")
    return {
        "path": str(output_path),
        "file_size_mb": output_path.stat().st_size / 1_000_000.0,
        "vertices": int(len(mesh.vertices)),
        "triangles": int(len(mesh.faces)),
        "unit": "millimeter",
    }


def write_quads(f, v00, v10, v11, v01) -> int:
    v00 = np.asarray(v00, dtype=np.float32).reshape(-1, 3)
    v10 = np.asarray(v10, dtype=np.float32).reshape(-1, 3)
    v11 = np.asarray(v11, dtype=np.float32).reshape(-1, 3)
    v01 = np.asarray(v01, dtype=np.float32).reshape(-1, 3)

    triangles = np.empty((v00.shape[0] * 2, 3, 3), dtype=np.float32)
    triangles[0::2] = np.stack([v00, v10, v11], axis=1)
    triangles[1::2] = np.stack([v00, v11, v01], axis=1)
    return write_triangle_block(f, triangles)


def write_grid_surface(f, xs, ys, z, rows_per_chunk=128) -> int:
    rows, cols = z.shape
    triangle_count = 0
    for r0 in range(0, rows - 1, rows_per_chunk):
        r1 = min(r0 + rows_per_chunk, rows - 1)
        v00 = make_vertices(xs[:-1], ys[r0:r1], z[r0:r1, :-1])
        v10 = make_vertices(xs[1:], ys[r0:r1], z[r0:r1, 1:])
        v11 = make_vertices(
            xs[1:], ys[r0 + 1 : r1 + 1], z[r0 + 1 : r1 + 1, 1:]
        )
        v01 = make_vertices(
            xs[:-1], ys[r0 + 1 : r1 + 1], z[r0 + 1 : r1 + 1, :-1]
        )
        triangle_count += write_quads(f, v00, v10, v11, v01)
    return triangle_count


def boundary_vertices(xs, ys, z):
    """按逆时针顺序返回地形外边界上的所有顶点。"""
    bottom = np.column_stack((xs, np.full_like(xs, ys[0]), z[0, :]))
    right = np.column_stack(
        (
            np.full_like(ys[1:], xs[-1]),
            ys[1:],
            z[1:, -1],
        )
    )
    top = np.column_stack(
        (
            xs[-2::-1],
            np.full_like(xs[-2::-1], ys[-1]),
            z[-1, -2::-1],
        )
    )
    left = np.column_stack(
        (
            np.full_like(ys[-2:0:-1], xs[0]),
            ys[-2:0:-1],
            z[-2:0:-1, 0],
        )
    )
    return np.vstack((bottom, right, top, left)).astype(np.float32)


def write_side_walls_and_bottom(f, xs, ys, top_z) -> int:
    """
    用同一条完整边界同时生成侧壁和底面。

    底面采用边界扇形而不是仅两个大三角形，避免底面长边与侧壁细分边之间
    产生 T-junction。
    """
    boundary_top = boundary_vertices(xs, ys, top_z)
    boundary_bottom = boundary_top.copy()
    boundary_bottom[:, 2] = 0.0
    next_top = np.roll(boundary_top, -1, axis=0)
    next_bottom = np.roll(boundary_bottom, -1, axis=0)

    # 外侧壁。边界为逆时针方向。
    wall_count = write_quads(
        f,
        boundary_bottom,
        next_bottom,
        next_top,
        boundary_top,
    )

    center = np.array(
        [(xs[0] + xs[-1]) / 2.0, (ys[0] + ys[-1]) / 2.0, 0.0],
        dtype=np.float32,
    )
    bottom_triangles = np.empty((len(boundary_bottom), 3, 3), dtype=np.float32)
    bottom_triangles[:, 0] = center
    bottom_triangles[:, 1] = next_bottom
    bottom_triangles[:, 2] = boundary_bottom
    bottom_count = write_triangle_block(f, bottom_triangles)
    return wall_count + bottom_count


def write_binary_stl_stream(path: str, write_func) -> int:
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("wb") as f:
        f.write(b"DEM terrain print-aware solid v7".ljust(80, b" "))
        f.write(struct.pack("<I", 0))
        triangle_count = write_func(f)
        f.seek(80)
        f.write(struct.pack("<I", triangle_count))
    return triangle_count


def expected_triangle_count(rows: int, cols: int) -> int:
    boundary_count = 2 * cols + 2 * rows - 4
    top = 2 * (rows - 1) * (cols - 1)
    walls = 2 * boundary_count
    bottom = boundary_count
    return top + walls + bottom


# ============================================================
# 正式单文件生成流程
# ============================================================
def build_solid_dem_stl(config: dict) -> dict:
    cfg = resolved_config(config)
    input_path = cfg["input_tif"]

    # 先读取元信息，以模型物理分辨率反推合理的输出栅格尺寸。
    with rasterio.open(input_path) as src:
        geometry = output_geometry(
            source_rows=src.height,
            source_cols=src.width,
            pixel_x_m=math.hypot(src.transform.a, src.transform.d),
            pixel_y_m=math.hypot(src.transform.b, src.transform.e),
            length_mm=float(cfg["length_mm"]),
            width_mm=float(cfg["width_mm"]),
            force_fit_size=bool(cfg["force_fit_size"]),
            requested_pitch_mm=float(cfg["xy_resolution_mm"]),
        )

    dem, metadata = read_and_resample_dem(
        input_path, geometry["rows"], geometry["cols"]
    )

    if cfg.get("flip_vertical", True):
        dem = np.flipud(dem)

    if cfg.get("min_elevation") is not None:
        dem = np.maximum(dem, float(cfg["min_elevation"]))
    if cfg.get("max_elevation") is not None:
        dem = np.minimum(dem, float(cfg["max_elevation"]))

    from dem_cropper.selection_shapes import inside
    yy, xx = np.mgrid[:dem.shape[0], :dem.shape[1]]
    footprint_mask = inside(cfg.get("footprint", "square"), xx, yy, dem.shape[1]-1, dem.shape[0]-1)
    raw_min = float(np.min(dem[footprint_mask]))
    raw_max = float(np.max(dem[footprint_mask]))
    raw_range_m = raw_max - raw_min
    if not np.isfinite(raw_range_m) or raw_range_m <= 0:
        raise ValueError("DEM elevation range must be finite and > 0")

    if cfg.get("remove_single_pixel_spikes", True):
        dem = median_filter_3x3(dem)

    dem = filter_dem_surface(
        dem,
        cfg,
        pitch_x_mm=geometry["pitch_x_mm"],
        pitch_y_mm=geometry["pitch_y_mm"],
    )

    processed_min = float(np.min(dem[footprint_mask]))
    processed_max = float(np.max(dem[footprint_mask]))
    processed_range_m = processed_max - processed_min
    if processed_range_m <= 0:
        raise ValueError("DEM became flat after preprocessing")

    horizontal_scale_x = geometry["model_width_mm"] / geometry["real_width_m"]
    horizontal_scale_y = geometry["model_height_mm"] / geometry["real_height_m"]
    mean_horizontal_scale = (horizontal_scale_x + horizontal_scale_y) / 2.0
    true_scale_relief_mm = processed_range_m * mean_horizontal_scale
    normalized_relief = np.clip(
        (dem - processed_min) / processed_range_m, 0, 1
    ).astype(np.float32)
    height_recommendations = recommend_relief_heights(
        normalized_relief,
        geometry["pitch_x_mm"],
        geometry["pitch_y_mm"],
        true_scale_relief_mm,
        cfg,
    )

    if cfg["z_mode"] == "target_height":
        height_mode = cfg.get("relief_height_mode", "manual")
        if height_mode == "auto_printability":
            relief_height_mm = float(height_recommendations["balanced_mm"])
        elif height_mode == "auto_visual":
            relief_height_mm = float(height_recommendations["visual_mm"])
        else:
            relief_height_mm = float(cfg["target_relief_height_mm"])
        vertical_scale = relief_height_mm / processed_range_m
        effective_exaggeration = vertical_scale / mean_horizontal_scale
    else:
        effective_exaggeration = float(cfg["z_exaggeration"])
        vertical_scale = mean_horizontal_scale * effective_exaggeration
        relief_height_mm = processed_range_m * vertical_scale

    relief = normalized_relief * relief_height_mm
    relief, local_enhancement_info, local_adjustment = enhance_local_relief(
        relief,
        geometry["pitch_x_mm"],
        geometry["pitch_y_mm"],
        cfg,
    )

    terrace_report, terrace_maps = analyze_terracing(
        relief,
        geometry["pitch_x_mm"],
        geometry["pitch_y_mm"],
        cfg["candidate_layer_heights_mm"],
        cfg["terrace_warning_widths_mm"],
        float(cfg["terrace_minimum_slope"]),
    )

    top_z = relief + float(cfg["base_thickness_mm"])

    xs = geometry["offset_x"] + np.linspace(
        0.0, geometry["model_width_mm"], geometry["cols"], dtype=np.float32
    )
    ys = geometry["offset_y"] + np.linspace(
        0.0, geometry["model_height_mm"], geometry["rows"], dtype=np.float32
    )

    logo_info = None
    adaptive_mesh = None
    if cfg.get("mesh_mode", "regular") == "error_bounded":
        adaptive_mesh = build_adaptive_terrain_mesh(
            top_z,
            geometry["pitch_x_mm"],
            geometry["pitch_y_mm"],
            cfg,
        )

        def write_model(f):
            return write_adaptive_solid(
                f,
                adaptive_mesh["vertices"],
                adaptive_mesh["faces"],
            )

        adaptive_boundary_count = len(
            adaptive_boundary_edges(adaptive_mesh["faces"])
        )
        expected_terrain = (
            len(adaptive_mesh["faces"])
            + 3 * adaptive_boundary_count
        )
    else:
        def write_model(f):
            count = write_grid_surface(f, xs, ys, top_z)
            count += write_side_walls_and_bottom(f, xs, ys, top_z)
            return count

        expected_terrain = expected_triangle_count(
            geometry["rows"], geometry["cols"]
        )
    output_path = Path(cfg["output_stl"])
    output_path.parent.mkdir(parents=True, exist_ok=True)
    final_volume_mm3 = None

    footprint_shape = cfg.get("footprint", "square")
    if footprint_shape not in {"square", "rectangle", "circle", "hexagon"}:
        raise ValueError("Unknown terrain footprint")
    if cfg.get("use_logo", False) or footprint_shape in {"circle", "hexagon"}:
        temporary_path = output_path.with_name(
            f".{output_path.name}.terrain-only.tmp.stl"
        )
        try:
            terrain_triangle_count = write_binary_stl_stream(
                str(temporary_path), write_model
            )
            if terrain_triangle_count != expected_terrain:
                raise RuntimeError(
                    "Internal terrain triangle count mismatch: "
                    f"wrote {terrain_triangle_count}, expected {expected_terrain}"
                )

            terrain_solid = stl_to_manifold(str(temporary_path))
            if footprint_shape in {"circle", "hexagon"}:
                from dem_cropper.selection_shapes import footprint
                polygon = footprint(footprint_shape, geometry["model_width_mm"], geometry["model_height_mm"])
                section = shapely_to_cross_section(polygon).translate((geometry["offset_x"], geometry["offset_y"]))
                prism = section.extrude(float(np.max(top_z)) + 1.0)
                terrain_solid = terrain_solid ^ prism
                if terrain_solid.is_empty() or terrain_solid.status() != manifold.Error.NoError:
                    raise ValueError("Footprint clipping failed")
            if cfg.get("use_logo", False):
                logo_solid, logo_info = build_logo_manifold(
                    cfg, xs, ys, top_z, geometry
                )
                if footprint_shape in {"circle", "hexagon"}:
                    from shapely.geometry import box, Point
                    from shapely.affinity import translate
                    bounds = logo_solid.bounding_box()
                    occupied = box(bounds[0], bounds[1], bounds[3], bounds[4])
                    if cfg.get("logo_modular", False):
                        occupied = Point((bounds[0]+bounds[3])/2, (bounds[1]+bounds[4])/2).buffer(
                            max(bounds[3]-bounds[0], bounds[4]-bounds[1])/2 + float(cfg.get("logo_insert_clearance_mm", .25)), quad_segs=64)
                    if not translate(polygon, geometry["offset_x"], geometry["offset_y"]).buffer(1e-6).covers(occupied):
                        raise ValueError("Logo or insert extends outside the terrain footprint")
                modular_logo = bool(cfg.get("logo_modular", False))
                if modular_logo:
                    pocket, insert_solid, logo_info = build_modular_logo_insert(
                        cfg, logo_solid, logo_info
                    )
                    final_solid = terrain_solid - pocket
                    if (
                        final_solid.status() != manifold.Error.NoError
                        or final_solid.is_empty()
                    ):
                        raise RuntimeError(
                            f"Terrain/Logo pocket boolean failed: {final_solid.status()}"
                        )
                    insert_path = output_path.with_name(
                        f"{output_path.stem}_logo_insert.stl"
                    )
                    write_manifold_stl(str(insert_path), insert_solid)
                    logo_info["insert_stl"] = str(insert_path)
                    logo_info["pocket_cut"] = True
                    logo_info["boolean_union"] = False
                else:
                    final_solid = terrain_solid + logo_solid
            else:
                final_solid = terrain_solid
            if (
                final_solid.status() != manifold.Error.NoError
                or final_solid.is_empty()
            ):
                raise RuntimeError(
                    f"Terrain/Logo boolean union failed: {final_solid.status()}"
                )

            # 布尔运算偶尔会在相切位置留下体积接近 0 的微型数值碎片。
            # 删除这类不可打印碎片，并要求最终只能有一个有意义的连通实体。
            meaningful_parts, component_filter_info = meaningful_manifold_parts(
                final_solid
            )
            if len(meaningful_parts) != 1:
                component_summary = [
                    {
                        "volume_mm3": float(part.volume()),
                        "bounds": tuple(round(value, 4) for value in part.bounding_box()),
                    }
                    for part in meaningful_parts
                ]
                raise RuntimeError(
                    "Terrain/Logo union did not produce one connected solid; "
                    f"meaningful components: {component_summary}"
                )
            final_solid = meaningful_parts[0]

            triangle_count = write_manifold_stl(
                str(output_path), final_solid
            )
            final_volume_mm3 = float(final_solid.volume())
            if logo_info is not None:
                logo_info["triangle_count_after_union"] = (
                    triangle_count - expected_terrain
                )
                if not modular_logo:
                    logo_info["boolean_union"] = True
                logo_info["component_filter"] = component_filter_info
        finally:
            if temporary_path.exists():
                temporary_path.unlink()
    else:
        triangle_count = write_binary_stl_stream(str(output_path), write_model)
        if triangle_count != expected_terrain:
            raise RuntimeError(
                f"Internal triangle count mismatch: wrote {triangle_count}, "
                f"expected {expected_terrain}"
            )

    if triangle_count <= 0:
        raise RuntimeError(
            "No triangles were written to the final STL"
        )

    # 规则网格上的二维梯形积分，估算闭合实体体积。
    volume_mm3 = float(
        np.trapezoid(
            np.trapezoid(top_z, dx=geometry["pitch_x_mm"], axis=1),
            dx=geometry["pitch_y_mm"],
            axis=0,
        )
    )
    if final_volume_mm3 is not None:
        volume_mm3 = final_volume_mm3

    total_height_mm = relief_height_mm + float(cfg["base_thickness_mm"])
    if logo_info is not None:
        total_height_mm = max(
            total_height_mm, float(logo_info["final_max_mm"][2])
        )

    result = {
        **geometry,
        **metadata,
        "raw_min_m": raw_min,
        "raw_max_m": raw_max,
        "raw_range_m": raw_range_m,
        "processed_min_m": processed_min,
        "processed_max_m": processed_max,
        "processed_range_m": processed_range_m,
        "true_scale_relief_mm": true_scale_relief_mm,
        "relief_height_mm": relief_height_mm,
        "total_height_mm": total_height_mm,
        "effective_exaggeration": effective_exaggeration,
        "triangle_count": triangle_count,
        "volume_cm3": volume_mm3 / 1000.0,
        "file_size_mb": os.path.getsize(cfg["output_stl"]) / 1_000_000.0,
        "output_stl": cfg["output_stl"],
        "profile": cfg["profile"],
        "surface_filter": cfg["surface_filter"],
        "smoothing_mm": float(cfg["surface_smoothing_mm"]),
        "nozzle_diameter_mm": float(cfg["nozzle_diameter_mm"]),
        "mesh_mode": cfg["mesh_mode"],
        "mesh_analysis": (
            {
                "sample_count": adaptive_mesh["sample_count"],
                "refinement_rounds": adaptive_mesh["refinement_rounds"],
                "top_triangle_count": int(len(adaptive_mesh["faces"])),
                "closed_triangle_count_before_logo": int(expected_terrain),
                "regular_closed_triangle_count": int(
                    expected_triangle_count(
                        geometry["rows"], geometry["cols"]
                    )
                ),
                "triangle_reduction_fraction": float(
                    1.0
                    - expected_terrain
                    / expected_triangle_count(
                        geometry["rows"], geometry["cols"]
                    )
                ),
                "error": adaptive_mesh["error"],
            }
            if adaptive_mesh is not None
            else None
        ),
        "relief_height_mode": cfg["relief_height_mode"],
        "height_recommendations": height_recommendations,
        "terrace_analysis": terrace_report,
        "local_relief_enhancement": local_enhancement_info,
        "logo": logo_info,
    }
    if cfg.get("write_3mf", True):
        configured_3mf = cfg.get("output_3mf")
        output_3mf_path = (
            Path(configured_3mf)
            if configured_3mf
            else output_path.with_suffix(".3mf")
        )
        result["output_3mf"] = write_standard_3mf_from_stl(
            output_path,
            output_3mf_path,
            {
                "Title": output_path.stem,
                "Application": "dem_to_hollow_stl_v7.py",
                "Description": "Print-aware lunar DEM relief",
                "SourceDEM": cfg["input_tif"],
                "ModelWidthMM": f"{geometry['model_width_mm']:.6f}",
                "ModelHeightMM": f"{geometry['model_height_mm']:.6f}",
                "ReliefHeightMM": f"{relief_height_mm:.6f}",
                "BaseThicknessMM": f"{float(cfg['base_thickness_mm']):.6f}",
                "SurfaceFilter": cfg["surface_filter"],
                "MeshMode": cfg["mesh_mode"],
                "MeshMaxZErrorMM": f"{float(cfg['mesh_max_z_error_mm']):.6f}",
                "LogoSurfaceMode": (
                    logo_info["surface_mode"] if logo_info else "none"
                ),
            },
        )
    else:
        result["output_3mf"] = None
    analysis_dir_value = cfg.get("analysis_output_dir")
    if analysis_dir_value:
        analysis_dir = Path(analysis_dir_value)
    else:
        analysis_dir = output_path.with_name(
            f"{output_path.stem}_v7_report"
        )
    analysis_dir.mkdir(parents=True, exist_ok=True)
    risk_map_paths = {}
    maximum_warning = max(cfg["terrace_warning_widths_mm"])
    for layer_height, terrace_map in terrace_maps.items():
        label = f"{layer_height:g}".replace(".", "p")
        risk_path = analysis_dir / f"terrace_risk_layer_{label}mm.png"
        write_terrace_risk_map(risk_path, terrace_map, maximum_warning)
        risk_map_paths[f"{layer_height:g}"] = str(risk_path)
    result["terrace_risk_maps"] = risk_map_paths
    if local_enhancement_info["enabled"]:
        difference_path = analysis_dir / "local_relief_adjustment.png"
        write_signed_difference_map(
            difference_path,
            local_adjustment,
            float(cfg["local_relief_error_limit_mm"]),
        )
        result["local_relief_difference_map"] = str(difference_path)
    else:
        result["local_relief_difference_map"] = None
    if adaptive_mesh is not None:
        mesh_error_path = analysis_dir / "adaptive_mesh_z_error.png"
        error_normalized = np.clip(
            adaptive_mesh["error_map"]
            / max(float(cfg["mesh_max_z_error_mm"]), 1e-6),
            0.0,
            1.0,
        )
        mesh_error_image = cv2.applyColorMap(
            np.round(error_normalized * 255).astype(np.uint8),
            cv2.COLORMAP_TURBO,
        )
        if not cv2.imwrite(str(mesh_error_path), mesh_error_image):
            raise RuntimeError(
                f"Failed to write adaptive mesh error map: {mesh_error_path}"
            )
        result["adaptive_mesh_error_map"] = str(mesh_error_path)
    else:
        result["adaptive_mesh_error_map"] = None
    result["analysis_report_json"] = str(analysis_dir / "analysis_report.json")
    with Path(result["analysis_report_json"]).open(
        "w", encoding="utf-8"
    ) as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
    print_report(result)
    return result


def print_report(result: dict) -> None:
    print("\nDone: DEM terrain STL v7")
    print(f"Output: {result['output_stl']}")
    print(f"Profile: {result['profile']}")
    print(
        f"Source grid: {result['source_cols']} x {result['source_rows']} "
        f"({result['pixel_x_m']:.3f} x {result['pixel_y_m']:.3f} m/cell)"
    )
    print(f"Output grid: {result['cols']} x {result['rows']}")
    print(
        f"Output XY pitch: {result['pitch_x_mm']:.3f} x "
        f"{result['pitch_y_mm']:.3f} mm"
    )
    print(
        f"Model XY size: {result['model_width_mm']:.2f} x "
        f"{result['model_height_mm']:.2f} mm"
    )
    print(
        f"Raw elevation: {result['raw_min_m']:.2f} .. "
        f"{result['raw_max_m']:.2f} m (range {result['raw_range_m']:.2f} m)"
    )
    print(f"Surface filter: {result['surface_filter']}")
    if result["surface_filter"] == "gaussian":
        print(f"Gaussian sigma: {result['smoothing_mm']:.3f} mm")
    print(f"True-scale processed relief: {result['true_scale_relief_mm']:.3f} mm")
    print(f"Final relief height: {result['relief_height_mm']:.3f} mm")
    recommendations = result["height_recommendations"]
    print(
        "Recommended relief heights "
        "(scientific / print-balanced / visual / display): "
        f"{recommendations['scientific_mm']:.2f} / "
        f"{recommendations['balanced_mm']:.2f} / "
        f"{recommendations['visual_mm']:.2f} / "
        f"{recommendations['display_mm']:.2f} mm"
    )
    visual = recommendations["visual_analysis"]
    print(
        "Visual terrain analysis: "
        f"flat {visual['flat_fraction'] * 100:.1f}%, "
        f"strong edges {visual['edge_fraction'] * 100:.1f}%, "
        f"detail P95 {visual['detail_p95_mm']:.3f} mm, "
        f"complexity {visual['scores']['complexity']:.3f}"
    )
    print("Visual recommendation: " + "；".join(visual["reasons"]))
    if not recommendations["balanced_target_met"]:
        print(
            "Warning: balanced terrace target was not reached within the "
            "configured relief-height range."
        )
    print(f"Effective Z exaggeration: {result['effective_exaggeration']:.3f}x")
    print(f"Total model height: {result['total_height_mm']:.3f} mm")
    print(f"Triangles: {result['triangle_count']:,}")
    if result["mesh_analysis"] is not None:
        mesh = result["mesh_analysis"]
        error = mesh["error"]
        print(
            "Adaptive mesh: "
            f"{mesh['sample_count']:,} samples, "
            f"{mesh['top_triangle_count']:,} top triangles, "
            f"{mesh['triangle_reduction_fraction'] * 100:.1f}% "
            "closed-mesh triangle reduction"
        )
        print(
            "Adaptive mesh Z error: "
            f"RMS {error['rmse_mm']:.4f} mm, "
            f"P95 {error['p95_mm']:.4f} mm, "
            f"max {error['max_mm']:.4f} mm"
        )
    print(f"STL size: {result['file_size_mb']:.2f} MB")
    if result.get("output_3mf") is not None:
        output_3mf = result["output_3mf"]
        print(
            f"3MF: {output_3mf['path']} "
            f"({output_3mf['file_size_mb']:.2f} MB, "
            f"unit={output_3mf['unit']})"
        )
    print(f"Closed-volume estimate: {result['volume_cm3']:.2f} cm^3")
    print(
        "Relief layers: "
        f"{result['relief_height_mm'] / 0.08:.1f} @0.08 mm, "
        f"{result['relief_height_mm'] / 0.12:.1f} @0.12 mm, "
        f"{result['relief_height_mm'] / 0.16:.1f} @0.16 mm"
    )
    terrace_layers = result["terrace_analysis"]["layers"]
    for layer_key, metrics in terrace_layers.items():
        print(
            f"Terrace estimate @{metrics['layer_height_mm']:.2f} mm: "
            f"P50 {metrics['p50_mm']:.3f} mm, "
            f"P90 {metrics['p90_mm']:.3f} mm, "
            f"P95 {metrics['p95_mm']:.3f} mm"
        )
    print(f"Analysis JSON: {result['analysis_report_json']}")
    print(
        "Terrace risk maps: "
        + ", ".join(result["terrace_risk_maps"].values())
    )
    enhancement = result["local_relief_enhancement"]
    if enhancement["enabled"]:
        print(
            "Local relief enhancement: "
            f"{enhancement['changed_fraction'] * 100:.1f}% adjusted, "
            f"RMS {enhancement['rms_adjustment_mm']:.4f} mm, "
            f"max {enhancement['max_adjustment_mm']:.4f} mm"
        )
        print(
            "Local relief difference map: "
            f"{result['local_relief_difference_map']}"
        )

    if result.get("logo") is not None:
        logo = result["logo"]
        final_min = logo["final_min_mm"]
        final_max = logo["final_max_mm"]
        final_size = logo["final_size_mm"]
        print(f"Logo source PNG: {logo['path']}")
        print(
            f"Logo anchor/rotation: {logo['anchor']} / "
            f"{logo['rotation_deg']:.2f} deg"
        )
        print(
            f"Logo surface mode: {logo['surface_mode']}; "
            f"local raise {logo['measured_raise_min_mm']:.3f}.."
            f"{logo['measured_raise_max_mm']:.3f} mm; "
            f"embed {logo['measured_embed_min_mm']:.3f}.."
            f"{logo['measured_embed_max_mm']:.3f} mm"
        )
        print(
            f"Logo final size: {final_size[0]:.2f} x {final_size[1]:.2f} x "
            f"{final_size[2]:.2f} mm"
        )
        print(
            f"Logo bounds: X {final_min[0]:.2f}..{final_max[0]:.2f}, "
            f"Y {final_min[1]:.2f}..{final_max[1]:.2f}, "
            f"Z {final_min[2]:.2f}..{final_max[2]:.2f} mm"
        )
        print(
            f"Logo terrain top/embed: {logo['terrain_top_mm']:.2f} / "
            f"{logo['embed_mm']:.2f} mm"
        )

    pitch = min(result["pitch_x_mm"], result["pitch_y_mm"])
    nozzle = result["nozzle_diameter_mm"]
    if pitch < nozzle * 0.75:
        print(
            "Warning: XY mesh pitch is substantially finer than the configured "
            "nozzle; this may increase slicing cost without visible detail."
        )


# ============================================================
# Research 模式：滤波对照与误差预算选点
# ============================================================
def prepare_dem_at_pitch(config: dict, requested_pitch_mm: float):
    """为误差评估生成指定物理间距的、经过同样预处理的 DEM。"""
    cfg = resolved_config(dict(config, xy_resolution_mm=requested_pitch_mm))
    with rasterio.open(cfg["input_tif"]) as src:
        geometry = output_geometry(
            source_rows=src.height,
            source_cols=src.width,
            pixel_x_m=math.hypot(src.transform.a, src.transform.d),
            pixel_y_m=math.hypot(src.transform.b, src.transform.e),
            length_mm=float(cfg["length_mm"]),
            width_mm=float(cfg["width_mm"]),
            force_fit_size=bool(cfg["force_fit_size"]),
            requested_pitch_mm=requested_pitch_mm,
        )

    dem, _ = read_and_resample_dem(
        cfg["input_tif"], geometry["rows"], geometry["cols"]
    )
    if cfg.get("flip_vertical", True):
        dem = np.flipud(dem)
    if cfg.get("min_elevation") is not None:
        dem = np.maximum(dem, float(cfg["min_elevation"]))
    if cfg.get("max_elevation") is not None:
        dem = np.minimum(dem, float(cfg["max_elevation"]))
    if cfg.get("remove_single_pixel_spikes", True):
        dem = median_filter_3x3(dem)
    dem = filter_dem_surface(
        dem,
        cfg,
        geometry["pitch_x_mm"],
        geometry["pitch_y_mm"],
    )
    return dem, geometry


def select_representative_validation_crop(
    relief_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
    crop_size_mm: float,
    layer_height_mm: float,
    minimum_slope: float,
) -> tuple[slice, slice, dict]:
    """
    自动选择同时具有缓坡层片风险和局部高差的验证区域。

    评分不会只选择完全平坦月海，也不会只选择最陡峭的高峰。
    """
    rows, cols = relief_mm.shape
    crop_rows = min(rows, max(8, int(round(crop_size_mm / pitch_y_mm)) + 1))
    crop_cols = min(cols, max(8, int(round(crop_size_mm / pitch_x_mm)) + 1))

    if crop_rows == rows and crop_cols == cols:
        selection = {
            "row_start": 0,
            "row_end_exclusive": rows,
            "col_start": 0,
            "col_end_exclusive": cols,
            "width_mm": float((cols - 1) * pitch_x_mm),
            "height_mm": float((rows - 1) * pitch_y_mm),
            "score": None,
            "baseline_relief_range_mm": float(np.ptp(relief_mm)),
        }
        return slice(0, rows), slice(0, cols), selection

    slope = terrain_slope(relief_mm, pitch_x_mm, pitch_y_mm)
    risk = np.zeros_like(slope, dtype=np.float32)
    valid = slope >= minimum_slope
    risk[valid] = np.clip(
        layer_height_mm / slope[valid] / 2.0,
        0.0,
        1.0,
    )

    kernel = (crop_cols, crop_rows)
    relief = np.asarray(relief_mm, dtype=np.float32)
    local_mean = cv2.boxFilter(
        relief, cv2.CV_32F, kernel, normalize=True, borderType=cv2.BORDER_REFLECT
    )
    local_mean_square = cv2.boxFilter(
        relief * relief,
        cv2.CV_32F,
        kernel,
        normalize=True,
        borderType=cv2.BORDER_REFLECT,
    )
    local_std = np.sqrt(
        np.maximum(local_mean_square - local_mean * local_mean, 0.0)
    )
    risk_mean = cv2.boxFilter(
        risk, cv2.CV_32F, kernel, normalize=True, borderType=cv2.BORDER_REFLECT
    )

    std_scale = float(np.percentile(local_std, 95.0))
    std_score = np.clip(local_std / max(std_scale, 1e-6), 0.0, 1.0)
    score = risk_mean * (0.35 + 0.65 * std_score)

    half_rows = crop_rows // 2
    half_cols = crop_cols // 2
    valid_scores = score.copy()
    valid_scores[:half_rows, :] = -1
    valid_scores[rows - (crop_rows - half_rows) + 1 :, :] = -1
    valid_scores[:, :half_cols] = -1
    valid_scores[:, cols - (crop_cols - half_cols) + 1 :] = -1
    center_row, center_col = np.unravel_index(
        int(np.argmax(valid_scores)), valid_scores.shape
    )

    row_start = int(np.clip(center_row - half_rows, 0, rows - crop_rows))
    col_start = int(np.clip(center_col - half_cols, 0, cols - crop_cols))
    row_slice = slice(row_start, row_start + crop_rows)
    col_slice = slice(col_start, col_start + crop_cols)
    selection = {
        "row_start": row_start,
        "row_end_exclusive": row_start + crop_rows,
        "col_start": col_start,
        "col_end_exclusive": col_start + crop_cols,
        "width_mm": float((crop_cols - 1) * pitch_x_mm),
        "height_mm": float((crop_rows - 1) * pitch_y_mm),
        "score": float(score[center_row, center_col]),
        "baseline_relief_range_mm": float(
            np.ptp(relief_mm[row_slice, col_slice])
        ),
    }
    return row_slice, col_slice, selection


def write_closed_relief_stl(
    path: Path,
    relief_mm: np.ndarray,
    pitch_x_mm: float,
    pitch_y_mm: float,
    base_thickness_mm: float,
) -> int:
    """把已经处于毫米空间的局部 relief 写成闭合验证片。"""
    rows, cols = relief_mm.shape
    xs = np.arange(cols, dtype=np.float32) * float(pitch_x_mm)
    ys = np.arange(rows, dtype=np.float32) * float(pitch_y_mm)
    top_z = np.asarray(relief_mm, dtype=np.float32) + float(base_thickness_mm)

    def write_model(output):
        count = write_grid_surface(output, xs, ys, top_z)
        count += write_side_walls_and_bottom(output, xs, ys, top_z)
        return count

    path.parent.mkdir(parents=True, exist_ok=True)
    triangle_count = write_binary_stl_stream(str(path), write_model)
    expected = expected_triangle_count(rows, cols)
    if triangle_count != expected:
        raise RuntimeError(
            f"Validation STL triangle mismatch: {triangle_count} != {expected}"
        )
    return triangle_count


def run_validation_experiment(config: dict) -> dict:
    """为同一 DEM 选区生成四张 100 mm 参数矩阵验证片。"""
    cfg = resolved_config(config)
    output_dir = Path(cfg["validation_output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)

    dem, geometry = prepare_dem_at_pitch(cfg, float(cfg["xy_resolution_mm"]))
    processed_min = float(np.min(dem))
    processed_range = float(np.ptp(dem))
    if processed_range <= 0:
        raise ValueError("Validation DEM became flat")
    normalized = ((dem - processed_min) / processed_range).astype(np.float32)

    horizontal_scale_x = geometry["model_width_mm"] / geometry["real_width_m"]
    horizontal_scale_y = geometry["model_height_mm"] / geometry["real_height_m"]
    mean_horizontal_scale = (horizontal_scale_x + horizontal_scale_y) / 2.0
    true_scale_relief_mm = processed_range * mean_horizontal_scale
    recommendations = recommend_relief_heights(
        normalized,
        geometry["pitch_x_mm"],
        geometry["pitch_y_mm"],
        true_scale_relief_mm,
        cfg,
    )
    if cfg["z_mode"] == "target_height":
        if cfg["relief_height_mode"] == "auto_printability":
            relief_height = float(recommendations["balanced_mm"])
        elif cfg["relief_height_mode"] == "auto_visual":
            relief_height = float(recommendations["visual_mm"])
        else:
            relief_height = float(cfg["target_relief_height_mm"])
    else:
        relief_height = true_scale_relief_mm * float(cfg["z_exaggeration"])

    baseline = normalized * relief_height
    row_slice, col_slice, selection = select_representative_validation_crop(
        baseline,
        geometry["pitch_x_mm"],
        geometry["pitch_y_mm"],
        float(cfg["validation_size_mm"]),
        float(cfg["candidate_layer_heights_mm"][0]),
        float(cfg["terrace_minimum_slope"]),
    )

    # A 是正式基线；B/C 比较增强强度；C/D 比较局部分析尺度。
    variant_specs = [
        {
            "id": "A",
            "filename": "A_baseline_bilateral.stl",
            "description": "双边滤波基线，不进行局部 Z 增强",
            "enabled": False,
            "scale_mm": float(cfg["local_relief_scale_mm"]),
            "gain_max": 1.0,
            "error_limit_mm": 0.0,
        },
        {
            "id": "B",
            "filename": "B_local_conservative.stl",
            "description": "3 mm 局部尺度，保守增强",
            "enabled": True,
            "scale_mm": 3.0,
            "gain_max": 1.6,
            "error_limit_mm": 0.10,
        },
        {
            "id": "C",
            "filename": "C_local_balanced.stl",
            "description": "3 mm 局部尺度，较强增强",
            "enabled": True,
            "scale_mm": 3.0,
            "gain_max": 2.2,
            "error_limit_mm": 0.20,
        },
        {
            "id": "D",
            "filename": "D_broad_balanced.stl",
            "description": "6 mm 宽尺度，较强增强",
            "enabled": True,
            "scale_mm": 6.0,
            "gain_max": 2.2,
            "error_limit_mm": 0.20,
        },
    ]

    generated = []
    cropped_surfaces = []
    for spec in variant_specs:
        variant_cfg = dict(
            cfg,
            local_relief_enhancement_enabled=spec["enabled"],
            local_relief_scale_mm=spec["scale_mm"],
            local_relief_gain_max=spec["gain_max"],
            local_relief_error_limit_mm=max(spec["error_limit_mm"], 1e-6),
        )
        surface, enhancement_info, adjustment = enhance_local_relief(
            baseline,
            geometry["pitch_x_mm"],
            geometry["pitch_y_mm"],
            variant_cfg,
        )
        cropped_surfaces.append(surface[row_slice, col_slice].copy())
        spec["enhancement"] = enhancement_info
        spec["adjustment_crop"] = adjustment[row_slice, col_slice].copy()

    common_minimum = min(float(np.min(surface)) for surface in cropped_surfaces)
    primary_key = f"{cfg['candidate_layer_heights_mm'][0]:g}"
    for spec, surface in zip(variant_specs, cropped_surfaces):
        surface -= common_minimum
        stl_path = output_dir / spec["filename"]
        triangles = write_closed_relief_stl(
            stl_path,
            surface,
            geometry["pitch_x_mm"],
            geometry["pitch_y_mm"],
            float(cfg["base_thickness_mm"]),
        )
        terrace_report, _ = analyze_terracing(
            surface,
            geometry["pitch_x_mm"],
            geometry["pitch_y_mm"],
            cfg["candidate_layer_heights_mm"],
            cfg["terrace_warning_widths_mm"],
            float(cfg["terrace_minimum_slope"]),
        )
        preview_path = output_dir / f"{spec['id']}_hillshade.png"
        write_hillshade_preview(
            preview_path,
            surface,
            geometry["pitch_x_mm"],
            geometry["pitch_y_mm"],
        )
        difference_path = None
        if spec["enabled"]:
            difference_path = output_dir / f"{spec['id']}_minus_A_adjustment.png"
            write_signed_difference_map(
                difference_path,
                spec["adjustment_crop"],
                spec["error_limit_mm"],
            )
        generated.append(
            {
                key: value
                for key, value in spec.items()
                if key != "adjustment_crop"
            }
            | {
                "stl": str(stl_path),
                "triangles": triangles,
                "terrace_analysis": terrace_report,
                "preview": str(preview_path),
                "difference_map": (
                    str(difference_path) if difference_path else None
                ),
            }
        )

    report = {
        "v7_validation": "local_relief_four_variant_matrix",
        "input_tif": cfg["input_tif"],
        "relief_height_mm": relief_height,
        "pitch_x_mm": float(geometry["pitch_x_mm"]),
        "pitch_y_mm": float(geometry["pitch_y_mm"]),
        "selection": selection,
        "height_recommendations": recommendations,
        "variants": generated,
    }
    report_path = output_dir / "validation_report.json"
    with report_path.open("w", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)

    markdown_path = output_dir / "README.md"
    with markdown_path.open("w", encoding="utf-8") as output:
        output.write("# v7 虹湾 100 mm 四参数对比验证\n\n")
        output.write(
            "四个 STL 使用完全相同的 DEM 区域、XY 尺寸、浮雕高度、底板和"
            "网格，只改变局部 Z 增强策略。\n\n"
        )
        output.write(
            "| 版本 | 算法 | 最大调整 (mm) | RMS (mm) | "
            f"P50 台阶 @{cfg['candidate_layer_heights_mm'][0]:.2f} mm |\n"
        )
        output.write("|---|---|---:|---:|---:|\n")
        for row in generated:
            enhancement = row["enhancement"]
            terrace = row["terrace_analysis"]["layers"][primary_key]
            output.write(
                f"| {row['id']} | {row['description']} | "
                f"{enhancement['max_adjustment_mm']:.4f} | "
                f"{enhancement['rms_adjustment_mm']:.4f} | "
                f"{terrace['p50_mm']:.3f} mm |\n"
            )
        output.write(
            "\n建议在同一块板上按 2×2 排布，模型间距至少 5 mm。使用同一"
            "材料、同一 Process 预设和固定 0.08 mm 层高；关闭可变层高、"
            "熨烫和支撑。请分别记录层片、低矮山峰辨识度和不自然锐化。\n"
        )

    print("\nv7 four-variant validation experiment complete")
    for row in generated:
        print(f"{row['id']}: {row['stl']}")
    print(f"Report: {report_path}")
    print(f"Instructions: {markdown_path}")
    return report


def choose_error_budget_pitch(config: dict) -> tuple[float, list[dict]]:
    """
    选择满足 P95 表面误差和坑缘误差限制的最粗网格。

    误差以最终打印模型的 Z 毫米计算，而不是 DEM 的原始米。
    """
    cfg = resolved_config(config)
    reference_pitch = float(cfg["error_budget_reference_pitch_mm"])
    reference_dem, reference_geometry = prepare_dem_at_pitch(
        cfg, reference_pitch
    )
    reference_range = float(np.ptp(reference_dem))
    if reference_range <= 0:
        raise ValueError("Reference DEM is flat")

    if cfg["z_mode"] == "target_height":
        z_scale = float(cfg["target_relief_height_mm"]) / reference_range
    else:
        horizontal_x = (
            reference_geometry["model_width_mm"]
            / reference_geometry["real_width_m"]
        )
        horizontal_y = (
            reference_geometry["model_height_mm"]
            / reference_geometry["real_height_m"]
        )
        z_scale = (
            (horizontal_x + horizontal_y)
            / 2.0
            * float(cfg["z_exaggeration"])
        )

    grad_y, grad_x = np.gradient(reference_dem)
    gradient = np.hypot(grad_x, grad_y)
    rim_threshold = float(np.percentile(gradient, 80.0))
    rim_mask = gradient >= rim_threshold

    candidate_pitches = sorted(
        {
            float(value)
            for value in cfg["error_budget_candidate_pitches_mm"]
            if float(value) >= reference_pitch
        }
    )
    if not candidate_pitches:
        raise ValueError("No valid error-budget candidate pitches")

    evaluations = []
    selected_pitch = candidate_pitches[0]
    found_passing = False
    for pitch in candidate_pitches:
        candidate_dem, geometry = prepare_dem_at_pitch(cfg, pitch)
        reconstructed = cv2.resize(
            candidate_dem,
            (reference_dem.shape[1], reference_dem.shape[0]),
            interpolation=cv2.INTER_LINEAR,
        )
        error_mm = np.abs(reconstructed - reference_dem) * z_scale
        rim_error = error_mm[rim_mask]
        metrics = {
            "requested_pitch_mm": pitch,
            "actual_pitch_x_mm": float(geometry["pitch_x_mm"]),
            "actual_pitch_y_mm": float(geometry["pitch_y_mm"]),
            "grid_cols": int(geometry["cols"]),
            "grid_rows": int(geometry["rows"]),
            "rmse_mm": float(np.sqrt(np.mean(error_mm**2))),
            "p95_mm": float(np.percentile(error_mm, 95.0)),
            "max_mm": float(np.max(error_mm)),
            "rim_p95_mm": float(np.percentile(rim_error, 95.0)),
        }
        metrics["passes"] = bool(
            metrics["p95_mm"] <= float(cfg["error_budget_p95_mm"])
            and metrics["rim_p95_mm"]
            <= float(cfg["error_budget_rim_p95_mm"])
        )
        evaluations.append(metrics)
        if metrics["passes"]:
            selected_pitch = pitch
            found_passing = True

    # 若没有候选值通过，使用最细候选值并在报告中明确标记。
    if not found_passing:
        selected_pitch = candidate_pitches[0]
    return selected_pitch, evaluations


def research_result_summary(name: str, result: dict) -> dict:
    return {
        "variant": name,
        "output_stl": result["output_stl"],
        "surface_filter": result["surface_filter"],
        "grid_cols": int(result["cols"]),
        "grid_rows": int(result["rows"]),
        "pitch_x_mm": float(result["pitch_x_mm"]),
        "pitch_y_mm": float(result["pitch_y_mm"]),
        "triangles": int(result["triangle_count"]),
        "stl_size_mb": float(result["file_size_mb"]),
        "closed_volume_cm3": float(result["volume_cm3"]),
        "relief_height_mm": float(result["relief_height_mm"]),
        "effective_z_exaggeration": float(result["effective_exaggeration"]),
        "total_height_mm": float(result["total_height_mm"]),
    }


def run_research_experiment(config: dict) -> dict:
    """生成三种 STL，并写出机器可读的实验对比报告。"""
    base = resolved_config(config)
    output_dir = Path(base["research_output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)
    fixed_pitch = float(base["xy_resolution_mm"])

    variants = []
    gaussian_cfg = dict(
        base,
        research_mode=False,
        surface_filter="gaussian",
        xy_resolution_mm=fixed_pitch,
        output_stl=str(output_dir / "copernicus_gaussian.stl"),
    )
    gaussian_result = build_solid_dem_stl(gaussian_cfg)
    variants.append(research_result_summary("gaussian", gaussian_result))

    bilateral_cfg = dict(
        base,
        research_mode=False,
        surface_filter="bilateral",
        xy_resolution_mm=fixed_pitch,
        output_stl=str(output_dir / "copernicus_bilateral.stl"),
    )
    bilateral_result = build_solid_dem_stl(bilateral_cfg)
    variants.append(research_result_summary("bilateral", bilateral_result))

    error_cfg = dict(base, research_mode=False, surface_filter="bilateral")
    selected_pitch, error_evaluations = choose_error_budget_pitch(error_cfg)
    error_cfg.update(
        xy_resolution_mm=selected_pitch,
        output_stl=str(output_dir / "copernicus_error_budget.stl"),
    )
    error_result = build_solid_dem_stl(error_cfg)
    error_summary = research_result_summary("error_budget", error_result)
    error_summary["selected_requested_pitch_mm"] = selected_pitch
    variants.append(error_summary)

    report = {
        "input_tif": base["input_tif"],
        "z_mode": base["z_mode"],
        "target_relief_height_mm": base.get("target_relief_height_mm"),
        "fixed_pitch_mm": fixed_pitch,
        "error_budget": {
            "reference_pitch_mm": float(
                base["error_budget_reference_pitch_mm"]
            ),
            "p95_limit_mm": float(base["error_budget_p95_mm"]),
            "rim_p95_limit_mm": float(base["error_budget_rim_p95_mm"]),
            "selected_pitch_mm": selected_pitch,
            "candidates": error_evaluations,
        },
        "variants": variants,
    }
    report["comparison"] = {
        "error_budget_vs_bilateral_triangle_reduction_pct": (
            1.0
            - error_summary["triangles"]
            / research_result_summary("bilateral", bilateral_result)["triangles"]
        )
        * 100.0,
        "error_budget_vs_bilateral_stl_reduction_pct": (
            1.0
            - error_summary["stl_size_mb"]
            / research_result_summary("bilateral", bilateral_result)["stl_size_mb"]
        )
        * 100.0,
    }

    json_path = output_dir / "research_report.json"
    csv_path = output_dir / "research_report.csv"
    markdown_path = output_dir / "research_report.md"
    with json_path.open("w", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
    with csv_path.open("w", encoding="utf-8", newline="") as output:
        fieldnames = list(
            dict.fromkeys(key for row in variants for key in row.keys())
        )
        writer = csv.DictWriter(output, fieldnames=fieldnames)
        writer.writeheader()
        for row in variants:
            writer.writerow(
                {key: row.get(key, "") for key in fieldnames}
            )
    with markdown_path.open("w", encoding="utf-8") as output:
        output.write("# DEM to STL v7 research report\n\n")
        output.write(
            "| Variant | Filter | Grid | Pitch (mm) | Triangles | STL (MB) |\n"
        )
        output.write("|---|---|---:|---:|---:|---:|\n")
        for row in variants:
            output.write(
                f"| {row['variant']} | {row['surface_filter']} | "
                f"{row['grid_cols']}×{row['grid_rows']} | "
                f"{row['pitch_x_mm']:.3f} | {row['triangles']:,} | "
                f"{row['stl_size_mb']:.2f} |\n"
            )
        output.write("\n## Error-budget candidates\n\n")
        output.write(
            "| Requested pitch (mm) | P95 (mm) | Rim P95 (mm) | "
            "Max (mm) | Pass |\n"
        )
        output.write("|---:|---:|---:|---:|:---:|\n")
        for row in error_evaluations:
            output.write(
                f"| {row['requested_pitch_mm']:.2f} | "
                f"{row['p95_mm']:.4f} | {row['rim_p95_mm']:.4f} | "
                f"{row['max_mm']:.4f} | "
                f"{'yes' if row['passes'] else 'no'} |\n"
            )
        output.write(
            "\nSelected error-budget pitch: "
            f"**{selected_pitch:.3f} mm**.\n\n"
        )
        output.write(
            "Compared with the fixed-pitch bilateral version, the selected "
            "error-budget model reduces triangles by "
            f"**{report['comparison']['error_budget_vs_bilateral_triangle_reduction_pct']:.1f}%** "
            "and STL size by "
            f"**{report['comparison']['error_budget_vs_bilateral_stl_reduction_pct']:.1f}%**.\n"
        )

    print("\nResearch experiment complete")
    print(f"JSON report: {json_path}")
    print(f"CSV report: {csv_path}")
    print(f"Markdown report: {markdown_path}")
    print(f"Error-budget selected pitch: {selected_pitch:.3f} mm")
    return report


def format_size_for_filename(value: float) -> str:
    """把毫米尺寸转成稳定、简洁且适合文件名的文本。"""
    return f"{float(value):.6f}".rstrip("0").rstrip(".")


def automatic_output_stl(input_path: Path, config: dict) -> Path:
    """按“原名_长x宽_print_aware.stl”规则生成输出路径。"""
    length = format_size_for_filename(config["length_mm"])
    width = format_size_for_filename(config["width_mm"])
    output_dir = Path(config.get("output_dir") or input_path.parent)
    return output_dir / f"{input_path.stem}_{length}x{width}_print_aware.stl"


def natural_path_key(path: Path):
    """让 2.tif 排在 10.tif 前，同时兼容中文文件名。"""
    return [
        int(part) if part.isdigit() else part.casefold()
        for part in re.split(r"(\d+)", path.name)
    ]


def discover_input_tifs(input_value: str | os.PathLike, recursive: bool) -> list[Path]:
    """解析单文件或目录输入，并返回确定排序后的 GeoTIFF 列表。"""
    input_path = Path(input_value)
    if input_path.is_file():
        if input_path.suffix.lower() not in {".tif", ".tiff"}:
            raise ValueError(f"Input is not a .tif/.tiff file: {input_path}")
        return [input_path]
    if not input_path.is_dir():
        raise FileNotFoundError(f"Input file or directory not found: {input_path}")

    candidates = input_path.rglob("*") if recursive else input_path.iterdir()
    files = [
        path
        for path in candidates
        if path.is_file() and path.suffix.lower() in {".tif", ".tiff"}
    ]
    files.sort(key=natural_path_key)
    if not files:
        scope = "及其子目录" if recursive else ""
        raise FileNotFoundError(f"No .tif/.tiff files found in {input_path}{scope}")
    return files


def format_elapsed(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def run_batch(config: dict) -> dict:
    """批量生成 STL；单个文件失败时可记录错误后继续处理下一项。"""
    input_root = Path(config["input_tif"])
    recursive = bool(config.get("batch_recursive", False))
    files = discover_input_tifs(input_root, recursive)
    directory_mode = input_root.is_dir()
    output_dir = Path(config.get("output_dir") or input_root.parent)
    output_dir.mkdir(parents=True, exist_ok=True)

    total = len(files)
    started = time.perf_counter()
    succeeded = []
    failed = []
    print("\n" + "=" * 68)
    print(f"DEM 批处理 v7：发现 {total} 个 GeoTIFF")
    print(f"输入：{input_root}")
    print(f"输出：{output_dir}")
    print("=" * 68, flush=True)

    for index, input_path in enumerate(files, start=1):
        percent = index / total * 100.0
        item_started = time.perf_counter()
        item_config = dict(config)
        item_config["input_tif"] = str(input_path)
        explicit_output = config.get("output_stl")
        if directory_mode or not explicit_output:
            output_stl = automatic_output_stl(input_path, config)
        else:
            output_stl = Path(explicit_output)
        item_config["output_stl"] = str(output_stl)
        # 每个模型必须拥有独立的伴随文件，避免沿用固定路径造成覆盖。
        item_config["output_3mf"] = None
        item_config["analysis_output_dir"] = None

        print("\n" + "-" * 68)
        print(
            f"[{index}/{total}] {percent:6.2f}%  开始：{input_path.name}",
            flush=True,
        )
        print(f"目标：{output_stl}", flush=True)
        try:
            result = build_solid_dem_stl(item_config)
            elapsed = time.perf_counter() - item_started
            succeeded.append(
                {
                    "input_tif": str(input_path),
                    "output_stl": result["output_stl"],
                    "output_3mf": (
                        result["output_3mf"]["path"]
                        if result.get("output_3mf")
                        else None
                    ),
                    "triangle_count": int(result["triangle_count"]),
                    "file_size_mb": float(result["file_size_mb"]),
                    "relief_height_mm": float(result["relief_height_mm"]),
                    "relief_height_mode": result["relief_height_mode"],
                    "visual_recommended_height_mm": float(
                        result["height_recommendations"]["visual_mm"]
                    ),
                    "visual_analysis": result["height_recommendations"][
                        "visual_analysis"
                    ],
                    "elapsed_seconds": elapsed,
                }
            )
            print(
                f"[{index}/{total}] 完成，用时 {format_elapsed(elapsed)}；"
                f"总进度 {percent:.2f}%",
                flush=True,
            )
        except Exception as exc:
            elapsed = time.perf_counter() - item_started
            failure = {
                "input_tif": str(input_path),
                "output_stl": str(output_stl),
                "error_type": type(exc).__name__,
                "error": str(exc),
                "elapsed_seconds": elapsed,
            }
            failed.append(failure)
            print(
                f"[{index}/{total}] 失败，用时 {format_elapsed(elapsed)}："
                f"{type(exc).__name__}: {exc}",
                flush=True,
            )
            if not config.get("batch_continue_on_error", True):
                raise

        print(
            f"累计用时：{format_elapsed(time.perf_counter() - started)}；"
            f"成功 {len(succeeded)}，失败 {len(failed)}",
            flush=True,
        )

    report = {
        "version": "v7",
        "input": str(input_root),
        "output_dir": str(output_dir),
        "recursive": recursive,
        "total": total,
        "success_count": len(succeeded),
        "failure_count": len(failed),
        "elapsed_seconds": time.perf_counter() - started,
        "succeeded": succeeded,
        "failed": failed,
    }
    report_path = output_dir / "batch_report.json"
    with report_path.open("w", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
    report["report_path"] = str(report_path)

    print("\n" + "=" * 68)
    print(
        f"批处理结束：共 {total}，成功 {len(succeeded)}，"
        f"失败 {len(failed)}，耗时 {format_elapsed(report['elapsed_seconds'])}"
    )
    print(f"汇总报告：{report_path}")
    print("=" * 68)
    return report


def main():
    input_path = Path(CONFIG["input_tif"])
    if input_path.is_dir():
        if CONFIG.get("validation_mode", False) or CONFIG.get(
            "research_mode", False
        ):
            raise ValueError("目录批处理不能同时启用 validation/research mode")
        run_batch(CONFIG)
    elif CONFIG.get("validation_mode", False):
        run_validation_experiment(CONFIG)
    elif CONFIG.get("research_mode", False):
        run_research_experiment(CONFIG)
    else:
        # 单文件也经过同一批处理入口，因此拥有一致的自动命名和进度输出。
        run_batch(CONFIG)


if __name__ == "__main__":
    main()
