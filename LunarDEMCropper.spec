# -*- mode: python ; coding: utf-8 -*-

import os

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

customtkinter_data = collect_data_files("customtkinter")
rasterio_data = collect_data_files("rasterio")
rasterio_binaries = collect_dynamic_libs("rasterio")
opencv_binaries = collect_dynamic_libs("cv2")
manifold_binaries = collect_dynamic_libs("manifold3d")

a = Analysis(
    ["run_dem_cropper.py"],
    pathex=["."],
    binaries=rasterio_binaries + opencv_binaries + manifold_binaries,
    datas=customtkinter_data + rasterio_data + [
        ("THIRD_PARTY_NOTICES.md", "."),
        ("licenses", "licenses"),
        ("dem_cropper/lunar_data", "dem_cropper/lunar_data"),
        ("assets/app-icon-1024.png", "assets"),
        ("assets/en.lproj/InfoPlist.strings", "en.lproj"),
        ("assets/zh-Hans.lproj/InfoPlist.strings", "zh-Hans.lproj"),
        ("assets/zh-Hant.lproj/InfoPlist.strings", "zh-Hant.lproj"),
    ],
    hiddenimports=[
        "rasterio._features",
        "rasterio._warp",
        "rasterio.sample",
        "rasterio.vrt",
        "cv2",
        "shapely",
        "trimesh",
        "manifold3d",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "matplotlib",
        "scipy",
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="月面模型",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    argv_emulation=False,
    target_arch="arm64",
    codesign_identity=os.environ.get("DEVELOPER_ID_APPLICATION") or None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="月面模型",
)
app = BUNDLE(
    coll,
    name="月面模型.app",
    icon="assets/LunarDEMCropper.icns",
    bundle_identifier="com.stellartalk.lunardemcropper",
    version="3.0.0",
    info_plist={
        "CFBundleDisplayName": "月面模型",
        "CFBundleName": "月面模型",
        "CFBundleDevelopmentRegion": "zh-Hans",
        "CFBundleLocalizations": ["zh-Hans", "zh-Hant", "en"],
        "LSHasLocalizedDisplayName": True,
        "CFBundleShortVersionString": "3.0.0",
        "CFBundleVersion": "47",
        "LSMinimumSystemVersion": "14.0",
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "月面模型 / LunarForm",
    },
)
