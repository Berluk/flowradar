"""
add_pycharm_sdk.py — Registers .venv Python 3.12 interpreter in PyCharm 2025.1's jdk.table.xml.

Clones the structure of an existing virtualenv entry (Python 3.10 ~/flowradar/env)
and rewrites it for the new .venv. Safe: creates a .bak backup before any write.

Usage:
    python scripts/add_pycharm_sdk.py [--dry-run]
"""

from __future__ import annotations

import argparse
import copy
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

JDK_TABLE = (
    Path.home() / "Library/Application Support/JetBrains/PyCharm2025.1/options/jdk.table.xml"
)

NEW_SDK_NAME = "Python 3.12 virtualenv at ~/flowradar/.venv"
NEW_HOME = str(Path.home() / "flowradar/.venv/bin/python")
NEW_VERSION = "Python 3.12.13"

# Site-packages and stdlib roots for the new venv
PYENV_BASE = Path.home() / ".pyenv/versions/3.12.13"
VENV_BASE = Path.home() / "flowradar/.venv"

NEW_ROOTS = [
    f"file://{PYENV_BASE}/lib/python3.12",
    f"file://{PYENV_BASE}/lib/python3.12/lib-dynload",
    f"file://{VENV_BASE}/lib/python3.12/site-packages",
]

TEMPLATE_NAME = "Python 3.10 virtualenv at ~/flowradar/env"


def indent(elem: ET.Element, level: int = 0) -> None:
    """Add pretty-print indentation in-place (stdlib ET has no pretty_print)."""
    pad = "\n" + "  " * level
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = pad + "  "
        for child in elem:
            indent(child, level + 1)
        if not child.tail or not child.tail.strip():
            child.tail = pad
    if level and (not elem.tail or not elem.tail.strip()):
        elem.tail = pad


def find_template(root: ET.Element) -> ET.Element | None:
    for jdk in root.iter("jdk"):
        name_el = jdk.find("name")
        if name_el is not None and name_el.get("value") == TEMPLATE_NAME:
            return jdk
    return None


def sdk_exists(root: ET.Element) -> bool:
    for jdk in root.iter("jdk"):
        name_el = jdk.find("name")
        if name_el is not None and name_el.get("value") == NEW_SDK_NAME:
            return True
    return False


def build_new_sdk(template: ET.Element) -> ET.Element:
    new_jdk = copy.deepcopy(template)

    # Update name
    new_jdk.find("name").set("value", NEW_SDK_NAME)
    # Update version
    new_jdk.find("version").set("value", NEW_VERSION)
    # Update homePath
    new_jdk.find("homePath").set("value", NEW_HOME)

    # Replace classPath roots
    roots_el = new_jdk.find(".//classPath/root[@type='composite']")
    if roots_el is not None:
        # Remove all existing simple roots
        for child in list(roots_el):
            if child.get("type") == "simple":
                roots_el.remove(child)
        # Insert new roots at the start
        for url in reversed(NEW_ROOTS):
            el = ET.Element("root", url=url, type="simple")
            roots_el.insert(0, el)

    return new_jdk


def get_python_version_check() -> str:
    result = subprocess.run(
        [str(VENV_BASE / "bin" / "python"), "--version"], capture_output=True, text=True
    )
    return result.stdout.strip() or result.stderr.strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Register .venv SDK in PyCharm 2025.1")
    parser.add_argument(
        "--dry-run", action="store_true", help="Show what would be done, don't write"
    )
    args = parser.parse_args()

    print(f"📍 jdk.table.xml: {JDK_TABLE}")
    print(f"🐍 venv python  : {get_python_version_check()}")

    if not JDK_TABLE.exists():
        print(f"❌ File not found: {JDK_TABLE}")
        sys.exit(1)

    ET.register_namespace("", "")
    tree = ET.parse(JDK_TABLE)
    root = tree.getroot()

    if sdk_exists(root):
        print(f"✅ SDK already registered: '{NEW_SDK_NAME}'")
        sys.exit(0)

    template = find_template(root)
    if template is None:
        print(f"⚠️  Template not found: '{TEMPLATE_NAME}'")
        print("   Cannot clone structure — add interpreter manually via PyCharm UI:")
        print(f"   Settings → Python Interpreter → Add → Existing: {NEW_HOME}")
        sys.exit(1)

    new_sdk = build_new_sdk(template)

    # Find the parent of the template and insert after it
    component = root.find(".//component[@name='ProjectJdkTable']")
    if component is None:
        # fallback: find parent of template
        for parent in root.iter():
            if template in list(parent):
                component = parent
                break

    if component is None:
        print("❌ Cannot find parent element in XML — aborting.")
        sys.exit(1)

    if args.dry_run:
        print(f"\n[DRY RUN] Would insert SDK entry: '{NEW_SDK_NAME}'")
        print(f"          homePath: {NEW_HOME}")
        print(f"          version : {NEW_VERSION}")
        print(f"          roots   : {NEW_ROOTS}")
        print("\n✅ Dry run complete — nothing written.")
        sys.exit(0)

    # Backup
    backup = JDK_TABLE.with_suffix(".xml.bak")
    shutil.copy2(JDK_TABLE, backup)
    print(f"💾 Backup saved: {backup}")

    # Insert new SDK after template
    template_idx = list(component).index(template)
    component.insert(template_idx + 1, new_sdk)

    tree.write(JDK_TABLE, encoding="UTF-8", xml_declaration=True)
    print(f"✅ SDK '{NEW_SDK_NAME}' added successfully.")
    print("   → Restart PyCharm, then: Settings → Python Interpreter → select it.")


if __name__ == "__main__":
    main()
