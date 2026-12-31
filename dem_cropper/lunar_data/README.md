# 月面地貌标注数据

本目录的数据来自 Tsukikage（https://github.com/10deg/Tsukikage，MIT License，见 `LICENSE-Tsukikage.txt`），用于在 LunarForm 的月面预览上叠加地貌名称与轮廓：

| 文件 | 来源 | 说明 |
|---|---|---|
| `lunar_nomenclature.csv` | Tsukikage `src/moonlib/data/` | 10,466 条 IAU 月面地貌名录（英文名、中文名、经纬度、直径 km、类型、备注） |
| `lunar_nomenclature_meta.csv` | Tsukikage `src/moonlib/data/` | IAU 元数据；本应用只用 `English Name → Feature ID` 关联校准中心 |
| `crater_labels_v5_1.csv` | Tsukikage `web/map/crater_labels_v5_1.csv` | 环形坑显示中心 V5.1 校准表（按 Feature ID） |
| `moon_outlines.geojson` | Tsukikage `src/moonlib/data/` | 地貌轮廓几何与排版信息（为后续阶段预留） |
| `priority_features.csv` | Tsukikage `src/moonlib/data/` | 高权重地貌清单，用于标注排序 |
| `lunar100.csv` | Tsukikage `src/moonlib/data/` | Lunar 100 观测清单，用于标注排序 |

数据来源为 IAU 行星命名录（USGS Astrogeology，公有领域）及 Tsukikage 的整理与校准；详细出处与致谢见 Tsukikage 仓库 `ACKNOWLEDGEMENTS.md`。如需更新，直接替换同名文件即可，代码读取固定列名。
