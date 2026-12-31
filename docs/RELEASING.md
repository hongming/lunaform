# macOS 发布、签名与 GitHub Releases

## 发布内容

源码留在 Git；App/DMG、DEM、模型和虚拟环境不进 Git。发布版本应对应一个明确的源码提交与标签。

向 GitHub Release 上传：

- `LunarForm_<version>_arm64.dmg`：正式签名并公证的安装包；
- `LunarForm_<version>_arm64.dmg.sha256`：与最终 DMG 匹配的校验文件；
- 发布说明：变更、系统要求（当前 macOS 14+ / Apple Silicon）、签名公证状态、已知限制，以及第三方许可证链接。

GitHub 会按标签提供源码下载，不需要把 App 文件夹提交进源码仓库。可额外附上许可证文本归档。如需单独分发 `.app`，应先验证其公证票据，再使用 `ditto -c -k --keepParent` 创建 ZIP，以保留 macOS 元数据。

## 本地构建

按 [开发指南](../DEVELOPMENT.md) 创建 `.venv-gui` 并安装 `requirements-macos-py313.lock`（或 `requirements-dev.txt`），然后运行：

```sh
./build_macos_app.sh
```

默认生成测试签名的 `dist/月面模型.app`。源码构建不需要作者证书。当前固定打包目标为 arm64；不要将它描述为 Intel 或通用二进制。

构建配置会把 `THIRD_PARTY_NOTICES.md` 和本仓库 `licenses/` 文本一起加入 App Resources。更新依赖后，需要核对这些文本与实际二进制轮子中的组件和版本。

## Developer ID 证书

为 Mac App Store 以外分发使用自己的 **Developer ID Application** 身份。在 Xcode → Settings → Accounts → 选择账号和团队 → Manage Certificates → + 中创建；检查团队会员状态及证书权限。

```sh
security find-identity -v -p codesigning
```

完整身份应包含证书与本机私钥。Apple Development / Apple Distribution 与本流程所需的 Developer ID Application 不是同一种证书。App + DMG 不要求 Developer ID Installer 证书。

## 公证凭据

在 Apple 账户生成 App 专用密码，然后通过安全提示存入钥匙串：

```sh
xcrun notarytool store-credentials 'LunarForm-Notary' \
  --apple-id 'YOUR_APPLE_ACCOUNT_EMAIL' \
  --team-id 'YOUR_TEAM_ID'
```

不要把密码写进命令、脚本、Git、Issue 或工作流。证书、私钥和 API 密钥也不应提交。

## 正式发布

用自己的真实证书全名替换占位符：

```sh
DEVELOPER_ID_APPLICATION='Developer ID Application: YOUR_NAME (YOUR_TEAM_ID)' \
NOTARYTOOL_PROFILE='LunarForm-Notary' \
./release_macos.sh
```

脚本依次完成嵌套二进制和 App 签名、App ZIP 公证、为 App 附加票据、创建并签名 DMG、DMG 公证与附加票据、Gatekeeper 和镜像完整性检查。只有最后打印 `Ready for distribution` 才表示整个流程通过。公证记录位于 `dist/notarization-<version>/`。

脚本默认复用已签名缓存；指定 `PYINSTALLER_CLEAN=1` 才会全部重做。安全时间戳不能关闭，明确的时间戳服务错误会有限重试，其他签名错误会停止。

更新版本时同步 `dem_cropper/version.py`、spec 的 Build、构建/发布脚本中的产物名称，以及版本元数据测试。

## 公证等待或中断

Apple 公证可能长时间保持 `In Progress`。通过保存的提交 ID 查询，不要直接重建并重复上传：

```sh
xcrun notarytool history --keychain-profile 'LunarForm-Notary'
xcrun notarytool info 'SUBMISSION_ID' --keychain-profile 'LunarForm-Notary'
```

`Accepted` 表示通过；`Invalid` 时读取对应日志。若已经 Accepted，仅下载诊断日志失败，不应重新提交产物；当前脚本将此情况作为警告。

若脚本在 DMG 已被接受后中断，可针对已有且未被修改的产物补做：

```sh
xcrun stapler staple 'dist/LunarForm_3.0.0_Preview31_arm64.dmg'
xcrun stapler validate 'dist/LunarForm_3.0.0_Preview31_arm64.dmg'
spctl --assess --type open --context context:primary-signature --verbose=2 'dist/LunarForm_3.0.0_Preview31_arm64.dmg'
hdiutil verify 'dist/LunarForm_3.0.0_Preview31_arm64.dmg'
```

最后生成与分发文件同名的校验文件（版本变化时替换文件名）：

```sh
cd dist
shasum -a 256 LunarForm_3.0.0_Preview31_arm64.dmg > LunarForm_3.0.0_Preview31_arm64.dmg.sha256
```

不要在正式签名之后修改 App 内部文件。重新构建或改变资源后，需要重新走签名与公证流程。在无开发环境的另一台 Mac 上从下载的 DMG 安装并测试，再对外发布。

参考：[Developer ID](https://developer.apple.com/developer-id/) · [Apple 公证流程](https://developer.apple.com/documentation/security/customizing-the-notarization-workflow)

## 拖放安装 DMG

`package_macos_dmg.sh APP_PATH OUTPUT_DMG` 将 App、指向 `/Applications` 的快捷方式和中英文安装说明放入磁盘映像，不修改 App 内部文件。同名输出文件会被覆盖，需保留旧安装包时请指定新的输出名称。重新封装后需重新签名、公证和装订 DMG，不能沿用旧 DMG 的公证结果。
