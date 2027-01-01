# Build with:  pyinstaller --noconfirm --clean Fast-Pick.spec
# The exe is written to dist/Fast-Pick.exe
import os
import re

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable,
    VarFileInfo, VarStruct, VSVersionInfo,
)

# main.py is the only place the version is written
with open(os.path.join(SPECPATH, "main.py"), encoding="utf-8") as f:
    version = re.search(r'^current_ver = "([\d.]+)"', f.read(), re.M).group(1)
numbers = tuple(([int(n) for n in version.split(".")] + [0, 0, 0, 0])[:4])

# Shown in the exe's Properties > Details
version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", "Fast Pick"),
            StringStruct("FileVersion", version),
            StringStruct("InternalName", "Fast-Pick"),
            StringStruct("OriginalFilename", "Fast-Pick.exe"),
            StringStruct("ProductName", "Fast Pick"),
            StringStruct("ProductVersion", version),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

a = Analysis(
    ["main.py"],
    datas=[("assets", "assets")],
    # Not used by the app, but picked up if they are installed on your PC
    excludes=["PyQt5", "PySide2", "PySide6", "numpy", "PIL", "tkinter"],
)

# Parts of Qt the app never loads. Without them the exe is smaller and starts faster
unused = re.compile(r"opengl32sw|d3dcompiler|Qt6(Pdf|Network|Qml|Quick|VirtualKeyboard)|[\\/]translations[\\/]|qpdf|qtuiotouch|qminimal|qoffscreen", re.I)
a.binaries = [b for b in a.binaries if not unused.search(b[0])]
a.datas = [d for d in a.datas if not unused.search(d[0])]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    name="Fast-Pick",
    icon=os.path.join("assets", "Fast-Pick.ico"),
    version=version_info,
    console=False,
    upx=False,  # UPX-packed exes get flagged by antivirus more often
)
