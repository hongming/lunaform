# 开发与贡献

## 环境

目前验证的是 macOS Apple Silicon、CPython 3.13 和 Tkinter。请从仓库根目录操作，避免使用系统 Python 或依赖作者电脑上的虚拟环境。

```sh
python3.13 -m venv .venv-gui
source .venv-gui/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-macos-py313.lock
python -m pip check
python run_dem_cropper.py
```

依赖分为三层：`requirements-v7.txt` 是地形核心，`requirements-gui.txt` 加入桌面界面，`requirements-dev.txt` 再加入 pytest 和 PyInstaller。固定版本的 `requirements-macos-py313.lock` 还包含传递依赖，针对上述平台复现；它不是所有操作系统的通用锁文件。

## 开发样例与验证

```sh
python tools/create_demo_assets.py
python -m pytest tests -q
RUN_GUI_TESTS=1 python -m pytest tests -q
```

GUI 测试需要可显示窗口的 macOS 桌面会话，执行时会短暂打开原生窗口。测试主体使用临时生成的 TIFF/PNG，不依赖作者私有数据或 8 GB 全球 DEM。`sample_data/` 里的数据明确为模拟地形，不可用于科学分析。

修改选区或地理逻辑时，应验证显示轮廓、重投影、导出方向与模型尺寸；修改网格或 Logo 时，应检查水密性、正体积、轮廓、连接组件和嵌件。界面变更需要在中英文及较小窗口下检查操作按钮是否可见。

## 构建

激活 `.venv-gui` 后执行 `./build_macos_app.sh`。结果在 `dist/`，不进入 Git。无需证书即可做本地开发构建；对外发布参见 [发布指南](docs/RELEASING.md)。

`macos_build.py` 仅在构建进程中包装 PyInstaller 的签名调用，显示逐文件进度，对明确的时间戳错误做有限重试；不会修改已安装的 PyInstaller。

## 提交改动

1. 从主分支创建功能分支，保持一次改动围绕一个明确问题。
2. 更新相关文档和必要的回归检查；修改中英文文案时保持两个语言字典一致。
3. 检查 `git diff --check` 和 `git status`，不要加入虚拟环境、构建产物、DEM、模型、私人 Logo、缓存和证书。
4. 提交 Pull Request，说明触发场景、最终行为、验证方式及已知限制。

项目采用 MIT License，第三方代码需保留其原有许可。新增或升级依赖时，更新固定版本记录、[第三方声明](THIRD_PARTY_NOTICES.md) 和对应的上游许可证快照，不能将依赖的不同许可证改写为 MIT。

问题和建议可提交到 https://github.com/hongming/lunarform/issues ，或联系 hongming@gmail.com。
