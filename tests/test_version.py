import os
import re
import tomllib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_pyproject_version_matches_the_build_version():
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
        declared = tomllib.load(fh)["project"]["version"]
    with open(os.path.join(ROOT, "version_info.txt"), encoding="utf-8") as fh:
        built = re.search(r"StringStruct\('ProductVersion', '([^']+)'\)", fh.read()).group(1)
    assert declared == built


def test_top_changelog_heading_is_the_released_version():
    with open(os.path.join(ROOT, "pyproject.toml"), "rb") as fh:
        declared = tomllib.load(fh)["project"]["version"]
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
        top = next(line for line in fh if line.startswith("## "))
    heading = top[3:].strip()
    if heading.lower() == "unreleased":
        # Normal on a working branch; a release (tag build) must have named its version.
        assert not os.environ.get("GITHUB_REF", "").startswith("refs/tags/"), (
            "CHANGELOG.md still says Unreleased: name the release before tagging"
        )
        return
    assert heading.split()[0].lstrip("v[").rstrip("]") == declared
