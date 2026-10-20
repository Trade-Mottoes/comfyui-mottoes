"""Unit tests for MiniMax H3 Continuation (Mottoes).

The overlap arithmetic runs anywhere. What the node writes into a latent needs torch and
ComfyUI's own H3 helpers, so those tests skip unless ComfyUI imports: run them on the
render box, from the ComfyUI folder with its venv:

    cd /ai/comfy && .venv/bin/python -m unittest \
        custom_nodes/comfyui-mottoes/tests/test_minimax_h3_continuation.py
"""

import importlib.util
import os
import sys
import unittest

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

spec = importlib.util.spec_from_file_location(
    "mottoes_continuation_under_test",
    os.path.join(_ROOT, "nodes", "minimax_h3_continuation.py"))
node = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = node
spec.loader.exec_module(node)

try:
    import torch
    import comfy.nested_tensor
    from comfy_extras import nodes_minimax_h3 as core
except ImportError:                                    # not inside ComfyUI
    torch = core = None


class OverlapTests(unittest.TestCase):
    def test_a_guide_takes_any_clip_length_and_an_av_prefix_a_whole_audio_step(self):
        self.assertEqual(node.legal_overlaps(node.LATENT_GUIDE, 75), [5, 22, 39, 56, 73])
        self.assertEqual(node.legal_overlaps(node.HARD_AV, 150), [39, 90, 141])
        self.assertEqual(node.legal_overlaps(node.SOFT_AV, 150), [39, 90, 141])

    def test_an_av_overlap_ends_on_an_audio_step(self):
        for frames in node.legal_overlaps(node.HARD_AV, 400):
            with self.subTest(frames=frames):
                self.assertEqual(frames * node.AUDIO_STEPS_PER_SECOND % node.FPS, 0)

    def test_an_overlap_off_the_grid_is_refused_by_name(self):
        with self.assertRaisesRegex(ValueError, "does not open on a token"):
            node.check_overlap(node.LATENT_GUIDE, 24, 243)
        with self.assertRaisesRegex(ValueError, "whole step"):
            node.check_overlap(node.HARD_AV, 22, 243)
        with self.assertRaisesRegex(ValueError, "leaves nothing"):
            node.check_overlap(node.HARD_AV, 141, 141)
        node.check_overlap(node.SOFT_AV, 39, 243)

    def test_tokens_follow_the_one_four_four_four_four_packing(self):
        for frames in (5, 22, 39, 90, 141):
            with self.subTest(frames=frames):
                tokens = node.video_tokens(frames)
                self.assertEqual(sum((1, 4, 4, 4, 4)[k % 5] for k in range(tokens)), frames)


class FakeVae:
    """Encodes `[F, H, W, 3]` frames to an H3-shaped video latent, deterministically."""

    def encode(self, frames):
        tokens = node.video_tokens(frames.shape[0])
        h, w = frames.shape[1] // 16, frames.shape[2] // 16
        base = frames.mean().item()
        return torch.full((1, 24, tokens, h, w), base) + torch.arange(tokens).view(1, 1, -1, 1, 1)


