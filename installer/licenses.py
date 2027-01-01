"""설치 파일에 들어가는 오픈소스의 라이선스 전문을 한 파일로 모은다."""
import importlib.metadata as md, json, re, sys
from pathlib import Path

root, out = Path(__file__).parent.parent, []
BUILD_ONLY = {"av", "pyinstaller", "pyinstaller-hooks-contrib", "pywin32-ctypes", "setuptools", "altgraph", "pefile", "packaging", "pip"}
is_license = re.compile(r"^(licen[sc]e|copying|notice)", re.I)


def add(name, version, kind, url, files):
    texts = [f.read_text("utf-8", "replace").strip() for f in files if f.is_file() and f.suffix not in (".py", ".js")]
    out.append("\n\n".join([f"{'=' * 78}\n{name} {version}  [{kind or '아래 참고'}]\n{url or ''}", *texts]))


for d in sorted(md.distributions(), key=lambda d: d.name.lower()):
    if d.name.lower() not in BUILD_ONLY:
        m = d.metadata
        add(d.name, d.version, m.get("License-Expression") or (m.get("License") or "").split("\n")[0][:60]
            or ", ".join(c.split(" :: ")[-1] for c in m.get_all("Classifier") or [] if c.startswith("License")), f"https://pypi.org/project/{d.name}/",
            [Path(d.locate_file(f)) for f in d.files or [] if is_license.match(Path(f).name)])
for path, p in sorted(json.loads((root / "web/package-lock.json").read_text("utf-8"))["packages"].items()):
    if path and not p.get("dev") and (root / "web" / path).is_dir():
        name = path.split("node_modules/")[-1]
        add(name, p["version"], p.get("license"), f"https://www.npmjs.com/package/{name}/v/{p['version']}",
            [f for f in (root / "web" / path).iterdir() if is_license.match(f.name)])
add("TinyASR (library and Korean model)", "caecfc0", "Apache-2.0", "https://github.com/dkaraush/tinyasr\n모델은 주로 YODAS v3(ESPnet, CC BY 3.0, https://huggingface.co/datasets/espnet/yodas3)로 학습되었다.",
    [root / "engines/tiny/LICENSE"])
add("Silero VAD", "", "MIT", "https://github.com/snakers4/silero-vad", [])
base = Path(sys.base_prefix) / "LICENSE.txt"
add("Python", sys.version.split()[0], "PSF-2.0", "https://www.python.org/", [base])
(root / "release").mkdir(exist_ok=True)
(root / "release/THIRD_PARTY_LICENSES.txt").write_text("\n\n\n".join(out), "utf-8")
print(len(out), "packages;", "no text:", [o.split("\n")[1] for o in out if o.count("\n") < 4])
