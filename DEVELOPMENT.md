# LunarForm 开发指南与版本记录

[返回用户指南](README.md)

## 源码运行

需要 macOS 14 及以上、Apple Silicon（arm64）和带 Tcl/Tk 8.6 的 Python 3.13。进入本目录后执行：

```bash
python3.13 -m venv .venv-gui
source .venv-gui/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-macos-py313.lock
python -m pip check
python run_dem_cropper.py
```

`requirements-macos-py313.lock` 固定了已验证的运行、测试和 PyInstaller 打包依赖（macOS arm64 / CPython 3.13）。希望使用较宽松的版本范围时，可改用 `python -m pip install -r requirements-dev.txt`。仅运行界面可安装 `requirements-gui.txt`，但要打包 App 还需要 `requirements-dev.txt` 中的 PyInstaller。

应用不会自动加载完整 DEM 到内存。预览按需提取并缓存在 DEM 所在目录附近，后续打开优先使用缓存。

## 当前状态

- 当前测试版本：**3.0.0 Preview 31（Build 47）**
- 运行平台：macOS Apple Silicon（arm64）
- 默认语言：简体中文，可切换为 English
- 自动化测试：138 项（另有 18 项依赖桌面会话的 GUI 测试和 12 项子测试）
- App 和 DMG 均已签名并通过 Apple 公证（`dist/LunarForm_3.0.0_Preview31_arm64.dmg`）

首次启动会显示双语欢迎页，其中包含四步流程、隐私说明和 USGS LRO LOLA 全球 DEM 获取入口。“启动时显示此欢迎页”默认勾选；取消后可随时通过“关于 → 显示欢迎页…”重新打开。

## 后续待办

### 下一阶段

- [x] **首次启动欢迎页**：介绍四步流程、官方 DEM 来源、隐私、测试版信息和版权；支持双语切换，并可从 About 重新打开。
- [ ] **首次使用交互引导**：第一次进入月面和三维预览时，提示滚轮缩放、右键平移、左键旋转等操作。
- [ ] **生成失败恢复**：保留当前参数、显示用户可理解的失败原因，并提供一键重试。
- [ ] **最近使用记录**：记住最近打开的 DEM、Logo 和输出目录，减少重复选择。
- [ ] **未保存状态提醒**：离开“预览与保存”或关闭应用前，如果临时 STL 尚未保存，给出轻量提示。
- [ ] **真实预览体验完善**：显示完整精度渲染耗时、三角面数量和更明确的进行中状态，并继续验证大模型下的内存占用。

### 正式发布前

- [x] 使用 Apple Developer ID 对 App 和 DMG 正式签名，并为两者完成 Apple 公证和票据附加。
- [ ] 在没有 Python、虚拟环境和开发依赖的另一台 Apple Silicon Mac 上进行干净环境安装测试。
- [ ] 覆盖不同 macOS 版本、分辨率、缩放比例、浅色/深色模式和 Dock 位置的界面测试。
- [ ] 使用多组低纬度、高纬度、超大 DEM、含 NoData 和边缘选区数据完成回归测试。
- [ ] 使用不同切片软件和实际 3D 打印验证模型方向、尺寸、底板、水密性和 Logo 效果。
- [ ] 完善 GitHub 发布内容：安装说明、版本变更、已知问题、截图、示例数据说明和 SHA-256 校验值。
- [ ] 核对第三方许可证、版权信息和测试版免责声明。

### 后续候选

- [ ] Windows 版本的依赖、路径、打包和交互适配。
- [ ] 最近项目或任务恢复，让用户重新打开上一次未完成的模型。
- [ ] 更多三维视图选项，例如正视、侧视、线框切换和截图导出。
- [ ] 可选的专业 GPU 渲染后端，在保持完整网格的同时提升实时光照、抗锯齿和旋转性能。
- [ ] 在不破坏 MVP 简洁性的前提下，评估开放更多 v7 高级参数。

## 测试与构建

```bash
source .venv-gui/bin/activate
python -m pytest -q

# 本地构建，不需要开发者证书
./build_macos_app.sh

# 生成可本地安装的 DMG（测试签名，未公证）
./package_macos_dmg.sh 'dist/月面模型.app' 'dist/LunarForm_3.0.0_Preview31_arm64.dmg'
```

