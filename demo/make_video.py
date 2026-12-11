#!/usr/bin/env python3
"""Build the MATA demo video (<=3 min) + README screenshots.

Runs the agent LIVE (real CoinGecko + Solana RPC output), then renders
a terminal-style video frame by frame with PIL and assembles with ffmpeg.

Usage: python3 demo/make_video.py
Output: demo/mata-demo.mp4, docs/screenshot-*.png
"""
import os
import subprocess
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FRAMES = os.path.join(ROOT, "demo", "frames")
DOCS = os.path.join(ROOT, "docs")
VIDEO = os.path.join(ROOT, "demo", "mata-demo.mp4")

W, H = 1280, 720
FPS = 12
BG = (13, 17, 23)
FG = (230, 237, 243)
GREEN = (63, 185, 80)
AMBER = (210, 153, 34)
DIM = (139, 148, 158)
ACCENT = (88, 166, 255)

MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
SANS_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


def run_agent(args):
    """Run the agent live; return stdout text."""
    proc = subprocess.run(
        [sys.executable, "agent.py"] + args,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return proc.stdout + proc.stderr


def blank():
    return Image.new("RGB", (W, H), BG)


def draw_terminal_base(draw):
    draw.rounded_rectangle([24, 24, W - 24, H - 24], radius=12, outline=(48, 54, 61), width=2)
    draw.ellipse([48, 42, 60, 54], fill=(255, 95, 86))
    draw.ellipse([68, 42, 80, 54], fill=(255, 189, 46))
    draw.ellipse([88, 42, 100, 54], fill=(39, 201, 63))
    draw.text((116, 36), "mata — zsh", font=font(MONO, 16), fill=DIM)


def render_terminal(lines, prompt="$ "):
    """lines: list of (text, color). Returns an Image."""
    img = blank()
    draw = ImageDraw.Draw(img)
    draw_terminal_base(draw)
    f = font(MONO, 19)
    y = 72
    for text, color in lines:
        for chunk in textwrap.wrap(text, width=96, replace_whitespace=False,
                                   drop_whitespace=False) or [""]:
            draw.text((48, y), chunk, font=f, fill=color)
            y += 26
            if y > H - 60:
                return img
    return img


def render_title(lines, accent_line=None):
    img = blank()
    draw = ImageDraw.Draw(img)
    draw.text((80, 200), "MATA", font=font(SANS_BOLD, 150), fill=GREEN)
    y = 380
    for text in lines:
        draw.text((84, y), text, font=font(MONO, 26), fill=FG)
        y += 44
    if accent_line:
        draw.text((84, y + 10), accent_line, font=font(MONO, 22), fill=ACCENT)
    return img


def clean_emoji(text):
    """DejaVu has no color-emoji glyphs (they render as boxes on video
    frames); swap them for plain-ASCII markers."""
    repl = {"🟢": "", "🟡": "", "🔴": "",
            "✅": "[ok]", "⚠️": "[!]", "ℹ️": "[i]", "⚪": ""}
    for k, v in repl.items():
        text = text.replace(k, v)
    return text.replace("**", "")


def render_memo_card(memo_path):
    """Render the memo as a document card (key sections only)."""
    with open(memo_path) as f:
        text = f.read()
    img = blank()
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([60, 40, W - 60, H - 40], radius=12, outline=(48, 54, 61), width=2)
    f_title = font(SANS_BOLD, 30)
    f_body = font(MONO, 17)
    lines = []
    for raw in text.splitlines():
        if raw.startswith("## Same-category"):
            break
        if raw.startswith("# "):
            lines.append(("TITLE", clean_emoji(raw[2:])))
        elif raw.startswith("**Verdict"):
            lines.append(("VERDICT", clean_emoji(raw)))
        elif raw.startswith("| ") and "---" not in raw and "Metric" not in raw:
            lines.append(("ROW", clean_emoji(raw)))
        elif raw.startswith("- "):
            lines.append(("FLAG", clean_emoji(raw)))
        if len(lines) >= 24:
            break
    y = 66
    for kind, raw in lines:
        if kind == "TITLE":
            draw.text((90, y), raw, font=f_title, fill=FG)
            y += 52
        elif kind == "VERDICT":
            draw.text((90, y), raw, font=font(MONO_BOLD, 20), fill=GREEN)
            y += 36
        elif kind == "ROW":
            cells = [c.strip() for c in raw.strip("|").split("|")]
            label = cells[0][:30]
            value = cells[1] if len(cells) > 1 else ""
            chunks = textwrap.wrap(value, width=58) or [""]
            draw.text((90, y), f"{label:<30} {chunks[0]}", font=f_body, fill=FG)
            y += 26
            for extra in chunks[1:]:
                draw.text((90, y), f"{'':<30} {extra}", font=f_body, fill=FG)
                y += 26
        elif kind == "FLAG":
            for chunk in textwrap.wrap(raw, width=100):
                draw.text((90, y), chunk, font=f_body, fill=AMBER)
                y += 26
        if y > H - 70:
            break
    return img


def frames_for_terminal_output(cmd, output, hold_frames=8):
    """Frames: type the command, then reveal output line by line."""
    frames = []
    shown = []
    # typing the command
    full = f"$ {cmd}"
    for i in range(1, len(full) + 1, 3):
        frames.append(render_terminal([(full[:i] + "▌", GREEN)]))
    frames.append(render_terminal([(full, GREEN)]))
    shown.append((full, GREEN))
    for line in output.splitlines():
        if not line.strip():
            continue
        color = GREEN if line.startswith("[") else FG
        shown.append((line, color))
        for _ in range(hold_frames):
            frames.append(render_terminal(list(shown)))
    # hold the final screen a bit
    for _ in range(24):
        frames.append(render_terminal(list(shown)))
    return frames


def hold(img, seconds):
    return [img] * int(seconds * FPS)


def main():
    os.makedirs(FRAMES, exist_ok=True)
    os.makedirs(DOCS, exist_ok=True)
    print("== running MATA live: BONK ==")
    bonk_out = run_agent(["BONK"])
    print(bonk_out)
    print("== running MATA live: watchlist ==")
    wl_out = run_agent(["--watchlist", "watchlist.txt"])
    print(wl_out)

    frames = []
    # 1. Title card
    frames += hold(render_title(
        ["Solana Token Due-Diligence Agent",
         "Live CoinGecko data  •  Solana on-chain facts"],
        "CoinGecko x Superteam  —  Long Tail: AI Agents"), 4)
    # 2. BONK run
    frames += frames_for_terminal_output("python3 agent.py BONK", bonk_out)
    # 3. Memo card
    memo_path = os.path.join(ROOT, "memos", "memo-bonk.md")
    memo_img = render_memo_card(memo_path)
    frames += hold(memo_img, 10)
    # 4. Watchlist run
    frames += frames_for_terminal_output(
        "python3 agent.py --watchlist watchlist.txt", wl_out)
    # 5. End card
    frames += hold(render_title(
        ["One command. One memo. No rugs."],
        "github.com/BangkitNovendy11  •  MATA — research, not financial advice"), 5)

    print(f"rendering {len(frames)} frames ...")
    for i, img in enumerate(frames):
        img.save(os.path.join(FRAMES, f"frame_{i:04d}.png"))
    # Screenshots for README (mid-run terminal, memo, watchlist end)
    term_img = render_terminal([(f"$ python3 agent.py BONK", GREEN)] +
                               [(l, GREEN if l.startswith("[") else FG)
                                for l in bonk_out.splitlines() if l.strip()])
    term_img.save(os.path.join(DOCS, "screenshot-terminal.png"))
    memo_img.save(os.path.join(DOCS, "screenshot-memo.png"))
    wl_img = render_terminal([(f"$ python3 agent.py --watchlist watchlist.txt", GREEN)] +
                             [(l, FG) for l in wl_out.splitlines() if l.strip()])
    wl_img.save(os.path.join(DOCS, "screenshot-watchlist.png"))

    print("assembling video with ffmpeg ...")
    subprocess.run([
        "ffmpeg", "-y", "-framerate", str(FPS),
        "-i", os.path.join(FRAMES, "frame_%04d.png"),
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", VIDEO,
    ], check=True, capture_output=True)
    # cleanup frames
    for f in os.listdir(FRAMES):
        os.remove(os.path.join(FRAMES, f))
    os.rmdir(FRAMES)
    dur = len(frames) / FPS
    print(f"done: {VIDEO} ({dur:.0f}s, {len(frames)} frames)")
    print(f"screenshots in {DOCS}")


if __name__ == "__main__":
    main()
