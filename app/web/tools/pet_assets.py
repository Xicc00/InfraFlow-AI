"""Convert the dsh-pet animations the assistant uses into small files every browser can show with transparency.

    python web/tools/pet_assets.py <path to dsh-pet/dsh-pet/assets/webm>

Source: dsh-pet by PC2005-cloud (https://github.com/PC2005-cloud/dsh-pet). The character — the community "大肥鱼" whale
maid (prototype 溟月 by @上善无形, DeepSeek maid version by @ZipZipPipe; not an official DeepSeek image) — is licensed
CC BY-NC-SA 4.0: credit, non-commercial, same licence. The converted files in infraflow/pet/ stay under that licence
(see infraflow/pet/LICENSE.md); changes: selected 45 of 115 animations, cropped to 448×352, scaled to 336×264, re-encoded.

Format ("stacked alpha"): an H.264 MP4 twice as tall as the picture — colour on top, transparency mask below. The web
app draws both halves into one transparent WebGL canvas. Works in Chrome, Edge, Firefox and Safari/iOS (Safari cannot
show transparent WebM), and H.264 is about half the size of VP9-with-alpha at this quality.
Also writes web/src/pet/manifest.json (name → role, duration) and infraflow/pet/avatar.png (head, for the chat window).
"""
import concurrent.futures as cf
import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
WEB = HERE.parent
OUT = WEB.parent / "infraflow" / "pet"        # served at /pet by the app (one copy, not part of the web build)
CROP = "crop=448:352:96:0"          # same box for every animation, so the feet stay on one ground line
W, H = 336, 264
CRF = 28
BG = "0x262a52"                     # colour under transparent pixels: the character's own outline colour, no light fringe

# dsh-pet name → (file name, role). Roles follow dsh-pet's config: idle / turn (ends facing the other way) / drag /
# click / impact / move / work (thinking, busy, filing, waiting, success, error) / whisper (talking) / sleep / greet,
# and random actions small / play / snack / winter (winter = December–February only).
SELECTION = {
    "待机呼吸休闲": ("idle", "idle"), "东张西望": ("look-around", "turn"), "被鼠标拖拽悬空反馈": ("dragged", "drag"),
    "点击回应-开心跃动": ("click-hop", "click"), "点击回应-害羞惊讶": ("click-shy", "click"), "点击回应-傲娇生气": ("click-pout", "click"),
    "点击回应-挠痒咯咯笑": ("click-giggle", "click"), "点击回应-元气挥手": ("click-wave", "click"),
    "碰撞回应-眩晕扶额": ("bump-dizzy", "impact"),
    "螃蟹走路": ("walk-crab", "move"), "原地漂浮踏步": ("walk-float", "move"), "原地左转奔跑": ("run-left", "move"),
    "工作状态-思考冒泡": ("thinking", "work"), "工作状态-忙碌点按": ("busy", "work"), "工作状态-清点归档": ("filing", "work"),
    "工作状态-原地踱步张望": ("waiting", "work"), "工作状态-雀跃庆祝": ("celebrate", "work"), "工作状态-垂头叹气冒汗": ("sigh", "work"),
    "碎碎念-擦桌碎碎念": ("chat-wipe", "whisper"), "碎碎念-发呆碎碎念": ("chat-daydream", "whisper"), "碎碎念-对屏碎碎念": ("chat-screen", "whisper"),
    "睡觉-开始": ("sleep-start", "sleep"), "睡觉-循环": ("sleep-loop", "sleep"), "睡觉-起来": ("sleep-end", "sleep"),
    "女仆屈膝礼仪": ("curtsy", "greet"),
    "悠闲哼歌": ("hum", "small"), "超大伸懒腰": ("stretch", "small"), "原地敲击桌面互动": ("tap-desk", "small"), "哈欠连天": ("yawn", "small"),
    "被吓一跳": ("startled", "small"), "小幅度原地360度旋转展示": ("twirl", "small"), "轻快记录": ("notes", "small"), "写代码": ("coding", "small"),
    "摇扇纳凉": ("fan", "small"), "照镜子": ("mirror", "small"), "打瞌睡被惊醒": ("doze-wake", "small"), "用鲸鱼尾巴拍打地面": ("tail-slap", "small"),
    "原地专心玩魔方": ("cube", "play"), "鲸鱼吐泡泡特效": ("bubbles", "play"), "凭空生花": ("flower", "play"), "三球抛接": ("juggle", "play"),
    "轻快摇摆舞": ("dance", "play"), "扑克魔术": ("cards", "play"), "拆礼物": ("gift", "play"),
    "吃冰淇淋融化": ("icecream", "snack"), "堆雪人": ("snowman", "winter"),
}


def frames(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-count_packets", "-select_streams", "v:0", "-show_entries", "stream=nb_read_packets",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True).stdout
    return int(out.strip())


def convert(src_dir, name, slug):
    src = src_dir / f"{name}.webm"
    dst = OUT / f"{slug}.mp4"
    graph = (f"[0:v]{CROP},scale={W}:{H}:flags=lanczos,format=rgba,split[c][m];color=c={BG}:s={W}x{H}:r=24[bg];"
             f"[bg][c]overlay=shortest=1:format=auto,format=yuv420p[rgb];[m]alphaextract,format=yuv420p[al];[rgb][al]vstack,format=yuv420p")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-c:v", "libvpx-vp9", "-i", str(src), "-filter_complex", graph, "-c:v", "libx264",
                    "-crf", str(CRF), "-preset", "slow", "-tune", "animation", "-profile:v", "high", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", "-an", "-map_metadata", "-1", str(dst)], check=True)
    return slug, frames(dst), dst.stat().st_size


def avatar(src_dir):
    """Head and shoulders from the first idle frame, on transparency, 128×128."""
    tmp = OUT / "_frame.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-c:v", "libvpx-vp9", "-i", str(src_dir / "待机呼吸休闲.webm"), "-vf",
                    "crop=200:200:220:52,scale=128:128:flags=lanczos", "-frames:v", "1", str(tmp)], check=True)
    tmp.replace(OUT / "avatar.png")


def main():
    src_dir = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else "../dsh-pet/dsh-pet/assets/webm")
    missing = [n for n in SELECTION if not (src_dir / f"{n}.webm").is_file()]
    if missing:
        sys.exit(f"not found in {src_dir}: {', '.join(missing)}")
    OUT.mkdir(exist_ok=True)
    with cf.ThreadPoolExecutor(4) as pool:
        done = list(pool.map(lambda kv: convert(src_dir, kv[0], kv[1][0]), SELECTION.items()))
    roles = {slug: role for slug, role in SELECTION.values()}
    manifest = {"size": [W, H], "fps": 24, "anims": {slug: {"role": roles[slug], "sec": round(n / 24, 3)} for slug, n, _ in done}}
    (WEB / "src" / "pet" / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    avatar(src_dir)
    total = sum(size for *_, size in done)
    print(f"{len(done)} animations, {total / 1e6:.1f} MB → {OUT}")


if __name__ == "__main__":
    main()
