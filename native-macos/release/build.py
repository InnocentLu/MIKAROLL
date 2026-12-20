"""Build the standalone Apple Silicon beta in a new directory. No installation."""
from hashlib import file_digest
from importlib.metadata import distribution
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys

from freeze_worker import ROOT, freeze


VERSION = "2.2.0-beta.1"
MIN_OS = "15.0"
NATIVE = ROOT / "native-macos"
HERE = NATIVE / "release"
ASSETS = (
    "image/doing.gif", "image/mascot-v3/character.png", "image/mascot-v3/stars.png",
    "image/mascot-v3/words.png", "native-macos/assets/halo-repaired.png",
    "native-macos/assets/roll.png",
)


def copy_tree(src, dest):
    # Do not copy Finder metadata, extended attributes, browser caches or absolute links.
    for link in src.rglob("*"):
        if link.is_symlink() and (link.readlink().is_absolute() or
                                  not link.resolve(strict=True).is_relative_to(src.resolve())):
            raise ValueError(f"External link in {src.name}: {link.name}")

    def copy_file(source, output):
        shutil.copyfile(source, output)
        shutil.copymode(source, output)

    shutil.copytree(src, dest, symlinks=True, copy_function=copy_file,
                    ignore=shutil.ignore_patterns(".DS_Store", "._*", "__pycache__"))


def browser(internal):
    registry = internal / "playwright/driver/package/browsers.json"
    info = next(b for b in json.loads(registry.read_text())["browsers"]
                if b["name"] == "chromium-headless-shell")
    subpath = Path("ms-playwright", "chromium_headless_shell-" + info["revision"],
                   "chrome-headless-shell-mac-arm64")
    source = ROOT / subpath
    for name in ("chrome-headless-shell", "ABOUT", "LICENSE.headless_shell"):
        if not (source / name).is_file():
            raise FileNotFoundError(source / name)
    copy_tree(source, internal / subpath)
    return info


def notices(resources, internal, info):
    dest = resources / "Licenses"
    dest.mkdir()
    shutil.copyfile(ROOT / "LICENSE", dest / "AGPL-3.0.txt")
    shutil.copyfile(HERE / "NOTICES.md", dest / "NOTICES.md")
    inventory = ["Chrome Headless Shell " + info["browserVersion"] + " / " + info["revision"]]
    packages = ("Pillow Markdown Pygments PyMuPDF openpyxl et-xmlfile olefile html5lib tinycss2 "
                "webencodings six playwright greenlet pyee typing_extensions lxml fonttools "
                "PyInstaller latex2mathml").split()
    for package in packages:
        d = distribution(package)
        inventory.append(f"{package}=={d.version}")
        files = [d.locate_file(f) for f in d.files if ".dist-info/" in str(f)
                 and f.name.upper().startswith(("LICEN", "COPYING", "NOTICE"))]
        if package == "latex2mathml" and d.version == "3.81.1":
            files.append(HERE / "licenses/latex2mathml.txt")
        if not files:
            raise ValueError("License missing for " + package)
        for f in files:
            shutil.copyfile(f, dest / (package + "-" + f.name))
    # Match the runtime libraries actually collected from this conda prefix.
    libs = {f.name for f in internal.glob("*.dylib") if not f.is_symlink()}
    for meta in sorted((Path(sys.prefix) / "conda-meta").glob("*.json")):
        record = json.loads(meta.read_text())
        matches = {Path(f).name for f in record["files"] if f.startswith("lib/")} & libs
        if not matches:
            continue
        libs -= matches
        inventory.append(record["name"] + " " + record["version"] + " " + record["build"])
        licenses = Path(record["link"]["source"]) / "info/licenses"
        if not any(licenses.iterdir()):
            raise ValueError("License missing for " + record["name"])
        copy_tree(licenses, dest / ("runtime-" + record["name"]))
    if libs:
        raise ValueError(f"Review native dependencies: {libs}")
    (dest / "versions.txt").write_text("\n".join(inventory) + "\n")


def remove_local_prefix(internal):
    # Conda relocates these C strings at installation. Replace only in the disposable
    # distribution copies, before signing. Keep byte offsets and system libraries intact.
    prefix = os.fsencode(sys.prefix)
    placeholder = b"/var/empty/mikaroll"
    if len(prefix) < len(placeholder):
        raise ValueError("Build in a longer prefix")
    for path in [*internal.glob("libpython*.dylib"), internal / "libcrypto.3.dylib"]:
        if path.is_symlink():
            raise ValueError("Unexpected linked runtime")
        data = path.read_bytes()
        if prefix in data:
            path.write_bytes(data.replace(prefix, placeholder.ljust(len(prefix), b"_")))


