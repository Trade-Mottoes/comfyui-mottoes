"""MiniMax H3 Continuation — open a render on the tail of the one before it.

**Three ways to carry a seam, one node.** A continuation's opening frames are the source's
last frames, which the export trims off as a recap. Core's `MiniMaxH3AddGuide` already
anchors those frames as pixels, VAE-encoded into a keyframe in the conditioning. This node
adds the three ways that work in latent space:

- **latent guide**: the same frame-0 keyframe, video and sound, plus the boundary held in
  the latent itself. The last `HANDOFF_TOKENS` video tokens of the overlap and all of its
  audio get a zero denoise mask. The earlier overlap tokens stay open, so H3 redraws the
  recap rather than copying it. The pinned edge gives it an exact boundary to leave from,
  and a direction of travel.
- **hard AV prefix**: the whole overlap, video and audio, written into the head of the
  latent and held there. The source's frames do not condition the new render; they are its
  first frames.
- **soft AV prefix**: the same, except the audio's last `SOFT_RELEASE_STEPS` steps are let
  go along a half cosine, so the new sound is not pinned to the old sound's last tick.

**The tail comes in either of two forms.** As frames plus a soundtrack (`image`, `audio`),
encoded here exactly as `MiniMaxH3AddGuide` encodes them. Or as the source's own AV latent
(`source_latent`, from a saved take), which skips the VAE round trip. A latent tail is what
makes the latent guide differ from core's guide at all: from frames, its keyframe is the
same bytes, and only the pinned edge is new.

**The overlap is a whole number of tokens, so its length is not free.** H3 packs frames
1, 4, 4, 4, 4 to a token, so a clip that opens on a token is `17k + 5` frames (5, 22, 39,
...). A tail cut that long from the END of any H3 latent starts on a token, since every H3
latent is itself `17k + 5`. The AV prefixes also need the audio boundary on a whole audio
step. Audio runs at 40 steps a second against 24 frames, so the frame count must also divide
by 3: 39, 90, 141.

The tail ends at the source's last frame. A window that stopped short would leave frames the
model regenerates differently, which shows as a pop at the cut.

The approach follows ComfyUI-MiniMaxH3-Easy's context continuity (MIT, nkxx188). The code
is this project's own.
"""

from __future__ import annotations

import math

#: The ways to carry a seam. Display strings double as the combo's values.
LATENT_GUIDE = "latent guide"
HARD_AV = "hard AV prefix"
SOFT_AV = "soft AV prefix"
MODES = (LATENT_GUIDE, HARD_AV, SOFT_AV)
AV_MODES = (HARD_AV, SOFT_AV)

#: Video tokens of the latent guide's overlap that are held, counted back from its end. One
#: token is the boundary. The one before it carries the motion the first new token reads.
HANDOFF_TOKENS = 2
#: Audio steps the soft prefix releases at the end of its overlap, about 0.2s.
SOFT_RELEASE_STEPS = 8

FPS = 24
AUDIO_STEPS_PER_SECOND = 40

NODE_ID = "MiniMax H3 Continuation (Mottoes)"


