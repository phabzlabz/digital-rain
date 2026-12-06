"""setup_mac.version(), without importing setup_mac (it runs py2app's setup() on import)."""

import ast
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _version_func(root):
    with open(os.path.join(ROOT, "setup_mac.py"), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "version")
    ns = {"os": os, "re": re, "ROOT": root}
    exec(compile(ast.Module([node], []), "setup_mac.py", "exec"), ns)  # noqa: S102
    return ns["version"]


def test_version_reads_product_version(tmp_path):
    (tmp_path / "version_info.txt").write_text(
        "StringStruct('ProductVersion', '1.2.3')\n", encoding="utf-8"
    )
    assert _version_func(str(tmp_path))() == "1.2.3"


def test_version_falls_back_when_missing_entry(tmp_path):
    (tmp_path / "version_info.txt").write_text("nothing here\n", encoding="utf-8")
    assert _version_func(str(tmp_path))() == "0.0.0"


def test_version_matches_repo_version_info():
    with open(os.path.join(ROOT, "version_info.txt"), encoding="utf-8") as fh:
        want = re.search(r"StringStruct\('ProductVersion', '([^']+)'\)", fh.read()).group(1)
    assert _version_func(ROOT)() == want
