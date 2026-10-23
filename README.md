**中文** | [English](README.en.md)

# 月面模型 · LunaForm

<img src="assets/app-icon-1024.png" alt="LunaForm icon" width="120">

**把真实的月球地形数据，变成可以拿在手中的模型**

**Turn real lunar terrain data into 3D-printable models**

LunaForm 是面向 macOS 的月球地形建模工具：打开真实月球高程数据，选择区域、调整外形与角度，生成具有底板和封闭侧壁的 STL，用于 3D 打印。支持简体中文与 English。

> 当前版本：**3.0.0 Preview 29 · Build 45**。已发布安装包面向 **Apple Silicon（M 系列）、macOS 14 或以上**；Intel Mac、Windows、Linux 尚未验证支持。

[下载安装包](https://github.com/hongming/lunaform/releases) · [反馈问题](https://github.com/hongming/lunaform/issues) · [开发指南](CONTRIBUTING.md) · [MIT 许可证](LICENSE)

## 功能

![正方形、长方形、圆形、六边形选区与角度调整示意](docs/screenshots/selection-shapes-overview.png)

- 本地地形阴影底图和高程灰度切换；放大后按当前视野补充高分辨率细节。
- 正方形、可调宽高比长方形、圆形、正六边形选区。
- 输入旋转角度、拖动金色手柄、±90°、恢复北向；导出记录中心、实际尺寸和方向。
- 局部投影裁切，保持水平宽高比例；模型宽度、浮雕高度、底板厚度、网格质量可调整。
- 可选 PNG Logo 浮雕，支持定位、缩放、旋转、平顶或融入地形，以及可替换 Logo 嵌件。
- 本机生成 STL，检查水密性、尺寸和正体积；三维预览、保存、交给切片软件打印。

地形、Logo 和 STL 处理均在本机完成，应用不会上传这些文件。获取 DEM 会打开外部网站；开发者发布时的 Apple 签名/公证需要联网。

## 安装与基本用法

普通用户无需安装 Python：

1. 在 [GitHub Releases](https://github.com/hongming/lunaform/releases) 下载 `LunaForm_…_arm64.dmg`；可用配套 `.sha256` 校验下载文件。
2. 打开 DMG，将“月面模型.app”拖入“应用程序”，然后启动。
3. **选择月面**：打开带月球地理参考的 GeoTIFF DEM，选择区域和形状；长方形输入“宽÷高”，可设置 0–360° 朝向。
4. **设计模型**：输入成品宽度、浮雕高度和底板等参数。圆形宽度指直径，六边形宽度指对边距离；高度随选区比例计算。按需添加 Logo。
5. **生成模型**：检查参数并在本机生成 STL，等待几何验证通过。
6. **预览与保存**：检查三维效果，点击“保存 STL…”选择输出位置；需要时在 Bambu Studio 或其他切片软件中打开。

生成结果先保存在临时工作目录中，**生成成功后仍需点击保存**。启用可替换 Logo 模块时，还应保留配套的 `_logo_insert.stl`。参数与验证结果随模型保存为 JSON 报告。

发布说明会注明安装包是否已完成 Developer ID 签名和 Apple 公证。源码自行构建的默认产物是本地测试签名，不等同于已公证的 Release 安装包。首次打开仍可能出现 macOS 正常的下载确认。

### 鼠标与触控板

| 操作 | 方法 |
|---|---|
| 缩放底图 | 鼠标滚轮或触控板双指滚动 |
| 平移底图 | 选择“平移”，按下触控板/鼠标左键并拖动；也支持右键拖动 |
| 临时平移 | 画布获得焦点后，按住空格并拖动 |
| 创建或调整选区 | 切回“选区”，拖动框选；拖动轮廓内移动，拖动白色手柄缩放 |
| 调整方向 | 拖动金色旋转手柄，或输入顺时针角度后按回车 |

旋转相对选区中心的**局部月球北向**。旋转圆形保持覆盖范围，改变成品内部地形朝向。设计预览显示北向箭头，方向参数写入报告；该箭头不会自动刻入实体。

## 月球 DEM 数据

应用需要的是**高程 GeoTIFF**，普通月球照片不能用于生成具有真实地形的模型。DEM 不随源码或 App 分发。

欢迎页提供 [USGS LRO LOLA 全球 118 m DEM](https://astrogeology.usgs.gov/search/map/moon_lro_lola_dem_118m) 的获取入口；全球文件约 8 GB。可先使用更小、带正确月球地理参考的 DEM。下载时请核对数据版本、单位、投影和提供方的使用说明。

打开全球数据会先生成总览缓存，放大后读取局部细节。选区内部缺失高程或超出覆盖范围时，应移动/缩小选区，不应把缺测区域当作有效地形。

模型的平面比例保持一致；**浮雕高度会决定垂直夸张程度**。旋转角度和局部投影均有明确方向/适用范围，大范围月面不能视作完全无投影变形的平面。三维屏幕预览用于检查，最终几何以导出的 STL 为准。

## Logo 文件要求（请单独检查）

Logo 是可选项。当前导入的是 **PNG 的二维轮廓**，不会按图片明暗生成灰阶浮雕。

| 项目 | 要求或建议 |
|---|---|
| 格式 | PNG；建议 RGBA 透明背景。JPEG、SVG 等请先转换 |
| 透明度 | 图案内部保持不透明，外部透明；不要只把背景涂白 |
| 轮廓 | 推荐纯色、边缘清晰的剪影；颜色本身不决定凸起高度 |
| 不透明 PNG | 无 alpha 的 RGB/灰度图按左上角像素推断背景；RGBA 若 alpha 全不透明，会被视为整块矩形 |
| 尺寸 | 无固定像素尺寸要求；建议从 512–2048 px、边缘清晰的原图开始，避免锯齿和过密轮廓 |
| 留白 | 四周留少量透明边距，避免大片无用留白；最终毫米尺寸以预览为准 |
| 小碎片与细线 | 小于默认轮廓面积阈值（20 px²）的碎片/孔洞可能被过滤；细线是否可打印取决于成品尺寸、喷嘴及切片设置 |
| 孔洞 | 支持轮廓内部孔洞；相邻边缘不要有仅单像素接触、破碎和大量噪点 |
| 放置范围 | Logo 和整个可替换嵌件都应在模型外轮廓内；圆形、六边形采用保守包围盒检查，边缘可能要求额外空间 |
| 打印连接 | 单独悬在地形上方或与主体不连接的图案可能无法合成一个有效实体；缩小、移动，或尝试“融入地形” |

透明 PNG 的 alpha 通道决定轮廓，包括半透明像素；阴影、柔边或发光也可能被提取。建议导出干净、无阴影的图案。过大的 Logo 或过细细节应在预览、切片和试打后确认。

“平顶／融入地形”和“可替换 Logo 模块”的几何含义见 [Logo 说明](docs/LOGO.md)。请确保你有使用和分发所导入 Logo 的权利。

## 从源码启动开发

当前验证环境为 macOS arm64、**CPython 3.13**。Python 必须支持 Tkinter，可先运行 `python3.13 -m tkinter` 检查是否出现窗口。没有窗口或提示缺少 `_tkinter` 时，需先安装带 Tk 支持的 Python。

```sh
git clone https://github.com/hongming/lunaform.git
cd lunaform
python3.13 -m venv .venv-gui
source .venv-gui/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-macos-py313.lock
python run_dem_cropper.py
```

`requirements-macos-py313.lock` 固定了已验证的运行、测试和打包依赖，便于复现。希望自行升级依赖时，可改用 `python -m pip install -r requirements-dev.txt`。仅运行界面可安装 `requirements-gui.txt`。

### 不下载真实 DEM 的快速体验

激活环境后生成开发样例：

```sh
python tools/create_demo_assets.py
python run_dem_cropper.py
```

在 App 中打开 `sample_data/synthetic_terrain.tif`，需要时导入 `sample_data/demo_logo.png`。**该 DEM 是数学函数生成的模拟地形，不是真实月球数据，仅用于开发验证。** 这些生成文件被 Git 忽略。

### 测试与构建

```sh
python -m pytest tests -q
# macOS 桌面会话中，连同原生界面回归一起运行：
RUN_GUI_TESTS=1 python -m pytest tests -q
# 本地构建，不需要开发者证书：
./build_macos_app.sh
```

App 位于 `dist/月面模型.app`。正式分发需要自己的 Developer ID Application 证书与 Apple 公证凭据，见 [发布与签名指南](docs/RELEASING.md)。证书和密码不包含在仓库中。

## 项目结构

```text
dem_cropper/                    GUI、选区、DEM、任务、预览和 STL 验证
run_dem_cropper.py              应用入口 / 独立 STL 工作进程入口
dem_to_hollow_stl_v7.py         地形网格与 Logo 几何核心
assets/                        图标和 macOS 显示名称本地化
tests/                         核心、几何、状态与原生界面回归测试
tools/create_demo_assets.py     合成 DEM / 透明 PNG 开发样例生成器
macos_build.py                 带时间戳重试的本地 PyInstaller 启动器
build_macos_app.sh              本地 App 构建
release_macos.sh                Developer ID 签名、Apple 公证和 DMG 发布
licenses/                      验证环境依赖的上游许可证文本
```

核心脚本也可用于批处理，见 [CLI 指南](docs/CLI.md)。其配置独立于 GUI；默认关闭 Logo，使用自己的数据前应检查 `CONFIG` 的输入、输出及尺寸。

## GitHub Releases 与源码分发

**App / DMG 不提交到 Git 仓库。** `.gitignore` 已排除构建产物、虚拟环境、DEM、模型、缓存和证书等。源码克隆者可以自行构建；普通用户从 Releases 下载安装包。

维护者应向相应 Release 上传已签名公证的 `LunaForm_…_arm64.dmg` 及对应 `.dmg.sha256`，并填写版本变更、系统要求、签名状态和已知问题。若额外分发 `.app`，请封装为保留 macOS 元数据的 ZIP，不要直接提交 App 文件夹到 Git。

## 许可证与第三方组件

LunaForm 源码采用 **[MIT License](LICENSE)**，保留现有版权声明。项目许可不替代依赖、月球数据或用户 Logo 各自的许可。

主要依赖包括 CustomTkinter、Pillow、NumPy、Rasterio/GDAL、OpenCV、Shapely/GEOS、Trimesh 和 Manifold3D。许可证、项目地址及验证版本见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)，完整的上游文本快照见 [licenses/](licenses/README.md)。GEOS、二进制轮子及其他捆绑组件需同时遵守各自条款；发布自建二进制时应随产物保留适用的第三方声明。

## 联系与贡献

- 开发者：褚红明 / Hongming Chu
- 邮箱：[hongming@gmail.com](mailto:hongming@gmail.com)
- 问题与建议：[GitHub Issues](https://github.com/hongming/lunaform/issues)
- 贡献步骤：[CONTRIBUTING.md](CONTRIBUTING.md)

反馈时建议提供版本、macOS/芯片型号、复现步骤及错误日志；分享日志前移除个人路径、凭据或不便公开的素材。
