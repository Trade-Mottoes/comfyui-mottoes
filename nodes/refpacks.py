"""What is in each RefPack under models/refpacks, over HTTP.

BExplains' RefPacks nodes keep encoded references as `.safetensors` files whose header
carries a JSON manifest (`bexplains_refpack`): the pack's name, its model family and one
record per entry. Their nodes read those files only while a workflow runs, so a client that
wants to offer packs — how many pictures each holds, what they look like — would have to
queue a job and wait behind any render. These routes answer from the files directly:

    GET /mottoes/refpacks                     one record per pack, see `list_packs`
    GET /mottoes/refpacks/thumb?file=&entry=&size=  an entry's stored picture as a PNG,
                                              at most `size` (default 512) on its long edge

The listing reads only each file's header (JSON, no tensors), so it needs nothing beyond
the standard library; a pack's hash is cached against its size and modification time.
"""

from __future__ import annotations

import hashlib
import json
import os
import struct

#: The manifest key RefPacks writes into a pack's safetensors metadata.
PACK_META = "bexplains_refpack"
#: Assembled reference sets live in a subfolder with this suffix; they are not packs.
SET_SUFFIX = ".references.safetensors"

_hashes: dict[str, tuple[int, int, str]] = {}


def default_root() -> str:
    """`models/refpacks`, where RefPacks' Save node writes."""
    import folder_paths  # ComfyUI's; only under a live server
    return os.path.join(folder_paths.models_dir, "refpacks")


def read_header(path: str) -> dict:
    """The safetensors header: tensor shapes, and `__metadata__` as strings."""
    with open(path, "rb") as f:
        (size,) = struct.unpack("<Q", f.read(8))
        if size > 64 * 1024 * 1024:
            raise ValueError("header too large")
        return json.loads(f.read(size))


def _sha256(path: str, stat: os.stat_result) -> str:
    known = _hashes.get(path)
    if known and known[0] == stat.st_size and known[1] == stat.st_mtime_ns:
        return known[2]
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    _hashes[path] = (stat.st_size, stat.st_mtime_ns, digest.hexdigest())
    return _hashes[path][2]


def describe(root: str, rel: str) -> dict:
    """One pack: its file, name, family, entries and identity.

    An entry is `{"kind": "image"|"video"|"audio"}`, with `width`/`height` of its stored
    picture (the first frame of a video) and `frames` for a video's stored frame count.
    """
    path = os.path.join(root, rel)
    stat = os.stat(path)
    header = read_header(path)
    manifest = json.loads((header.get("__metadata__") or {})[PACK_META])
    entries = []
    for record in manifest.get("entries", []):
        entry = {"kind": record.get("kind")}
        vision = header.get(record.get("vision_key") or "", {}).get("shape")
        if vision and len(vision) == 4:          # [N, H, W, 3]
            entry.update(height=vision[1], width=vision[2])
            if entry["kind"] == "video":
                entry["frames"] = vision[0]
        entries.append(entry)
    return {"file": rel, "name": manifest.get("name") or rel, "target": manifest.get("target"),
            "entries": entries, "bytes": stat.st_size, "modified": stat.st_mtime,
            "sha256": _sha256(path, stat)}


def list_packs(root: str) -> list[dict]:
    """Every pack under `root`, by relative path. A file that isn't a pack is reported with
    an `error` rather than dropped, so a client can say why it is missing."""
    packs = []
    if not os.path.isdir(root):
        return packs
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if not name.endswith(".safetensors") or name.endswith(SET_SUFFIX):
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), root).replace(os.sep, "/")
            try:
                packs.append(describe(root, rel))
            except Exception as exc:  # a foreign or torn file
                packs.append({"file": rel, "error": str(exc)})
    return sorted(packs, key=lambda p: p["file"])


def resolve(root: str, rel: str) -> str:
    """`rel` inside `root`, or ValueError — the route takes it from a query string."""
    path = os.path.realpath(os.path.join(root, rel))
    if not path.startswith(os.path.realpath(root) + os.sep) or not path.endswith(".safetensors"):
        raise ValueError("not a pack under models/refpacks")
    return path


def thumbnail_png(root: str, rel: str, entry: int, size: int = 512) -> bytes:
    """An entry's stored picture (a video's first frame), at most `size` on its long edge."""
    import io
    from PIL import Image
    from safetensors import safe_open

    path = resolve(root, rel)
    manifest = json.loads(read_header(path)["__metadata__"][PACK_META])
    key = manifest["entries"][entry].get("vision_key")
    if not key:
        raise ValueError("this entry has no picture")
    with safe_open(path, framework="pt") as f:
        frame = f.get_tensor(key)[0].float().clamp(0, 1)
    picture = Image.fromarray((frame * 255).round().byte().numpy())
    picture.thumbnail((size, size))
    out = io.BytesIO()
    picture.save(out, format="PNG")
    return out.getvalue()


try:  # pragma: no cover - exercised only under a live ComfyUI server
    from aiohttp import web
    from server import PromptServer

    @PromptServer.instance.routes.get("/mottoes/refpacks")
    async def _list_refpacks_route(request):
        return web.json_response(list_packs(default_root()))

    @PromptServer.instance.routes.get("/mottoes/refpacks/thumb")
    async def _refpack_thumb_route(request):
        try:
            body = thumbnail_png(default_root(), request.query.get("file", ""),
                                 int(request.query.get("entry", "0")),
                                 max(64, min(int(request.query.get("size", "512")), 2048)))
        except (ValueError, KeyError, IndexError, OSError) as exc:
            return web.json_response({"error": str(exc)}, status=404)
        return web.Response(body=body, content_type="image/png",
                            headers={"Cache-Control": "max-age=60"})
except Exception:
    pass
