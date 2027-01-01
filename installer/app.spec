# PyInstaller: 창 앱(meeting-notes.exe)과 AI가 부르는 MCP 서버(meeting-notes-mcp.exe)를 한 폴더에 묶는다
import os
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
from PyInstaller.utils.win32.versioninfo import FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo
root = os.path.dirname(SPECPATH)
# 윈도우 알림과 작업 관리자에 파일 이름 대신 "회의록"으로 나오게 한다
numbers = os.environ.get("APP_VERSION", "0.0.0")
version = VSVersionInfo(ffi=FixedFileInfo(filevers=(*map(int, numbers.split(".")), 0), prodvers=(*map(int, numbers.split(".")), 0)), kids=[
    StringFileInfo([StringTable("041204B0", [StringStruct("FileDescription", "회의록"), StringStruct("ProductName", "회의록"), StringStruct("ProductVersion", numbers)])]),
    VarFileInfo([VarStruct("Translation", [0x0412, 1200])])])
opts = dict(pathex=[root], excludes=["av", "tkinter", "pytest", "setuptools"])
gui = Analysis([os.path.join(root, "app.py")], datas=[(os.path.join(root, "web", "dist"), "web/dist"), (os.path.join(root, "engines", "tiny", "*"), "engines/tiny"), *collect_data_files("faster_whisper")],
               binaries=collect_dynamic_libs("iroh"),
               hiddenimports=["uvicorn.loops.auto", "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets.auto"], **opts)
mcp = Analysis([os.path.join(root, "mcp_server.py")], **opts)
icon = os.path.join(root, "icon.ico")
COLLECT(
    EXE(PYZ(gui.pure), gui.scripts, exclude_binaries=True, name="meeting-notes", console=False, icon=icon, version=version, upx=False),
    EXE(PYZ(mcp.pure), mcp.scripts, exclude_binaries=True, name="meeting-notes-mcp", console=True, icon=icon, upx=False),
    gui.binaries, gui.datas, mcp.binaries, mcp.datas, name="meeting-notes", upx=False)