构建结果位于本目录的 `dist/`。`docs/RELEASING.md` 与 `SIGNING_LUNARFORM.md` 说明 Developer ID 签名、Apple 公证和正式 DMG 发布流程。`release_macos.sh` 需要维护者自己的 `Developer ID Application` 证书和 `notarytool` 凭据；其他开发者可先用 `build_macos_app.sh` 和 `package_macos_dmg.sh` 验证本地构建。

## 工程结构

- `dem_cropper/`：GUI、DEM 裁切、预览、STL 任务与验证代码
- `dem_cropper/stl_viewer.py`：App 内 STL 三维预览与完整精度静态渲染
- `dem_to_hollow_stl_v7.py`：STL 地形生成核心
- `assets/`：App 图标等资源
- `tests/`：自动化测试
- `run_dem_cropper.py`：开发环境启动入口和打包入口
- `LunarDEMCropper.spec`：PyInstaller macOS 构建配置（必须随源码提交）
- `build_macos_app.sh`、`macos_build.py`：本地 App 构建与签名重试封装
- `package_macos_dmg.sh`、`release_macos.sh`：DMG 封装与正式签名、公证发布
- `requirements-macos-py313.lock`：已验证的 macOS arm64 / Python 3.13 依赖锁定
- `DEM_CROPPER_GUI_PLAN.md`：开发计划与阶段记录

## 可替换 LOGO 模块

在“生成 STL”页面勾选“生成可替换 LOGO 模块”后，程序会：

- 从月面主体中切出一个标准平底凹槽；
- 输出主体 STL；
- 额外输出同目录下的 `主体文件名_logo_insert.stl`；
- 在 JSON 报告中记录凹槽边界、嵌件厚度和装配间隙。

该选项默认关闭，旧任务和旧偏好设置会自动按原有 Logo 合并模式运行。当前版本先生成标准定位凹槽和独立嵌件；磁铁孔参数已预留，待确定实际磁铁规格后再启用几何孔位。

## 开发者

褚红明 · hongming@gmail.com

## 版本记录

### Preview 25 交互修订（2026-10-22）

- 选择页、设计页和生成页的长内容可以滚动，主要操作保持可见；选择页技术数据收进详细信息。
- 生成任务使用独立 ID、输出目录和参数快照，禁止重复启动；生成页直接取消，异常退出可重试。
- 刷新预览保留上次模型；修改参数后标明旧成果，重新生成和退出前提示保存未保存成果。
- 参数错误在字段旁显示；确认页和生成前共用校验，拒绝非有限数字。
- 未选择 Logo 时收起对应参数；明确下一步按钮、质量说明、保存主次关系，并支持 Cmd+S。
- STL 网格后台加载，返回同一成果时保留视角；完善中文状态和当前设计来源提示。

回归检查（需要 macOS 桌面会话）：`RUN_GUI_TESTS=1 python -m pytest tests -q`。

### Preview 26 本地地形底图（2026-10-23）

- 选择页默认显示多方向地形阴影，可切换高程灰度；保持视角和选区。
- 全图生成两种 PNG 缓存；放大/平移停顿 180 ms 后，按视野读取原 TIFF 的 1、2、4…倍采样细节。单次图像边长不超过 1536，内存保留最近 4 个视野，不生成庞大的完整金字塔。
- 单个后台读取线程与最新请求合并，忽略过期结果；细节失败仍能使用总览和裁切。
- 阴影采用固定显示增强和经纬方向尺度修正；NoData 不产生虚假陡壁。此底图是高程派生阴影，不是光学照片，极区显示采用有界近似。
- 显示层始终使用原预览坐标系；模型高程、裁切和地理参考仍读取原始 TIFF。

实测全球 LOLA DEM（92160 × 46080）：首次生成总览约 22.3 秒；亚平宁山脉附近 617 × 617 原生细节读取/渲染约 0.03 秒（本机、热文件缓存，实际依磁盘和视野变化）。

### Preview 27 触控板平移（2026-10-23）

选择页新增“选区／平移”工具。平移模式用触控板按下并拖动即可移动底图，双指滚动仍缩放；切回选区继续框选。保留空格拖动与右键拖动；失去焦点时清除临时空格与拖动状态。

### Preview 28 多种选区与角度（2026-10-23）

