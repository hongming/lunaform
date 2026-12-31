# Third-Party Notices / 第三方许可证声明

LunarForm 自有源码采用仓库根目录的 [MIT License](LICENSE)。依赖包、其二进制组件、数据和用户导入素材保留各自许可，不因本项目使用 MIT 而改为 MIT。

以下版本对应 `requirements-macos-py313.lock` 所记录的 macOS arm64 / Python 3.13 验证环境。实际安装版本变化时，请以该发行包的许可文本为准。

| 主要组件 | 验证版本 | 许可概要 | 上游项目 |
|---|---|---|---|
| CustomTkinter | 5.2.2 | MIT（以发行包 LICENSE 为准） | https://github.com/TomSchimansky/CustomTkinter |
| Pillow | 12.2.0 | MIT-CMU；捆绑组件见其文本 | https://python-pillow.github.io/ |
| NumPy | 2.4.4 | BSD-3-Clause 及附带组件许可 | https://numpy.org/ |
| Rasterio | 1.5.0 | BSD-3-Clause | https://rasterio.readthedocs.io/ |
| GDAL / Rasterio binary components | 由 Rasterio 轮子提供 | MIT/X 及各组件许可，见 GDAL 声明 | https://gdal.org/ |
| OpenCV / opencv-python | 4.13.0.92 | Apache-2.0，附带第三方声明 | https://github.com/opencv/opencv-python |
| Shapely | 2.1.2 | BSD-3-Clause | https://shapely.readthedocs.io/ |
| GEOS | 由 Shapely 轮子提供 | LGPL-2.1-or-later，见 LICENSE_GEOS | https://libgeos.org/ |
| Trimesh | 4.12.2 | MIT | https://github.com/mikedh/trimesh |
| Manifold3D | 3.5.2 | Apache-2.0 | https://github.com/elalish/manifold |
| Affine | 2.4.0 | BSD-3-Clause | https://github.com/rasterio/affine |
| Python / Tcl / Tk | 运行环境提供 | PSF 及 Tcl/Tk 各自许可 | https://www.python.org/ / https://www.tcl-lang.org/ |
| PyInstaller（构建工具） | 6.22.0 | GPL-2.0-or-later，含适用的 bootloader 例外 | https://pyinstaller.org/ |
| pytest（开发工具） | 9.0.3 | MIT | https://pytest.org/ |
| Tsukikage 月貌标注目录与 V5.1 环形山标注校准 | 1.8.3 (f94797e) | MIT License（Copyright (c) 2026 10deg）；IAU 行星命名数据为公有领域（USGS Astrogeology） | https://github.com/10deg/Tsukikage |

## 原始许可证文本

[licenses/README.md](licenses/README.md) 索引了 25 个已安装发行包的原始许可/版权文本，包括传递依赖与构建工具。OpenCV 第三方声明、Shapely 的 GEOS 许可、GDAL 文本以及 NumPy 捆绑组件许可均保留在相应子目录。这些文件按原文复制，不替代上游发行包的全部条款，也不代表仓库包含那些项目的源码或二进制。

源码安装通过 pip 获取依赖。自建/分发 App 时应保留这些许可文本，并核对实际 Python、Tk、二进制轮子及其他捆绑组件随包提供的许可；必要的上游源码和版权说明以对应版本项目及发行包为准。许可证文本快照不是二进制依赖的替代品。

## Tsukikage 标注数据

`dem_cropper/lunar_data/` 下的月貌名称、校准后的环形山显示中心和月海轮廓数据改编自
Tsukikage，采用 MIT License；许可原文随数据保存在
`dem_cropper/lunar_data/LICENSE-Tsukikage.txt`。

## 月球数据与 Logo

真实月球 DEM 不随本仓库分发，下载来源和数据使用条件见 README 中的 USGS 产品入口。开发样例由本仓库脚本数学合成，不是真实月球测量数据。

用户导入的商标、字体、Logo、照片或其他素材不属于本项目的 MIT 授权；使用及再分发须遵守其各自权利。
