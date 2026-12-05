import hashlib
import os

ROOT_DIR = "."
SKIP_DIRS = {".git", ".github", "__pycache__", ".venv", "venv"}


def main():
    blocks = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', "<addons>"]

    for entry in sorted(os.listdir(ROOT_DIR)):
        if entry.startswith(".") or entry in SKIP_DIRS:
            continue
        addon_dir = os.path.join(ROOT_DIR, entry)
        manifest_path = os.path.join(addon_dir, "addon.xml")
        if os.path.isdir(addon_dir) and os.path.isfile(manifest_path):
            with open(manifest_path, "r", encoding="utf-8") as f:
                for line in f:
                    stripped = line.strip()
                    if not stripped or stripped.startswith("<?xml"):
                        continue
                    blocks.append(line.rstrip("\r\n"))

    blocks.append("</addons>")
    xml_content = "\n".join(blocks) + "\n"

    with open("addons.xml", "w", encoding="utf-8") as f:
        f.write(xml_content)

    md5_digest = hashlib.md5(xml_content.encode("utf-8")).hexdigest()
    with open("addons.xml.md5", "w", encoding="utf-8") as f:
        f.write(md5_digest)

    print("Generated addons.xml and addons.xml.md5")


if __name__ == "__main__":
    main()