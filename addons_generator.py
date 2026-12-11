import hashlib
import os
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT_DIR = "."
SKIP_DIRS = {".git", ".github", "__pycache__", ".venv", "venv"}
ZIP_SKIP_DIRS = {".git", ".github", "__pycache__", ".idea", ".vscode"}
ZIP_SKIP_FILES = {".DS_Store"}
ZIP_SKIP_EXT = {".pyc", ".pyo", ".zip"}


def find_addons():
    for entry in sorted(os.listdir(ROOT_DIR)):
        if entry.startswith(".") or entry in SKIP_DIRS:
            continue
        addon_dir = os.path.join(ROOT_DIR, entry)
        manifest = os.path.join(addon_dir, "addon.xml")
        if os.path.isdir(addon_dir) and os.path.isfile(manifest):
            yield entry, addon_dir, manifest


def validate(entry, addon_dir, manifest):
    errors, warnings = [], []
    root = ET.parse(manifest).getroot()
    if root.attrib.get("id") != entry:
        errors.append(f"folder name '{entry}' does not match add-on id '{root.attrib.get('id')}'")
    for ext in root.findall("extension"):
        point = ext.attrib.get("point", "")
        library = ext.attrib.get("library")
        if library and not os.path.isfile(os.path.join(addon_dir, library)):
            errors.append(f"entry point '{library}' ({point}) is missing - the add-on code is not in this folder")
        if point == "xbmc.gui.skin":
            for res in ext.findall("res"):
                folder = res.attrib.get("folder", "")
                path = os.path.join(addon_dir, folder)
                if not os.path.isdir(path):
                    errors.append(f"skin folder '{folder}/' is missing")
                elif not os.path.isfile(os.path.join(path, "Home.xml")):
                    errors.append(f"skin folder '{folder}/' has no Home.xml")
        if point == "xbmc.addon.metadata":
            assets = ext.find("assets")
            if assets is not None:
                for asset in assets:
                    rel = (asset.text or "").strip()
                    if rel and not os.path.isfile(os.path.join(addon_dir, rel)):
                        warnings.append(f"<{asset.tag}> '{rel}' is declared but missing (no art in the repo browser)")
    return errors, warnings


def build_zip(addon_dir, addon_id, version):
    zip_path = os.path.join(addon_dir, f"{addon_id}-{version}.zip")
    count = 0
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for folder, dirs, files in os.walk(addon_dir):
            dirs[:] = sorted(d for d in dirs if d not in ZIP_SKIP_DIRS)
            for name in sorted(files):
                if name in ZIP_SKIP_FILES or os.path.splitext(name)[1] in ZIP_SKIP_EXT:
                    continue
                full = os.path.join(folder, name)
                zf.write(full, os.path.join(addon_id, os.path.relpath(full, addon_dir)))
                count += 1
    print(f"  built {os.path.basename(zip_path)}  ({count} files, {os.path.getsize(zip_path) / 1024:.1f} KB)")


def main():
    addons = list(find_addons())
    if not addons:
        sys.exit("No add-on folders (with addon.xml) found here. Run this from the repo root.")

    failed = False
    for entry, addon_dir, manifest in addons:
        errors, warnings = validate(entry, addon_dir, manifest)
        if errors or warnings:
            print(entry)
        for e in errors:
            print(f"  ERROR: {e}")
            failed = True
        for w in warnings:
            print(f"  warning: {w}")
    if failed:
        sys.exit("\nNothing was built. Fix the errors above and run this again.")

    blocks = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', "<addons>"]
    for entry, addon_dir, manifest in addons:
        root = ET.parse(manifest).getroot()
        print(f"{root.attrib['id']} {root.attrib['version']}")
        build_zip(addon_dir, root.attrib["id"], root.attrib["version"])
        with open(manifest, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith("<?xml"):
                    continue
                blocks.append(line.rstrip("\r\n"))
    blocks.append("</addons>")
    xml_content = "\n".join(blocks) + "\n"

    with open("addons.xml", "w", encoding="utf-8") as f:
        f.write(xml_content)
    with open("addons.xml.md5", "w", encoding="utf-8") as f:
        f.write(hashlib.md5(xml_content.encode("utf-8")).hexdigest())
    print("\nGenerated addons.xml and addons.xml.md5")


if __name__ == "__main__":
    main()
