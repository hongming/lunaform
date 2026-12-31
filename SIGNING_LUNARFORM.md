# LunarForm（月面模型）Developer ID 签名与公证

当前应用：`dist/月面模型.app`（Preview 31 / Build 47），已使用 `Developer ID Application: Hongming Chu (93282279LM)` 签名并完成 Apple 公证。

## 1. 创建适用于外部分发的证书

需要有效的 Apple Developer Program 团队及对应证书权限。在 Xcode → Settings → Accounts 中选择 Apple 账户与开发团队 → Manage Certificates… → + → Developer ID Application。

不是 Apple Development、Apple Distribution 或 Developer ID Installer。当前是 App + DMG，不需要 Installer 证书。

在终端执行：

```sh
security find-identity -v -p codesigning
```

确认有有效的 `Developer ID Application: 姓名或组织名 (TEAMID)`。完整身份必须同时包含证书与本机私钥；仅下载 `.cer` 不会恢复其他电脑上的私钥。

## 2. 配置 Apple 公证凭据

在 https://account.apple.com/ 的登录与安全设置中生成 App 专用密码。不要发送密码、私钥或 `.p12` 给聊天，也不要把密码写进发布脚本。

运行下列命令，将占位符替换为自己的 Apple 账户和 Developer Team ID：

```sh
xcrun notarytool store-credentials "LunarForm-Notary" \
  --apple-id "你的Apple账户邮箱" \
  --team-id "你的TeamID"
```

命令会安全提示输入 App 专用密码，并验证后存入钥匙串。Team ID 应与 Developer ID 证书所属团队一致。

## 3. 签名、打包并公证

```sh
cd '/Users/stellartalk/Documents/dem2stl/apps/月面地形模型生成器'
DEVELOPER_ID_APPLICATION='Developer ID Application: 你的姓名或组织名 (TEAMID)' \
NOTARYTOOL_PROFILE='LunarForm-Notary' \
./release_macos.sh
```

完整证书名称必须从第 1 步输出中复制。脚本先检查证书和凭据，再通过 PyInstaller 使用同一身份签名嵌套二进制、框架和 App，启用 Hardened Runtime 与安全时间戳。普通 `build_macos_app.sh` 未指定证书时仍生成本地测试签名。

发布流程：签名 App → 压缩 App 提交公证 → 确认 Accepted → 为 App 附加票据 → 制作并签名 DMG → 公证 DMG → 附加票据 → Gatekeeper 与镜像完整性检查。

正式发布应使用本流程完成后的产物；再次普通构建会替换 App 为新的测试构建。

## 4. 检查与分发

最终文件：`dist/LunarForm_3.0.0_Preview31_arm64.dmg`（SHA-256 见同名 `.sha256`）。

App 与 DMG 的公证结果和日志保存于 `dist/notarization-3.0.0_Preview31/`。只有看到脚本最终打印 `Ready for distribution` 才表示整个自动流程通过。

再通过下载链接在另一台 Mac 测试：挂载 DMG、复制 App 到应用程序、首次打开、加载 DEM、生成并保存 STL。当前构建仅支持 Apple Silicon，最低 macOS 14。

若公证失败，查看 `app-log.json` 或 `dmg-log.json`；保留提交 ID，可继续查询日志，不必重复盲目提交。Apple 的正常首次打开确认仍可能出现。

官方说明：
- https://developer.apple.com/developer-id/
- https://developer.apple.com/help/account/certificates/create-developer-id-certificates/
- https://developer.apple.com/documentation/technotes/tn3147-migrating-to-the-latest-notarization-tool
- https://developer.apple.com/documentation/security/customizing-the-notarization-workflow


## 时间戳服务临时失败时续跑

若 `codesign` 提示 `A timestamp was expected but was not found`，必须保留 `--timestamp`，不要改成 `--timestamp=none`。发布流程默认复用同一证书的已签二进制缓存，从失败文件继续处理。构建日志会逐文件显示签名进度，明确的时间戳服务错误最多尝试 4 次，间隔 3、6、12 秒；其他签名错误直接报错。

直接重新运行第 3 步的命令即可。需要完全清理缓存时才显式设置 `PYINSTALLER_CLEAN=1`，这会重新签署所有依赖。若重试仍持续失败，再检查本机网络是否能正常访问 Apple 时间戳服务；不要降低签名要求。

## 2026-12-31 正式构建 3.0.0 Preview 31（Build 47）

- 英文品牌统一为 **LunarForm**，版本号升至 `3.0.0 Preview 31` / Build `47`（`dem_cropper/version.py`、`LunarDEMCropper.spec`、`release_macos.sh`、README 与元数据测试同步）。
- 使用 `Developer ID Application: Hongming Chu (93282279LM)` 重新构建并签名 `dist/月面模型.app`：`CFBundleShortVersionString=3.0.0`、`CFBundleVersion=47`，英文显示名为 `LunarForm`，中文显示名为「月面模型」；`codesign --verify --deep --strict` 通过。
- App 公证 Submission `77107bcc-4041-4de1-be27-a69fb5833204` → **Accepted**；staple/validate 通过，`spctl` 判 `accepted (Notarized Developer ID)`。
- DMG：`dist/LunarForm_3.0.0_Preview31_arm64.dmg`（170,621,426 字节，约 170 MB）。提交公证时本机 MonoProxyMac 将 S3 域名解析到 `198.18.x`，上传被连接重置中断；关闭代理后原样重提成功：Submission `7ac928a9-5f55-4d89-9897-ce5f6a88e564` → **Accepted**。staple/validate 通过，`spctl` 判 `accepted (Notarized Developer ID)`，`hdiutil verify` checksum VALID。
- SHA-256：`62550f0d76d42fd35e70518ce5c5153d5c20e0c67688baa8099d2bab1183d64e`（保存在 `dist/LunarForm_3.0.0_Preview31_arm64.dmg.sha256`）。
- 挂载 DMG → 复制 App 到临时目录 → 写入 `com.apple.quarantine` → `stapler validate` 与 `spctl` 均通过（`accepted (Notarized Developer ID)`），版本 3.0.0 / 47；安装说明中英文均使用 LunarForm。
- 公证日志与提交记录：`dist/notarization-3.0.0_Preview31/`。`dist/` 下原有 Preview 29/30 产物未改动。
