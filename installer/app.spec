# PyInstaller: 창 앱(meeting-notes.exe)과 AI가 부르는 MCP 서버(meeting-notes-mcp.exe)를 한 폴더에 묶는다
import os
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
root = os.path.dirname(SPECPATH)
opts = dict(pathex=[root], excludes=["av", "tkinter", "pytest", "setuptools"])
gui = Analysis([os.path.join(root, "app.py")], datas=[(os.path.join(root, "web", "dist"), "web/dist"), (os.path.join(root, "engines", "tiny", "*"), "engines/tiny"), *collect_data_files("faster_whisper")],
               binaries=collect_dynamic_libs("iroh"),
               hiddenimports=["uvicorn.loops.auto", "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets.auto"], **opts)
mcp = Analysis([os.path.join(root, "mcp_server.py")], **opts)
icon = os.path.join(root, "icon.ico")
COLLECT(
    EXE(PYZ(gui.pure), gui.scripts, exclude_binaries=True, name="meeting-notes", console=False, icon=icon, upx=False),
    EXE(PYZ(mcp.pure), mcp.scripts, exclude_binaries=True, name="meeting-notes-mcp", console=True, icon=icon, upx=False),
    gui.binaries, gui.datas, mcp.binaries, mcp.datas, name="meeting-notes", upx=False)
