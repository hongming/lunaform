#!/bin/zsh
set -euo pipefail

project_dir="${0:A:h}"
cd "$project_dir"

gui_python="$project_dir/.venv-gui/bin/python"
if [[ ! -x "$gui_python" && -x "$project_dir/../../.venv-gui/bin/python" ]]; then
  gui_python="$project_dir/../../.venv-gui/bin/python"
fi
export PYINSTALLER_CONFIG_DIR="$project_dir/build/pyinstaller-config"
if [[ ! -x "$gui_python" ]]; then
  print -u2 "Missing GUI environment: $gui_python"
  exit 1
fi

build_options=(--noconfirm)
if [[ "${PYINSTALLER_CLEAN:-1}" == "1" ]]; then
  build_options+=(--clean)
fi
"$gui_python" macos_build.py "${build_options[@]}" LunarDEMCropper.spec

print "Built: $project_dir/dist/月面模型.app"
print "Optional DMG command:"
print "hdiutil create -volname '月面模型' -srcfolder 'dist/月面模型.app' -ov -format UDZO 'dist/LunarForm_3.0.0_Preview31_arm64.dmg'"
