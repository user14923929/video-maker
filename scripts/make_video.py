#!/usr/bin/env python3
"""Render a video from a JSON storyboard using Pillow + ffmpeg.

Usage:
    python make_video.py storyboard.json output.mp4 [--preview]

See SKILL.md for the storyboard format.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import make_audio  # noqa: E402  (procedural sound generator)

FALLBACK_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


# ----------------------------------------------------------------- helpers
def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def find_font(family, bold):
    pattern = f"{family}:bold" if bold else family
    try:
        path = subprocess.run(["fc-match", "-f", "%{file}", pattern],
                              capture_output=True, text=True, timeout=10).stdout.strip()
        if path and os.path.exists(path):
            return path
    except Exception:
        pass
    return FALLBACK_FONT


def load_font(family, size, bold):
    path = find_font(family, bold)
    try:
        font = ImageFont.truetype(path, size)
    except Exception:
        font = ImageFont.truetype(FALLBACK_FONT, size)
    return font


def wrap(draw, text, font, max_w):
    lines = []
    for para in str(text).split("\n"):
        words, cur = para.split(" "), ""
        for w in words:
            test = (cur + " " + w).strip()
            if draw.textlength(test, font=font) <= max_w or not cur:
                cur = test
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def make_background(spec, W, H):
    if isinstance(spec, list) and len(spec) == 2:  # vertical gradient
        top, bot = np.array(hex2rgb(spec[0])), np.array(hex2rgb(spec[1]))
        ramp = np.linspace(0, 1, H)[:, None, None]
        arr = (top * (1 - ramp) + bot * ramp).astype(np.uint8)
        return Image.fromarray(np.repeat(arr, W, axis=1), "RGB")
    return Image.new("RGB", (W, H), hex2rgb(spec or "#101018"))


# ------------------------------------------------------------ text layers
class TextLayer:
    """Pre-laid-out text block; can be rendered fully or partially (typewriter)."""

    def __init__(self, W, H, blocks, family, position="center", box=False):
        self.W, self.H, self.box = W, H, box
        probe = ImageDraw.Draw(Image.new("RGBA", (W, H)))
        max_w = int(W * 0.84)
        cmds, y = [], 0
        for text, size, color, bold in blocks:
            if not text:
                continue
            font = load_font(family, int(size), bold)
            for line in wrap(probe, text, font, max_w):
                w = probe.textlength(line, font=font)
                cmds.append(dict(text=line, font=font, color=color,
                                 x=(W - w) / 2, y=y, size=size))
                y += int(size * 1.28)
            y += int(size * 0.35)
        total_h = max(y - int(blocks[-1][1] * 0.35), 1) if cmds else 0
        if position == "bottom":
            top = int(H * 0.90) - total_h
        elif position == "top":
            top = int(H * 0.08)
        else:
            top = (H - total_h) // 2
        for c in cmds:
            c["y"] += top
        self.cmds, self.top, self.total_h = cmds, top, total_h
        self.n_chars = sum(len(c["text"]) for c in cmds)

    def render(self, upto=None):
        layer = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        if self.box and self.cmds:
            pad = int(self.H * 0.025)
            x0 = min(c["x"] for c in self.cmds) - pad * 1.5
            x1 = max(c["x"] + d.textlength(c["text"], font=c["font"]) for c in self.cmds) + pad * 1.5
            d.rounded_rectangle([x0, self.top - pad, x1, self.top + self.total_h + pad],
                                radius=pad, fill=(0, 0, 0, 150))
        left = upto if upto is not None else 10 ** 9
        for c in self.cmds:
            if left <= 0:
                break
            txt = c["text"][:left]
            left -= len(c["text"])
            off = max(2, int(c["size"] * 0.04))
            if not self.box:
                d.text((c["x"] + off, c["y"] + off), txt, font=c["font"], fill=(0, 0, 0, 110))
            d.text((c["x"], c["y"]), txt, font=c["font"], fill=hex2rgb(c["color"]) + (255,))
        return layer


def paste_layer(base, layer, alpha=1.0, dy=0):
    if alpha <= 0:
        return base
    if alpha < 1:
        layer = layer.copy()
        layer.putalpha(layer.getchannel("A").point(lambda v: int(v * alpha)))
    base.paste(layer, (0, int(dy)), layer)
    return base


# ----------------------------------------------------------- frame sources
def probe_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", path], capture_output=True, text=True).stdout.strip()
    return float(out)


def text_scene(sc, cfg):
    W, H, fps = cfg["W"], cfg["H"], cfg["fps"]
    dur = float(sc.get("duration", 3.0))
    n = max(1, round(dur * fps))
    bg = make_background(sc.get("background", cfg["background"]), W, H)
    bgi = None
    if sc.get("background_image"):
        bgi = Image.open(sc["background_image"]).convert("RGB")
    dim = float(sc.get("dim", 0.3))
    bg_zoom = float(sc.get("bg_zoom", 1.08))
    fam, color = cfg["font"], sc.get("color", cfg["color"])
    layer = TextLayer(W, H, [
        (sc.get("title", ""), H * 0.09 * sc.get("scale", 1), color, True),
        (sc.get("subtitle", sc.get("text", "")), H * 0.045 * sc.get("scale", 1),
         sc.get("subcolor", "#c8c8d8"), False)], fam, sc.get("position", "center"))
    anim = sc.get("animation", "fade")
    anim_d = 0.8
    type_d = min(dur * 0.65, max(layer.n_chars / 18.0, 0.5))
    cache = {}
    for i in range(n):
        t = i / fps
        if bgi is not None:
            iw, ih = bgi.size
            z = 1 + (bg_zoom - 1) * (i / max(n - 1, 1))
            bw, bh = (ih * W / H, ih) if iw / ih > W / H else (iw, iw * H / W)
            cw, ch = bw / z, bh / z
            frame = bgi.resize((W, H), Image.BICUBIC, box=(iw / 2 - cw / 2, ih / 2 - ch / 2,
                                                          iw / 2 + cw / 2, ih / 2 + ch / 2))
            if dim:
                frame = Image.blend(frame, Image.new("RGB", (W, H), (0, 0, 0)), dim)
        else:
            frame = bg.copy()
        a, dy, upto = 1.0, 0, None
        if anim == "fade":
            a = smooth(t / anim_d)
        elif anim == "slide_up":
            k = smooth(t / anim_d)
            a, dy = k, (1 - k) * H * 0.06
        elif anim == "typewriter":
            upto = int(layer.n_chars * min(1.0, t / type_d))
        if sc.get("fade_out", True) and anim != "none" and dur - t < 0.4:
            a *= smooth((dur - t) / 0.4)
        key = upto
        if key not in cache:
            cache = {key: layer.render(upto)}
        yield np.asarray(paste_layer(frame, cache[key], a, dy))


def caption_layer(sc, cfg):
    cap = sc.get("caption")
    if not cap:
        return None
    return TextLayer(cfg["W"], cfg["H"], [(cap, cfg["H"] * 0.04, "#ffffff", True)],
                     cfg["font"], "bottom", box=True).render()


def image_scene(sc, cfg):
    W, H, fps = cfg["W"], cfg["H"], cfg["fps"]
    dur = float(sc.get("duration", 4.0))
    n = max(1, round(dur * fps))
    img = Image.open(sc["path"]).convert("RGB")
    iw, ih = img.size
    target = W / H
    if iw / ih > target:
        bh, bw = ih, ih * target
    else:
        bw, bh = iw, iw / target
    zoom_end = float(sc.get("zoom", 1.15))      # 1.0 = no movement
    pan = sc.get("pan", [0, 0])                 # fraction of free space, e.g. [0.5, 0]
    cap = caption_layer(sc, cfg)
    for i in range(n):
        t = i / max(n - 1, 1)
        z = 1 + (zoom_end - 1) * smooth(t)
        cw, ch = bw / z, bh / z
        cx = iw / 2 + pan[0] * (iw - cw) * (smooth(t) - 0.5)
        cy = ih / 2 + pan[1] * (ih - ch) * (smooth(t) - 0.5)
        box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
        frame = img.resize((W, H), Image.BICUBIC, box=box)
        if cap:
            paste_layer(frame, cap, smooth(i / fps / 0.5))
        yield np.asarray(frame)


def clip_scene(sc, cfg):
    W, H, fps = cfg["W"], cfg["H"], cfg["fps"]
    speed = float(sc.get("speed", 1.0))
    start = float(sc.get("start", 0))
    src_len = probe_duration(sc["path"]) - start
    dur = float(sc.get("duration", src_len / speed))
    if sc.get("fit", "cover") == "contain":
        fit = f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black"
    else:
        fit = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    vf = f"setpts=PTS/{speed},fps={fps},{fit},format=rgb24"
    cmd = ["ffmpeg", "-v", "error", "-ss", str(start), "-i", sc["path"],
           "-t", str(dur * speed), "-an", "-vf", vf, "-f", "rawvideo", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    cap = caption_layer(sc, cfg)
    size, i = W * H * 3, 0
    while i < round(dur * fps):
        buf = proc.stdout.read(size)
        if len(buf) < size:
            break
        frame = Image.frombuffer("RGB", (W, H), buf, "raw", "RGB", 0, 1).copy()
        if cap:
            paste_layer(frame, cap, smooth(i / fps / 0.5))
        yield np.asarray(frame)
        i += 1
    proc.stdout.close()
    proc.wait()


SOURCES = {"text": text_scene, "image": image_scene, "clip": clip_scene}


# ------------------------------------------------------------------ render
def render_segment(frames, cfg, out_path):
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{cfg['W']}x{cfg['H']}", "-r", str(cfg["fps"]), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", str(cfg["crf"]),
           "-pix_fmt", "yuv420p", out_path]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    count = 0
    for fr in frames:
        proc.stdin.write(fr.tobytes())
        count += 1
    proc.stdin.close()
    proc.wait()
    if proc.returncode != 0 or count == 0:
        raise RuntimeError(f"segment render failed ({out_path}), frames={count}")
    return count / cfg["fps"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("storyboard")
    ap.add_argument("output")
    ap.add_argument("--preview", action="store_true", help="half-size, low-fps quick render")
    args = ap.parse_args()

    sb = json.load(open(args.storyboard, encoding="utf-8"))
    W, H, fps = int(sb.get("width", 1280)), int(sb.get("height", 720)), int(sb.get("fps", 30))
    crf = 20
    if args.preview:
        W, H, fps, crf = W // 2 // 2 * 2, H // 2 // 2 * 2, min(fps, 15), 28
    cfg = dict(W=W, H=H, fps=fps, crf=crf, font=sb.get("font", "Inter"),
               background=sb.get("background", ["#12121f", "#1f1b3a"]),
               color=sb.get("color", "#ffffff"))
    default_tr = sb.get("transition", {"type": "fade", "duration": 0.6})

    tmp = tempfile.mkdtemp(prefix="vidmaker_")
    segs, durs, trans = [], [], []
    for i, sc in enumerate(sb["scenes"]):
        kind = sc.get("type", "text")
        if kind not in SOURCES:
            sys.exit(f"Unknown scene type: {kind}")
        path = os.path.join(tmp, f"seg{i:03d}.mp4")
        print(f"[{i + 1}/{len(sb['scenes'])}] {kind} ...", flush=True)
        durs.append(render_segment(SOURCES[kind](sc, cfg), cfg, path))
        segs.append(path)
        trans.append(sc.get("transition", default_tr))

    # chain xfade between segments
    inputs, filt, running, last = [], [], durs[0], "0:v"
    starts, tr_marks = [0.0], [0.0]
    for p in segs:
        inputs += ["-i", p]
    for i in range(1, len(segs)):
        tr = trans[i]
        ttype, td = tr.get("type", "fade"), float(tr.get("duration", 0.6))
        if ttype == "cut":
            ttype, td = "fade", 1.0 / fps
        td = max(1.0 / fps, min(td, durs[i - 1] * 0.5, durs[i] * 0.5))
        off = running - td
        starts.append(off)
        tr_marks.append(off)
        label = f"v{i}"
        filt.append(f"[{last}][{i}:v]xfade=transition={ttype}:duration={td:.3f}:offset={off:.3f}[{label}]")
        running += durs[i] - td
        last = label
    total = running

    tail = []
    fi, fo = float(sb.get("fade_in", 0)), float(sb.get("fade_out", 0))
    if fi:
        tail.append(f"fade=t=in:st=0:d={fi}")
    if fo:
        tail.append(f"fade=t=out:st={max(total - fo, 0):.3f}:d={fo}")
    if tail:
        filt.append(f"[{last}]{','.join(tail)}[vout]")
        last = "vout"
    elif filt:
        pass
    vmap = f"[{last}]" if filt else "0:v"

    # ---- audio: optional file + optional generated music / sfx
    audio = sb.get("audio") or {}
    sfx_events = []
    for i, sc in enumerate(sb["scenes"]):
        for ev in sc.get("sfx", []) if isinstance(sc.get("sfx", []), list) else [sc["sfx"]]:
            ev = {"type": ev} if isinstance(ev, str) else dict(ev)
            ev["at"] = starts[i] + float(ev.get("at", 0))
            sfx_events.append(ev)
    tsfx = sb.get("transition_sfx")
    if tsfx:
        tsfx = {"type": tsfx} if isinstance(tsfx, str) else dict(tsfx)
        for i in range(1, len(segs)):
            sfx_events.append(dict(tsfx, at=max(tr_marks[i] - float(tsfx.get("lead", 0.15)), 0)))
    gen_wav = None
    if audio.get("generate") or sfx_events:
        gen_wav = os.path.join(tmp, "generated.wav")
        print("synthesizing audio ...", flush=True)
        make_audio.build_master(total, audio.get("generate"), sfx_events, gen_wav,
                                music_volume=float(audio.get("volume", 0.5)),
                                sfx_volume=float(sb.get("sfx_volume", 0.7)),
                                fade_out=float(audio.get("fade_out", 1.5)),
                                seed=int(audio.get("seed", 0)))

    cmd = ["ffmpeg", "-y", "-v", "error"] + inputs
    a_labels = []
    next_in = len(segs)
    if audio.get("file"):
        if audio.get("loop", True):
            cmd += ["-stream_loop", "-1"]
        cmd += ["-i", audio["file"]]
        a_fo = float(audio.get("fade_out", 1.5))
        filt.append(f"[{next_in}:a]volume={audio.get('file_volume', audio.get('volume', 0.8))},"
                    f"afade=t=in:d=1,afade=t=out:st={max(total - a_fo, 0):.3f}:d={a_fo}[afile]")
        a_labels.append("[afile]")
        next_in += 1
    if gen_wav:
        cmd += ["-i", gen_wav]
        a_labels.append(f"[{next_in}:a]")
    if len(a_labels) == 2:
        filt.append(f"{a_labels[0]}{a_labels[1]}amix=inputs=2:duration=longest:normalize=0[aout]")
        amap = "[aout]"
    elif len(a_labels) == 1:
        # a raw input stream is mapped without brackets; a filter label keeps them
        amap = a_labels[0] if a_labels[0] == "[afile]" else a_labels[0].strip("[]")
    else:
        amap = None
    if filt:
        cmd += ["-filter_complex", ";".join(filt)]
    cmd += ["-map", vmap]
    if amap:
        cmd += ["-map", amap, "-c:a", "aac", "-b:a", "192k"]
    cmd += ["-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", args.output]
    subprocess.run(cmd, check=True)
    print(f"Done: {args.output}  ({total:.1f}s, {W}x{H}@{fps})")


if __name__ == "__main__":
    main()
