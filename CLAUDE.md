# ComfyUI-Mottoes — working notes for Claude

John's personal ComfyUI node pack, and **the place to fix ComfyUI annoyances** with a node or a
frontend extension. It started by replacing rgthree under Nodes 2.0 (the Vue renderer doesn't
paint rgthree's canvas widgets) and grows whenever something in ComfyUI gets in the way.
The node list and the user-facing behaviour are in `README.md`; the design specs are
`PROMPT_NODE_SPEC.md` and `BOOKMARKS_SPEC.md`. The project history is in the Brain vault:
`~/me/brain/Projects/ComfyUI Mottoes/`.

## Where things run

| What | Where |
|---|---|
| Dev working tree | M5: `~/me/dev/comfyui-mottoes` (this repo) |
| Local test ComfyUI | M5: `~/me/dev/ComfyUI`, `:8190`, own uv venv (py3.12). This repo is symlinked into its `custom_nodes/` |
| **Runtime (the real install)** | Arch (`ssh arch-ts`): `/ai/comfy`, `:8191`, uv venv, tmux session `comfy` |
| Runtime copy of this repo | Arch: `/ai/comfy/custom_nodes/comfyui-mottoes`, a plain HTTPS clone |
| Remote | GitHub `Trade-Mottoes/comfyui-mottoes`, over the `github-tm` SSH alias, branch `main` |

## Layout

- `__init__.py` registers the nodes. **Display names double as node type ids**, and `js/*.js`
  uses those exact strings, so a rename has to happen in both places.
- `nodes/`: the Python nodes. `nodes/refpacks.py` registers HTTP routes (`/mottoes/refpacks`).
- `js/`: frontend extensions (`WEB_DIRECTORY = "js"`). Top-level files are entry points; the
  subfolders hold each one's editor/model/serialize modules. Vue is vendored in `js/lib/` and its
  templates compile at runtime, so there's **no build step and no npm**. Don't add one.
- `services/`: helpers. `hashing.py`, `civitai.py` and `file_utils.py` are vendored under MIT
  (see `NOTICE`). **`services/h3kit/` is a byte-for-byte copy from Gallery**
  (`~/me/dev/gallery/packages/h3kit`): edit it there and re-copy, because Gallery's tests fail on any difference.
- `tests/`: dependency-free unit tests.

## Conventions

- **DOM widgets, not canvas widgets.** Use `addDOMWidget` with a mounted Vue app, never
  `addCustomWidget`. That rule is why the pack exists.
- **Test under both renderers.** Nodes 2.0 and the legacy LiteGraph renderer
  (`Comfy.VueNodes.Enabled = false`) create and tear down DOM-widget elements at different
  times. Orphaned textareas and Vue apps that leak on undo have bitten here more than once.
- **No default hotkeys.** Two extensions declaring the same default combo produce an error on
  every load that the settings UI can't clear. Register a command and let John bind it.
- **Structured outputs over graph scraping.** Emit what downstream needs (e.g. `LORA_INFO`)
  instead of making another node re-read the prompt.
- **Git:** solo repo, so commits go straight to `main`. This is a deliberate exception to the
  global branch-first rule. Commit as `Trade-Mottoes`, which the repo's git config already sets.

## Dev loop (M5)

```bash
cd ~/me/dev/ComfyUI && .venv/bin/python main.py --listen 127.0.0.1 --port 8190
```

- A **JS change** needs only a hard reload of the browser tab. A **Python change** needs a ComfyUI restart.
- Check what loaded: `curl -s http://127.0.0.1:8190/object_info` for nodes;
  `app.extensionManager.extensions` in the page console for extensions.
- Tests: `python3 -m unittest discover -s tests`. The H3 reference and continuation tests
  import core ComfyUI and skip otherwise. To run them, use `~/me/dev/ComfyUI/.venv/bin/python` from
  `~/me/dev/ComfyUI`, or Arch's venv from `/ai/comfy`.

**Keep the local ComfyUI at Arch's commit.** Frontend extensions are written against the
frontend package's API, so a stale local frontend gives false passes or failures. It was last synced
on 2026-12-02 to `5f0d863` (v0.46.0, frontend 1.59.15). To resync:

```bash
cd ~/me/dev/ComfyUI && git fetch -q origin && git merge --ff-only $(ssh arch-ts 'git -C /ai/comfy rev-parse HEAD') && uv pip install --python .venv/bin/python -r requirements.txt
```

Local `custom_nodes/` mirrors the Arch packs that matter for interaction: `rgthree-comfy` and
`ComfyUI-Pixaroma`, both git clones pinned to Arch's commits. Arch has about 80 packs, so if a fix
interacts with another pack, clone that pack locally at Arch's commit too.

## Deploy to Arch

1. Push `main` from M5.
2. `ssh arch-ts 'git -C /ai/comfy/custom_nodes/comfyui-mottoes pull --ff-only'`
3. A JS-only change needs only a hard reload of `http://arch-ts:8191`. A Python change needs a restart:
   - **Ask John first, and check the queue** (`curl -s http://arch-ts:8191/queue`). A restart
     kills whatever is rendering.
   - ComfyUI runs in tmux pane `comfy:0.0` via `~/.local/bin/comfy-start`, which holds all the launch
     flags. Restart it by sending Ctrl-C to that pane, waiting for `:8191` to close
     (`ss -ltn | grep -q :8191`), then sending `comfy-start` + Enter.
   - **Gotcha:** `comfy-start` refuses while `pgrep -f "main.py.*port 8191"` matches, and an ssh
     command line that contains that text matches itself. Wait on the port, not on `pgrep`.

## Writing it up

Changes worth remembering go into `~/me/brain/Projects/ComfyUI Mottoes/` (Brain vault
conventions apply: read `~/me/brain/CLAUDE.md` first) and into the vault's Active Work line
for the pack. This file holds how to work here. The vault holds what happened and why.
