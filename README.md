# ComfyUI-Mottoes

A small pack of modern, **Vue-based** ComfyUI nodes with in-node editors — no
canvas-drawing gymnastics, just real DOM widgets that follow the active theme.

## Nodes

### Prompt Builder (Mottoes)
Compose a prompt from reorderable, toggleable sections with seeded wildcards
(`{a|b|c}` weighted choice, `[a|b|c]` sequential arrays, `__wildcard__` files).
Resolution runs in Python at execution time and also backs a live preview, so
what you preview is what you render. Supports pinning, locking, and history.

### Workflow Metadata Resolver (Mottoes)
A declaration node with a graph-aware picker: bind arbitrary workflow node
inputs to named metadata fields (searchable, reorderable, groupable, typed),
with a non-destructive auto-fill that traces the sampler and common fields.

### Multi Lora Loader (Mottoes)
Stack any number of LoRAs onto `MODEL`/`CLIP` in one node — per-row on/off
switch, searchable LoRA picker, strength field, inline reorder buttons + drag
handle, and a toggle-all header. Outputs `MODEL`, `CLIP`, and a structured
`LORA_INFO` (name, hash, weight, CivitAI metadata) directly. A modern
alternative to rgthree's Power Lora Loader.

### Group Muter (Mottoes) / Group Bypasser (Mottoes)
Mute or bypass whole workflow groups from a list of switches — one row per group
in the graph the node sits in, with a colour swatch and a jump-to-group button.
Each node keeps its own subset: ✕ drops a group from the list (bound by group id,
so renaming is fine) and the settings panel puts it back, so a busy workflow can
have one node for the three groups you actually toggle. Also a title filter
(plain text or `/regex/`), position or A→Z ordering, and an optional "at most
one" / "exactly one" restriction for switching between alternative pipelines. The
graph is the only state: the switches read the real node modes, so muting a group
with Ctrl+M or from a second toggle node shows up here too. Modern alternatives
to rgthree's Fast Groups Muter / Bypasser, which draw canvas widgets the Vue
renderer (Nodes 2.0) does not render.

### MiniMax H3 Canvas (Mottoes)
Say aspect ratio, area in megapixels and roughly how long; get `width`, `height`,
`length`, `fps` and the duration you actually got. Wire the first three into
**MiniMax H3 Reference to Video** (or Image to Video) and `fps` into **Create
Video**.

H3 takes three numbers none of which can be picked freely — each axis has to land
on a multiple of 32, and the frame count has to satisfy `n % 17 == 5` (5, 22, 39
… one legal duration every ~0.708s at 24fps). A graph with them typed in is one
you cannot safely edit: drop the quality to look at the blocking and you are
doing square roots by hand; change the duration and you are counting in
seventeens. This node puts those rules back inside the workflow, so the same file
can be re-tiered, re-timed or hung off a different sampler and still be right.

Duration is a **ceiling**: `seconds` rounds up to the next legal frame count, the
same direction the model's own alignment rounds, and the `seconds` output says
what you got. Nothing is clamped to H3's trained range (~124–362 frames) — outside
it is legal and out of distribution, which is a thing to be told about rather than
prevented. The aspect is a text field rather than a dropdown so that any ratio an
application passes in is accepted; `:`, `x` and `/` all work as separators.

### MiniMax H3 Reference to Video (Mottoes)
Core's **MiniMax H3 Reference to Video** with up to 16 reference images, videos and
audios, where core declares 9, 3 and 3. Those limits are the stock node's input
declarations, not the model's: its `execute` walks whatever it is given. This node
declares the same inputs with more slots and hands `execute` to the stock node, so
references are encoded exactly as core encodes them. Every reference rides every
sampling step, so each one added costs render time.

### MiniMax H3 Continuation (Mottoes)
Opens a MiniMax H3 render on the last frames of another, in latent space. Wire it between
the reference node and the sampler: it takes the reference node's conditioning and AV
latent and hands both on. There are three modes:

- **latent guide**: a frame-0 keyframe of the tail, video and sound, as core's
  **Add Guide** makes one. The last two video tokens of the overlap and all of its audio
  are also held in the latent, so the render leaves from an exact boundary.
- **hard AV prefix**: the whole overlap, video and audio, is written into the head of the
  latent and held there.
- **soft AV prefix**: the same, except the audio's last 8 steps are released gradually.

