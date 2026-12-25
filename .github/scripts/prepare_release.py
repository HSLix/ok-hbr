"""Prepare a disposable checkout for PyAppify without changing source-mode shortcuts."""

import os
import shutil
import sys
import tomllib
from pathlib import Path

from PIL import Image
from pyappify.standalone import parse_app_config


def main():
    version = tomllib.loads(Path("pyproject.toml").read_text("utf-8"))["project"]["version"]
    tag = f"v{version}"
    if os.getenv("GITHUB_REF_TYPE") == "tag" and os.environ["GITHUB_REF_NAME"] != tag:
        raise ValueError(f"Expected tag {tag}")
    sys.path.insert(0, str(Path.cwd()))
    from config import config

    settings = Path("pyappify.yml")
    source = settings.read_text("utf-8")
    app = parse_app_config(source)
    icon = Path(app["icon"])
    if config["version"] != version or Path(config["gui_icon"]) != icon.resolve():
        raise ValueError("Check version and gui_icon in config.py")
    if app["profiles"]:
        raise ValueError("Run once in a clean checkout")
    Path("icons").mkdir(exist_ok=True)
    shutil.copyfile(icon, "icons/icon.ico")
    with Image.open(icon) as image:
        image.convert("RGBA").save("icons/icon.png")
    settings.write_text(source.rstrip() + """
uac: true
profiles:
  - name: release
    main_script: main.py
    requires_python: "3.12"
    requirements: requirements.txt
    pip_args: "--no-deps"
    admin: true
    use_pythonw: true
""", encoding="utf-8")
    if "GITHUB_OUTPUT" in os.environ:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
            print(f"tag={tag}", file=output)


if __name__ == "__main__":
    main()
