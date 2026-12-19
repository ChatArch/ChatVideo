# Development Guide

## CLI Rules

- Keep the public command surface aligned with the real Click registry; `chatvideo --tree` and `chatvideo --tree-brief` are the source of truth for docs, README snippets, and CLI tests.
- Use the shared ChatStyle `add_tree_option()` runtime; do not add a package-local tree renderer.
- Keep the root command explicitly named `chatvideo`.
- Do not add documentation-only commands such as `design` or placeholder video workflow commands.
- Configuration lives in `ChatVideoConfig` (`src/chatvideo/config.py`, ChatEnv); keep every key under the `CHATVIDEO_` prefix and keep secrets out of the repository and the docs.
- When a command is added or changed, update `docs/cli-tree.md` and `docs/cli-tree.en.md`; their first two `text` blocks must equal `render_click_tree(main, root_name="chatvideo")` and its `brief=True` form.

## Extras

- `web`: FastAPI, uvicorn, ChatLogin; needed for `chatvideo serve` and the web tests.
- `worker`: torch, diffusers and friends; only for GPU hosts running `chatvideo worker serve`. Do not install it on a laptop for tests.
- `dev`: build, pytest, twine, httpx.
- `docs`: MkDocs Material, i18n, mike.

## Verification

Install `.[web,dev]` first. The tests use the free demo channels and a stand-in login, so they need no provider keys and no GPU; run heavy work on a server, not a laptop.

```bash
pip install -e ".[web,dev,docs]"
PYTHONPATH=src python -m pytest -q
PYTHONPATH=src python -m chatvideo.cli --version
PYTHONPATH=src python -m chatvideo.cli --tree
PYTHONPATH=src python -m chatvideo.cli --tree-brief
python -m build
python -m twine check dist/*
mkdocs build --strict
```