def video_tokens(frames: int) -> int:
    """Latent frames in an H3 clip of `frames` pixel frames (core's `video_latent_t`)."""
    return 2 if frames <= 5 else ((frames - 5) // 17) * 5 + 2


def audio_steps(frames: int) -> int:
    """Audio latent steps covering `frames` pixel frames."""
    return round(frames * AUDIO_STEPS_PER_SECOND / FPS)


def legal_overlaps(mode: str, longest: int = 200) -> list[int]:
    """The overlap lengths `mode` accepts, up to `longest` frames."""
    frames = [n for n in range(5, longest + 1) if n % 17 == 5]
    if mode in AV_MODES:
        frames = [n for n in frames if n % 3 == 0]
    return frames


def check_overlap(mode: str, frames: int, target_frames: int) -> None:
    """Refuse an overlap the latent cannot hold on a token and step boundary."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; one of {', '.join(MODES)}")
    if frames % 17 != 5:
        raise ValueError(f"an overlap of {frames} frames does not open on a token; "
                         f"use one of {legal_overlaps(mode)[:6]}")
    if mode in AV_MODES and frames % 3:
        raise ValueError(f"{mode} needs an overlap whose audio ends on a whole step; "
                         f"use one of {legal_overlaps(mode)[:4]}")
    if frames >= target_frames:
        raise ValueError(f"an overlap of {frames} frames leaves nothing of a "
                         f"{target_frames}-frame render to make")


def release_curve(steps: int):
    """The soft prefix's mask over its last `steps` audio steps, rising from 0 towards 1."""
    import torch
    i = torch.arange(1, steps + 1, dtype=torch.float32)
    return 0.5 - 0.5 * torch.cos(math.pi * i / steps)


def _full_masks(latent: dict, video, audio):
    """The latent's existing noise mask as full-size (video, audio) masks, all ones if none.

    A clip rendered to a fixed soundtrack arrives with its audio already frozen, and that
    has to survive: the masks this node writes are combined with it by `minimum`.
    """
    import torch
    import comfy.utils
    video_mask = torch.ones((video.shape[0], 1) + tuple(video.shape[2:]), dtype=torch.float32)
    audio_mask = torch.ones((audio.shape[0], 1) + tuple(audio.shape[2:]), dtype=torch.float32)
    existing = latent.get("noise_mask")
    if existing is None:
        return video_mask, audio_mask
    parts = existing.unbind() if getattr(existing, "is_nested", False) else [existing]
    video_mask = torch.minimum(video_mask, comfy.utils.reshape_mask(
        parts[0].float().cpu(), video_mask.shape))
    if len(parts) > 1:
        audio_mask = torch.minimum(audio_mask, comfy.utils.reshape_mask(
            parts[1].float().cpu(), audio_mask.shape))
    return video_mask, audio_mask


def _fit_steps(audio_latent, steps: int):
    """The last `steps` audio steps, the first one repeated in front if the tail is short."""
    import torch
    have = audio_latent.shape[-1]
    if have >= steps:
        return audio_latent[..., have - steps:]
    pad = audio_latent[..., :1].repeat((1,) * (audio_latent.ndim - 1) + (steps - have,))
    return torch.cat([pad, audio_latent], dim=-1)


def continue_latent(positive, latent: dict, mode: str, overlap: int,
                    tail_video, tail_audio):
    """Carry a tail into a target AV latent. -> (positive, latent)

    `tail_video` is the overlap's video latent, `[B, 24, tokens, h, w]` at the target's
    size. `tail_audio` is its audio latent, `[B, 32, 2, steps]`, or None for a silent
    source. Neither the conditioning nor the latent passed in is changed.
    """
    import torch
    import comfy.nested_tensor
    import node_helpers

    samples = latent["samples"]
    video, audio = (t.clone() for t in samples.unbind())
    target_frames = sum((1, 4, 4, 4, 4)[k % 5] for k in range(video.shape[2]))
    check_overlap(mode, overlap, target_frames)
    tokens, steps = video_tokens(overlap), audio_steps(overlap)
    if tuple(tail_video.shape[2:]) != (tokens,) + tuple(video.shape[3:]):
        raise ValueError(f"the tail's video latent is {tuple(tail_video.shape[2:])}; this "
                         f"render needs {(tokens,) + tuple(video.shape[3:])}")
    tail_video = tail_video.to(dtype=video.dtype)
    if tail_audio is not None:
        tail_audio = _fit_steps(tail_audio, steps).to(dtype=audio.dtype)

    video_mask, audio_mask = _full_masks(latent, video, audio)

    if mode == LATENT_GUIDE:
        keyframe = {"resolved_frame_index": 0, "latent": tail_video}
        if tail_audio is not None:
            keyframe["audio_latent"] = tail_audio
        keyframes = list(positive[0][1].get("minimax_keyframes", [])) + [keyframe]
        positive = node_helpers.conditioning_set_values(positive,
                                                        {"minimax_keyframes": keyframes})
        edge = max(0, tokens - HANDOFF_TOKENS)
        video[:, :, edge:tokens] = tail_video[:, :, edge:tokens]
        video_mask[:, :, edge:tokens] = 0.0
    else:
        video[:, :, :tokens] = tail_video
        video_mask[:, :, :tokens] = 0.0

    # **A frozen soundtrack wins.** A clip rendered to a fixed sound already holds all of its
    # audio, so writing the tail over its head would replace the soundtrack's opening with
    # the source's last second. Only the picture is carried then.
    if tail_audio is not None and bool(torch.any(audio_mask > 0)):
        audio[..., :steps] = tail_audio
        audio_mask[..., :steps] = 0.0
        if mode == SOFT_AV:
            release = min(SOFT_RELEASE_STEPS, steps)
            audio_mask[..., steps - release:steps] = release_curve(release)

    out = dict(latent)
    out["samples"] = comfy.nested_tensor.NestedTensor((video, audio))
    out["noise_mask"] = comfy.nested_tensor.NestedTensor((video_mask, audio_mask))
    return positive, out


def tail_from_latent(source: dict, overlap: int):
    """The last `overlap` frames of a saved take's AV latent. -> (video, audio)"""
    samples = source["samples"]
    if not getattr(samples, "is_nested", False) or len(samples.unbind()) != 2:
        raise ValueError("source_latent must be a MiniMax H3 AV latent")
    video, audio = samples.unbind()
    tokens = video_tokens(overlap)
    if video.shape[2] < tokens:
        raise ValueError(f"the source has {video.shape[2]} video tokens; the overlap needs "
                         f"{tokens}")
    return video[:, :, -tokens:], audio[..., -audio_steps(overlap):]


def tail_from_frames(image, audio, overlap: int, width: int, height: int, vae, audio_vae):
    """The last `overlap` frames and their sound, encoded as core's guide encodes them."""
    from comfy_extras.nodes_minimax_h3 import _encode_ref_audio, _resize
    if image.shape[0] < overlap:
        raise ValueError(f"the tail has {image.shape[0]} frames; the overlap needs {overlap}")
    if vae is None:
        raise ValueError("encoding the tail's frames needs the vae input")
    video = vae.encode(_resize(image[-overlap:], width, height, "center"))
    if audio is None:
        return video, None
    if audio_vae is None:
        raise ValueError("encoding the tail's sound needs the audio_vae input")
    waveform, rate = audio["waveform"], audio["sample_rate"]
    samples = round(overlap * rate / FPS)
    tail_audio, _ = _encode_ref_audio(audio_vae, {"waveform": waveform[..., -samples:],
                                                  "sample_rate": rate})
    return video, tail_audio


try:
    from comfy_api.latest import io
except ImportError:                                    # not inside ComfyUI
    io = None

if io is not None:
    class MiniMaxH3Continuation(io.ComfyNode):
        """Open a MiniMax H3 render on the tail of another, in latent space."""

        @classmethod
        def define_schema(cls):
            return io.Schema(
                node_id=NODE_ID,
                display_name=NODE_ID,
                category="model/conditioning/minimax",
                description=(
                    "Open a MiniMax H3 render on the last frames of another: a latent "
                    "guide with its boundary held, or the tail written into the latent's "
                    "head (hard or soft AV prefix). Give the tail as frames and sound, or "
                    "as the source's saved AV latent."),
                inputs=[
                    io.Conditioning.Input("positive"),
                    io.Latent.Input("latent", tooltip="The render's AV latent, from the "
                                    "reference node."),
                    io.Combo.Input("mode", options=list(MODES), default=LATENT_GUIDE),
                    io.Int.Input("overlap", default=39, min=5, max=361,
                                 tooltip="Frames the two renders share. 17k + 5 (5, 22, "
                                 "39, ...); the AV prefixes also need a multiple of 3 "
                                 "(39, 90, 141)."),
                    io.Vae.Input("vae", optional=True,
                                 tooltip="Video VAE, needed when the tail is frames."),
                    io.Vae.Input("audio_vae", optional=True,
                                 tooltip="Audio VAE, needed when the tail has sound."),
                    io.Image.Input("image", optional=True,
                                   tooltip="The source's last frames; the last `overlap` "
                                   "are used."),
                    io.Audio.Input("audio", optional=True,
                                   tooltip="The frames' soundtrack, ending where they end."),
                    io.Latent.Input("source_latent", optional=True,
                                    tooltip="The source take's own AV latent. Used instead "
                                    "of image and audio when connected."),
                ],
                outputs=[io.Conditioning.Output(display_name="positive"),
                         io.Latent.Output(display_name="latent")],
            )

        @classmethod
        def execute(cls, positive, latent, mode, overlap, vae=None, audio_vae=None,
                    image=None, audio=None, source_latent=None) -> io.NodeOutput:
            samples = latent["samples"]
            if (not getattr(samples, "is_nested", False) or len(samples.unbind()) != 2
                    or samples.unbind()[0].ndim != 5 or samples.unbind()[0].shape[1] != 24):
                raise ValueError(f"{NODE_ID} expects a MiniMax H3 AV latent")
            video = samples.unbind()[0]
            if source_latent is not None:
                tail_video, tail_audio = tail_from_latent(source_latent, overlap)
            elif image is not None:
                tail_video, tail_audio = tail_from_frames(
                    image, audio, overlap, video.shape[4] * 16, video.shape[3] * 16,
                    vae, audio_vae)
            else:
                raise ValueError("connect the tail: image (and audio), or source_latent")
            return io.NodeOutput(*continue_latent(positive, latent, mode, overlap,
                                                  tail_video, tail_audio))
