"""RefPack Join — several RefPacks as one, their entries in order.

BExplains' "Encode H3 Image Refpack" takes one IMAGE batch, so the pictures in one pack must
share a size, and a batch of pictures that don't is resized to the first. Encoding each
picture on its own keeps its own shape; this joins those single packs into one, the way the
receiving nodes expect a character's several views: one pack, one entry per picture.

Nothing is re-encoded: the entries (latent, vision pixels and their metadata) are carried
over as they are. The joined pack takes the first pack's name and model family, and refuses
packs of different families, which RefPacks' own receiver would refuse later.
"""

from __future__ import annotations

NODE_ID = "RefPack Join (Mottoes)"
PACK_TYPE = "BEXPLAINS_REFPACK"
SLOTS = 8


def join(packs: list[dict]) -> dict:
    """The packs as one: the first's fields, every pack's entries in order."""
    packs = [p for p in packs if p is not None]
    if not packs:
        raise ValueError("connect at least one RefPack")
    for pack in packs:
        if not isinstance(pack, dict) or not isinstance(pack.get("entries"), list):
            raise ValueError("every input must be a RefPack")
    targets = {p.get("target") for p in packs}
    if len(targets) > 1:
        raise ValueError(f"these packs are for different model families: {sorted(map(str, targets))}")
    joined = dict(packs[0])
    joined["entries"] = [entry for pack in packs for entry in pack["entries"]]
    return joined


class RefPackJoin:
    """Join up to eight RefPacks into one, entries in input order."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"refpack_1": (PACK_TYPE,)},
                "optional": {f"refpack_{i}": (PACK_TYPE,) for i in range(2, SLOTS + 1)}}

    RETURN_TYPES = (PACK_TYPE,)
    RETURN_NAMES = ("refpack",)
    FUNCTION = "run"
    CATEGORY = "BExplains/RefPacks"
    DESCRIPTION = ("Join RefPacks into one, their entries in order: encode each picture on its "
                   "own so it keeps its shape, then join them into the one pack a character "
                   "or an outfit is.")

    def run(self, refpack_1, **more):
        rest = [more[f"refpack_{i}"] for i in range(2, SLOTS + 1) if more.get(f"refpack_{i}") is not None]
        return (join([refpack_1, *rest]),)