- 选择页支持正方形、长方形、圆形和正六边形。长方形输入“宽÷高”，范围 0.1–10；圆的宽度为直径；六边形宽度为对边距，高度为宽度×2/√3。
- 输入顺时针角度，或拖动金色旋转手柄；提供 ±90° 和恢复北向。旋转相对选区中心的局部月球北向，圆形旋转改变模型内部的地形朝向。
- 地图显示局部立体投影下的实际选区轮廓；拖动内部移动，四角调整范围。选区/平移模式与触控板操作保留。
- 一次从原始 TIFF 重投影到旋转局部网格；输出 GeoTIFF 使用矩形包络保留完整高程，标签记录形状、中心、实际尺寸、旋转角度及方向定义。圆形/六边形在 STL 阶段裁成实际轮廓，侧壁和底面封闭。选区内高程缺失时拒绝导出。
- 设计页按真实宽高比例预览轮廓，显示模型尺寸与北向箭头。输入的模型宽度决定缩放，高度自动按选区比例计算，不单独拉伸；未选择 Logo 时北向箭头同样显示。
- 圆形/六边形默认把新 Logo 放在中心；校验 Logo 的旋转包围盒及整个可替换嵌件均在轮廓内。曲边附近使用保守包围盒检查，可能要求比实际图案更大的安全空间。
- JSON 报告包含选区实际尺寸、中心和方向；重开应用或直接打开该 GeoTIFF 可恢复模型形状与朝向。北向箭头是预览叠加标记，不刻入实体。
- 全流程本地执行。旋转不改变原 DEM；垂直夸张由浮雕高度设置决定，局部投影仍具有投影误差。

### Preview 29 品牌名称与简介（2026-10-23）

英文名称统一为 LunarForm，中文仍为“月面模型”。欢迎页和关于页采用统一的一句话简介。macOS 包含中英文显示名称本地化，DMG 英文文件名使用 LunarForm。应用文件名、Bundle ID 和偏好存储位置沿用现有配置。

正式签名与公证操作见 [SIGNING_LUNARFORM.md](SIGNING_LUNARFORM.md)。发布脚本会在重建前检查 Developer ID Application 证书和公证凭据，并为 App 与 DMG 附加公证票据。

### Preview 30 地貌标注、轮廓与搜索（2026-12-30）

- 选择页新增可开关的月面地貌标注图层，数据来自 [Tsukikage](https://github.com/10deg/tsukikage) 标注地图（IAU 命名、陨石坑目录与月海/山脉/月溪真实轮廓），覆盖环形坑、撞击盆地、月海、月洋、山脉、月溪/月脊及特殊地貌七类，中英文切换。
- 月海、月洋、山脉、月溪等使用 GeoJSON 轮廓，按局部立体投影绘制并按类别着色；标注始终限制在月面图幅内，不写入导出的 GeoTIFF 或 STL。
- 提供简洁（32）/标准（64）/详尽（128）三档密度、按类别筛选、卫星坑显示与简写选项，并自动平衡各类别标注数量；偏好设置会记住上次选择。
- 搜索框可按中文或英文名称（含前缀与别名）检索地貌，选择结果后视图自动居中并高亮目标；鼠标悬停显示名称、类别、直径和月面坐标；“详细信息”中列出当前选区内的主要地貌。
- 修复 macOS 中文输入法与粘贴不触发搜索的问题，搜索结果超出侧栏时自动滚动到可见位置。
- 开发构建与最终 DMG 已使用 Developer ID Application 签名，均已通过 Apple 公证并附加票据。最终 DMG 已通过 `stapler validate`、Gatekeeper 和 `hdiutil verify` 检查。

### Preview 31 统一英文品牌 LunarForm（2026-12-31）

- 英文应用名称、欢迎页与关于页、macOS 本地化显示名、PyInstaller 签名日志、安装包说明和文档统一为 LunarForm。
- GitHub 仓库与文档链接统一为 https://github.com/hongming/lunarform。
- 中文名称仍为“月面模型”，应用文件名、Bundle ID 和偏好存储位置保持不变，已有用户设置不受影响。
- 版本升至 `3.0.0 Preview 31` / Build `47`，重新构建、签名、Apple 公证并发布 DMG 与 SHA-256。
