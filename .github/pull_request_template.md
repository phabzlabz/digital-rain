## What and why

<!-- What this changes and the reason for it. Link the issue if there is one. -->

## How it was tested

- [ ] `ruff check .`
- [ ] `pytest`
- [ ] `python tools/check.py --fast`
- [ ] `python tools/check.py` (GPU gate; needed for rendering, shader, look or settings window changes)

<!-- For visual changes, attach a screenshot or `--shot` output. -->

## Documentation

- [ ] README.md and the pages in wiki/ updated if a setting, look or install step changed (and docs/index.html if it mentions it)
- [ ] Golden frames re-recorded if pixels change on purpose (tools/checks/golden/README.txt)
- [ ] Wallpaper kept in step (wallpaper/README.md): shader, preset, glyph, setting or uniform-planning change applied there too, `python wallpaper/build.py --check` passes, or the exemption is explained above
