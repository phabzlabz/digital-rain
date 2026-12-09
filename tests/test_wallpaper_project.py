"""The Wallpaper Engine panel follows the saver's settings dialog: same pages, same order, same
labels for every kept setting (wallpaper/bake.py reads them from dialog_model)."""

import os
import sys

import pytest
from conftest import ROOT

from digital_rain import dialog_model, settings

sys.path.insert(0, os.path.join(ROOT, "wallpaper"))
bake = pytest.importorskip("bake")


@pytest.fixture(scope="module")
def props():
    return bake.project_json(dict(settings.DEFAULTS))["general"]["properties"]


def panel(props):
    return sorted(props, key=lambda k: props[k]["order"])


def test_pages_in_saver_order(props):
    groups = [k for k in panel(props) if k.startswith("group_")]
    kept = [f"group_{p}" for p in dialog_model.PAGES if f"group_{p}" in groups]
    assert groups == kept
    assert set(groups) == {
        "group_look",
        "group_motion",
        "group_message",
        "group_rendering",
        "group_images",
    }
    for page in bake.PANEL_PAGES:
        assert props[f"group_{page}"]["text"].count(dialog_model.PAGE_TITLES[page])
        assert props[f"group_{page}"]["type"] == "text"


def test_rows_follow_page_rows(props):
    order = panel(props)
    for page in bake.PANEL_PAGES:
        start = order.index(f"group_{page}") + 1
        end = next(
            (i for i in range(start, len(order)) if order[i].startswith("group_")), len(order)
        )
        got = order[start:end]
        want = [k for k in bake.page_keys(page)] + (["render_scale"] if page == "rendering" else [])
        assert got == want
        # the kept keys keep the saver's relative order
        saver = []
        for key, kind in dialog_model.PAGE_ROWS[page]:
            saver += (
                dialog_model.BOX_KEYS
                if kind == "box"
                else (dialog_model.FONT_KEYS if kind == "fontpick" else [key])
            )
        assert got[: len(bake.page_keys(page))] == [k for k in saver if k in got]


def test_labels_match_saver(props):
    for key, prop in props.items():
        if key.startswith("group_") or key in bake.WALLPAPER_ONLY:
            continue
        if key in bake.LABEL_OVERRIDES:
            assert key not in dialog_model.LABELS  # an override is only for a missing label
            continue
        assert prop["text"] == dialog_model.LABELS[key], key


def test_every_kept_key_is_on_a_saver_page(props):
    saver = {k for page in dialog_model.PAGE_KEYS.values() for k in page}
    for key in props:
        assert key.startswith("group_") or key in saver or key in bake.WALLPAPER_ONLY


def test_picture_folder_is_a_fetchall_directory(props):
    # Wallpaper Engine sends a fetchall directory's files to userDirectoryFilesAddedOrChanged;
    # any other mode value makes it refuse the property
    folder = props["image_dir"]
    assert folder["type"] == "directory"
    assert folder["mode"] == "fetchall"
    assert folder["value"] == ""
    # Laid over the rain only: How pictures appear and Include subfolders are not offered
    assert "image_mode" not in props
    assert "image_subfolders" not in props
