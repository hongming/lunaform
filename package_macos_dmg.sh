#!/bin/zsh
# Package an existing app without modifying its signed contents.
set -euo pipefail
if (( $# != 2 )); then
  print -u2 "Usage: $0 APP_PATH OUTPUT_DMG"
  exit 2
fi
app_path="${1:A}"
output_dmg="${2:A}"
[[ -d "$app_path/Contents" ]] || { print -u2 "App not found: $app_path"; exit 2; }
staging_dir="$(mktemp -d "${TMPDIR:-/tmp}/lunarform-dmg.XXXXXX")"
trap 'rm -rf "$staging_dir"' EXIT
/usr/bin/ditto "$app_path" "$staging_dir/${app_path:t}"
/bin/ln -s /Applications "$staging_dir/Applications"
cat > "$staging_dir/安装说明 - Read Me.txt" <<'TEXT'
月面模型 · LunarForm

安装：将「月面模型.app」拖到旁边的 Applications 文件夹中。
复制完成后，推出此磁盘映像，从「应用程序」启动月面模型。
如需更新，请先退出正在运行的旧版 App，再拖入替换。

Install: Drag 月面模型.app onto the Applications folder beside it.
After copying, eject this disk image and launch LunarForm from Applications.
To update, quit the previous version before replacing it.

Contact: hongming@gmail.com
TEXT
/bin/mkdir -p "${output_dmg:h}"
/usr/bin/hdiutil create -volname '月面模型' -srcfolder "$staging_dir" -ov -format UDZO "$output_dmg"