The tail is either frames plus their soundtrack, encoded exactly as Add Guide encodes them,
or the source take's own AV latent, which skips the VAE round trip. `overlap` must open on a
token, `17k + 5` frames (5, 22, 39, ...). The AV prefixes also need the audio to end on a
whole step, which means 39, 90 or 141 frames. A clip rendered to a frozen soundtrack keeps
its sound, and only the picture is carried.

### RefPack Join (Mottoes)
Joins up to eight of BExplains' RefPacks into one, their entries in input order. RefPacks'
image encoder takes one IMAGE batch, so pictures of different sizes are resized to the first.
Encode each picture on its own and join the packs here, and each keeps its own shape. Nothing
is re-encoded. The joined pack takes the first pack's name and model family, and packs of
different families are refused.

## Routes

`GET /mottoes/refpacks` lists the RefPacks under `models/refpacks`: each pack's name, model
family, entries and hash. `GET /mottoes/refpacks/thumb?file=&entry=&size=` returns an entry's
stored picture as a PNG, at most `size` px (default 512) on its long edge. Both read the files
directly, so a client can offer packs without queueing a job behind a render.

## Commands

Frontend-only extras, no node involved. They appear in the command palette
and under Settings → Keybindings:

- **Toggle link visibility (hide / show)** — flip every link in the graph between
  hidden and the last visible render mode.
- **Toggle Bookmarks panel** — open the Bookmarks sidebar, which jumps the canvas
  to a workflow group. Bookmarks bind to a group's stable id (renaming is fine),
  travel with the workflow, and take their own per-bookmark hotkeys assigned
  inside the panel.
- **Canvas passthrough: toggle** and **Canvas: pan left / right / up / down** —
  see Canvas passthrough below.

None of them ships a **default hotkey**, deliberately. When two extensions declare the
same default combo, ComfyUI throws `Keybinding on <combo> already exists on
<command>` on every load and drops one of them — and that error can't be cleared
from the settings UI, because the check runs against the defaults map that
Settings never writes to. So pick your own combos in Settings → Keybindings; one
already claimed by another pack is fair game there (it prompts to overwrite),
since a user keybinding sits outside the defaults map entirely.

## Canvas passthrough

Always on, no node:

- **Hold Space to pan from anywhere.** Stock ComfyUI only starts Space-to-pan
  while the canvas has focus. Here Space works after clicking into a node's UI
  too, and DOM widgets let the drag through while it's held. Space still types
  in text fields and presses a focused button.
- **The wheel over a node's UI has one owner per gesture.** A text box that can
  scroll keeps the whole gesture and stops at its ends. It never spills over
  into zooming the canvas. Over a node UI with nothing to scroll, the wheel
  goes to the canvas. Pinch and Ctrl/Cmd+wheel always go to the canvas.
- Whether a two-finger drag on the canvas zooms or pans is ComfyUI's own
  **Settings → LiteGraph → Canvas Navigation → Mouse Wheel Scroll**. Set it to
  panning for a trackpad, and pinch to zoom.

## Install

Clone into your ComfyUI `custom_nodes` folder and restart ComfyUI:

```bash
cd ComfyUI/custom_nodes
git clone git@github.com:Trade-Mottoes/comfyui-mottoes.git
```

Dependencies (`requests`, `tqdm`) ship with ComfyUI; nothing extra to install.

## Development

```bash
python -m pytest tests/        # or: python -m unittest discover -s tests
```

The Python resolution/parse logic is dependency-free and unit-tested without a
running ComfyUI. The reference node is built from core's own node, and the continuation
node writes core's latents, so their tests skip unless ComfyUI imports: run them from the
ComfyUI folder with its venv. The
frontend vendors Vue (`js/lib/`) and compiles templates at runtime — no build step.

## License

MIT (see [LICENSE](LICENSE)). The node implementations and their editors are
original work. Three helper modules under `services/` (`hashing.py`,
`civitai.py`, `file_utils.py`) are vendored from
[ComfyUI-Image-Saver](https://github.com/alexopus/ComfyUI-Image-Saver)
(MIT © 2023 Girish Gopaul) — see [NOTICE](NOTICE) for full attribution.

`services/h3kit/` is a byte-for-byte copy of two modules from the same author's
Gallery project, so that MiniMax H3 Canvas and that application's compiler cannot
disagree about what a legal canvas and frame count are. **Edit them there and
re-copy, not here** — Gallery's test suite fails on any difference.
