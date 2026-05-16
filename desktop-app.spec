# -*- mode: python ; coding: utf-8 -*-

import os
import platform
import shutil
import site
import subprocess

import espefuse
import esptool

# No idea why pyinstaller doesn't include the current directory in the path.
# For some reason it seems to want to add the parent directory to the path though.
# See: https://stackoverflow.com/questions/19546493/how-can-i-make-pyinstallers-spec-files-actually-portable-woes-absolute-path
spec_root = os.path.abspath(SPECPATH)
pathex = [spec_root]


def write_git_command(directory: str, file_name: str, command: list[str]):
    try:
        git_output = subprocess.check_output(command).decode("ascii").strip()
        with open(os.path.join(directory, file_name), "w") as file:
            file.write(git_output)
    except Exception as e:
        print(f"Error capturing git {file_name}: {e}")


if not os.path.exists("build"):
    os.mkdir("build")
write_git_command("build", "git_sha.txt", ["git", "rev-parse", "--short", "HEAD"])
write_git_command(
    "build", "git_release.txt", ["git", "describe", "--tags", "--match", "release/v*", "--dirty", "--always"]
)

version = "0.0.0"
try:
    git_release = open("build/git_release.txt").read().strip()
    version = git_release.split("-")[0].split("v")[1]
    print(f"Version: {version}")
except Exception as e:
    print(f"Error capturing git version: {e}")

esptool_dir = os.path.dirname(esptool.__file__)
espefuse_dir = os.path.dirname(espefuse.__file__)

a = Analysis(
    ["src/main.py"],
    pathex=pathex,
    binaries=[],
    datas=[
        # ("assets/glasses-firmware/*.zip", "assets/glasses-firmware"),
        ("assets/images/*.png", "assets/images"),
        ("build/git_sha.txt", "."),
        ("build/git_release.txt", "."),
        (
            os.path.join(esptool_dir, "targets/stub_flasher/stub_flasher_32s3.json"),
            "esptool/targets/stub_flasher/",
        ),
        (os.path.join(espefuse_dir, "efuse_defs/esp32s3.yaml"), "espefuse/efuse_defs/"),
    ],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

if platform.system() == "Linux" or platform.system() == "Windows":
    # PyInstaller cannot embed icons into Linux ELF binaries, so use the PNG
    # asset (Qt picks it up at runtime as the window icon). Windows still uses
    # the .ico so it's embedded in the .exe resources.
    if platform.system() == "Linux":
        icon_path = "assets/icons/appicon512.png"
    else:
        icon_path = "assets/icons/appicon.ico"

    # Use the --onefile defaults to distribute as one large executable file
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name="Sol Reader EPUB Uploader",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=[icon_path],
    )

elif platform.system() == "Darwin":
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="Sol Reader EPUB Uploader",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=True,
        # Use `False` for GUI apps
        console=False,
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=["assets/icons/appicon.ico"],
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=True,
        upx_exclude=[],
        name="Sol Reader EPUB Uploader",
    )
    app = BUNDLE(
        coll,
        name="Sol Reader EPUB Uploader.app",
        icon="assets/icons/appicon.icns",
        bundle_identifier="com.solreader.desktop-app",
        # TODO: Do some version stuff probably
        version=version,
        info_plist={
            # "NSCameraUsageDescription": "This application requires camera access to function properly.",
        },
    )