def sign_and_check(app):
    binaries = []
    for file in sorted(app.rglob("*")):
        if file.is_symlink() or not file.is_file():
            continue
        data = file.read_bytes()
        if any(os.fsencode(p) in data for p in (ROOT, Path.home(), sys.prefix)):
            raise ValueError(f"Private build path in {file.name}")
        if data[:4] in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xca\xfe\xba\xbf"):
            binaries.append(file)
    for exe in binaries:
        arch = subprocess.check_output(["lipo", "-archs", exe], text=True).strip()
        if "arm64" not in arch.split():
            raise ValueError(f"No arm64 slice in {exe.name}")
        dependencies = subprocess.check_output(["otool", "-arch", "arm64", "-L", exe], text=True)
        for line in dependencies.splitlines()[1:]:
            # otool -L lists the dylib's own LC_ID_DYLIB before its dependencies.
            if line.strip().startswith("./" + exe.name + " ("):
                ids = subprocess.check_output(["otool", "-D", exe], text=True).splitlines()[1:]
                if "./" + exe.name in ids:
                    continue
            if not line.strip().startswith(("@", "/usr/lib/", "/System/Library/")):
                raise ValueError(f"Non-system dependency in {exe.name}: {line}")
        build = subprocess.check_output(["vtool", "-arch", "arm64", "-show-build", exe], text=True)
        for version in re.findall(r"minos (\d+\.\d+)", build):
            if tuple(map(int, version.split("."))) > tuple(map(int, MIN_OS.split("."))):
                raise ValueError(f"{exe.name} needs macOS {version}")
        if exe.parent == app / "Contents/MacOS":
            continue
        if subprocess.run(["codesign", "--verify", "--strict", exe],
                          stderr=subprocess.DEVNULL).returncode:
            subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none", exe], check=True)
        subprocess.run(["codesign", "--verify", "--strict", exe], check=True)
    print(f"Verified {len(binaries)} Mach-O files including main executable architecture", flush=True)
    subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none", app], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", app], check=True)


def build(out):
    out.mkdir(parents=True, exist_ok=False)
    freeze(out / "frozen")
    stage = out / "stage"
    app = stage / "MikaRoll Beta.app"
    contents = app / "Contents"
    resources = contents / "Resources"
    exe = contents / "MacOS/MikaRoll"
    exe.parent.mkdir(parents=True)
    subprocess.run(["swiftc", "-O", "-D", "MIKAROLL_BUNDLE", "-target", f"arm64-apple-macosx{MIN_OS}",
                    "-module-cache-path", out / "modules", "-file-prefix-map", f"{ROOT}=.",
                    *sorted(NATIVE.glob("*.swift")), "-o", exe], check=True)
    plist = dict(CFBundleName="MikaRoll Beta", CFBundleDisplayName="MikaRoll Beta",
                 CFBundleIdentifier="com.innocentlu.mikaroll.beta", CFBundlePackageType="APPL",
                 CFBundleExecutable="MikaRoll", CFBundleShortVersionString=VERSION.split("-")[0],
                 CFBundleVersion="22001", CFBundleIconFile="icon.icns", NSHighResolutionCapable=True,
                 LSMinimumSystemVersion=MIN_OS, CFBundleDevelopmentRegion="zh_CN",
                 NSAppleEventsUsageDescription="按你的转换请求调用本机 Office 或 iWork 导出文件。")
    (contents / "Info.plist").write_bytes(plistlib.dumps(plist))
    for asset in ASSETS:
        (resources / asset).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / asset, resources / asset)
    shutil.copyfile(ROOT / "image/icon.icns", resources / "icon.icns")
    copy_tree(out / "frozen/dist/MikaRollWorker", resources / "worker")
    internal = resources / "worker/_internal"
    remove_local_prefix(internal)
    notices(resources, internal, browser(internal))
    make_image(out)


def make_image(out):
    stage = out / "stage"
    app = stage / "MikaRoll Beta.app"
    sign_and_check(app)
    shutil.copyfile(HERE / "NOTICES.md", stage / "NOTICES.md")
    shutil.copyfile(ROOT / "LICENSE", stage / "LICENSE.txt")
    dmg = out / f"MikaRoll-{VERSION}-macos-arm64.dmg"
    subprocess.run(["hdiutil", "create", "-volname", "MikaRoll " + VERSION, "-srcfolder", stage,
                    "-format", "UDZO", "-fs", "HFS+", dmg], check=True)
    subprocess.run(["hdiutil", "verify", dmg], check=True)
    with dmg.open("rb") as file:
        digest = file_digest(file, "sha256").hexdigest()
    dmg.with_suffix(".dmg.sha256").write_text(f"{digest}  {dmg.name}\n")
    print(digest, dmg)


if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