def _target(frames=243, width=640, height=352, audio_mask=None):
    _, tokens, steps = core.temporal_shape(frames)
    video = torch.zeros(1, 24, tokens, height // 16, width // 16)
    audio = torch.zeros(1, 32, 2, steps)
    latent = {"samples": comfy.nested_tensor.NestedTensor((video, audio))}
    if audio_mask is not None:
        latent["noise_mask"] = comfy.nested_tensor.NestedTensor(
            (torch.ones(1, 1, tokens, 1, 1), audio_mask(steps)))
    return latent


def _positive():
    return [[torch.zeros(1, 4, 8), {}]]


def _tail(latent, overlap):
    video, _ = latent["samples"].unbind()
    tokens, steps = node.video_tokens(overlap), node.audio_steps(overlap)
    return (torch.randn(1, 24, tokens, video.shape[3], video.shape[4]),
            torch.randn(1, 32, 2, steps))


@unittest.skipIf(core is None, "ComfyUI is not importable here")
class LatentTests(unittest.TestCase):
    def test_the_arithmetic_is_cores(self):
        for frames in (5, 22, 39, 90, 141, 243):
            with self.subTest(frames=frames):
                _, tokens, steps = core.temporal_shape(frames)
                self.assertEqual(node.video_tokens(frames), tokens)
                self.assertEqual(node.audio_steps(frames), steps)

    def test_a_hard_prefix_holds_the_whole_overlap_and_frees_the_rest(self):
        target = _target()
        tail_v, tail_a = _tail(target, 39)
        positive, out = node.continue_latent(_positive(), target, node.HARD_AV, 39,
                                             tail_v, tail_a)
        video, audio = out["samples"].unbind()
        vmask, amask = out["noise_mask"].unbind()
        self.assertTrue(torch.equal(video[:, :, :12], tail_v))
        self.assertTrue(torch.equal(audio[..., :65], tail_a))
        self.assertEqual(vmask[:, :, :12].max().item(), 0.0)
        self.assertEqual(vmask[:, :, 12:].min().item(), 1.0)
        self.assertEqual(amask[..., :65].max().item(), 0.0)
        self.assertEqual(amask[..., 65:].min().item(), 1.0)
        self.assertNotIn("minimax_keyframes", positive[0][1])

    def test_a_soft_prefix_lets_its_last_audio_steps_go(self):
        target = _target()
        _, out = node.continue_latent(_positive(), target, node.SOFT_AV, 39,
                                      *_tail(target, 39))
        vmask, amask = out["noise_mask"].unbind()
        self.assertEqual(vmask[:, :, :12].max().item(), 0.0)
        released = amask[0, 0, 0, 57:65]
        self.assertEqual(amask[..., :57].max().item(), 0.0)
        self.assertTrue(torch.all(released[1:] > released[:-1]))
        self.assertAlmostEqual(released[-1].item(), 1.0, places=5)

    def test_a_latent_guide_adds_a_keyframe_and_holds_only_the_edge(self):
        target = _target()
        tail_v, tail_a = _tail(target, 39)
        positive, out = node.continue_latent(_positive(), target, node.LATENT_GUIDE, 39,
                                             tail_v, tail_a)
        [keyframe] = positive[0][1]["minimax_keyframes"]
        self.assertEqual(keyframe["resolved_frame_index"], 0)
        self.assertTrue(torch.equal(keyframe["latent"], tail_v))
        self.assertTrue(torch.equal(keyframe["audio_latent"], tail_a))
        video, _ = out["samples"].unbind()
        vmask, amask = out["noise_mask"].unbind()
        self.assertEqual(vmask[:, :, :10].min().item(), 1.0)
        self.assertEqual(vmask[:, :, 10:12].max().item(), 0.0)
        self.assertTrue(torch.equal(video[:, :, 10:12], tail_v[:, :, 10:12]))
        self.assertEqual(amask[..., :65].max().item(), 0.0)

    def test_the_inputs_are_left_alone(self):
        target, positive = _target(), _positive()
        node.continue_latent(positive, target, node.LATENT_GUIDE, 39, *_tail(target, 39))
        self.assertEqual(target["samples"].unbind()[0].abs().max().item(), 0.0)
        self.assertNotIn("noise_mask", target)
        self.assertEqual(positive[0][1], {})

    def test_a_frozen_soundtrack_keeps_its_sound(self):
        target = _target(audio_mask=lambda steps: torch.zeros(1, 1, 2, steps))
        tail_v, tail_a = _tail(target, 39)
        _, out = node.continue_latent(_positive(), target, node.HARD_AV, 39, tail_v, tail_a)
        _, audio = out["samples"].unbind()
        vmask, amask = out["noise_mask"].unbind()
        self.assertEqual(audio.abs().max().item(), 0.0)
        self.assertEqual(amask.max().item(), 0.0)
        self.assertEqual(vmask[:, :, :12].max().item(), 0.0)

    def test_a_tail_at_the_wrong_size_is_refused(self):
        target = _target()
        tail_v, tail_a = _tail(_target(width=1344, height=768), 39)
        with self.assertRaisesRegex(ValueError, "this render needs"):
            node.continue_latent(_positive(), target, node.HARD_AV, 39, tail_v, tail_a)

    def test_a_tail_from_a_saved_latent_is_its_last_frames(self):
        source = _target(frames=243)
        video, audio = (t.clone() for t in source["samples"].unbind())
        video[:, :, -12:] = 7.0
        audio[..., -65:] = 3.0
        source["samples"] = comfy.nested_tensor.NestedTensor((video, audio))
        tail_v, tail_a = node.tail_from_latent(source, 39)
        self.assertEqual(tuple(tail_v.shape[2:3]), (12,))
        self.assertEqual(tail_v.min().item(), 7.0)
        self.assertEqual((tail_a.shape[-1], tail_a.min().item()), (65, 3.0))

    def test_from_frames_the_keyframe_is_the_one_cores_guide_makes(self):
        target = _target()
        frames = torch.rand(48, 352, 640, 3)
        vae = FakeVae()
        tail_v, _ = node.tail_from_frames(frames, None, 39, 640, 352, vae, None)
        stock = core.MiniMaxH3AddGuide.execute(_positive(), target, 0, vae=vae,
                                               image=frames[-39:]).args[0]
        self.assertTrue(torch.equal(tail_v, stock[0][1]["minimax_keyframes"][0]["latent"]))


if __name__ == "__main__":
    unittest.main()
