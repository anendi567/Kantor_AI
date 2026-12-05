import os, io, json, re, asyncio, subprocess, textwrap
from typing import List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from google import genai
from google.genai import types
import edge_tts
from PIL import Image, ImageDraw, ImageFont, ImageOps

load_dotenv()

os.makedirs("static/scenes", exist_ok=True)
os.makedirs("uploads/scenes", exist_ok=True)

app = FastAPI(title="Kantor 3D AI - Consistent Background & Proportional Camera")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory="static"), name="static")

API_KEY = os.getenv("GEMINI_API_KEY", "")
client = genai.Client(api_key=API_KEY) if API_KEY else None

AGENTS = {
    "Researcher": "Kamu adalah AI Researcher di Kantor 3D AI. Buat riset singkat, masalah audiens, dan hook viral untuk topik/produk ini.",
    "Scriptwriter": (
        "Kamu adalah AI Scriptwriter di Kantor 3D AI. Tulis tepat 4 kalimat voiceover pendek dan persuasif "
        "untuk 4 adegan video. Pisahkan per kalimat di baris baru, tanpa nomor atau emoji agar siap dibacakan TTS."
    ),
    "Visual Director": (
        "Kamu adalah AI Visual Director di Kantor 3D AI. Buat tepat 4 prompt adegan visual bahasa Inggris "
        "yang selaras dengan 4 adegan naskah, masing-masing 1 baris per adegan tanpa nomor atau bullet. "
        "Jaga latar tempat, suasana lingkungan, dan pencahayaan tetap konsisten di semua adegan, "
        "dengan framing kamera yang proporsional dan alami sesuai aksi tiap adegan."
    ),
    "Marketing": "Kamu adalah AI Marketing di Kantor 3D AI. Buat judul viral, caption jualan, dan hashtag TikTok Affiliate / YouTube Shorts."
}

PROPORTIONAL_CAMERA_GUIDES = [
    "Proportional medium shot at eye level, balanced headroom, engaging opening hook",
    "Proportional close-up / detail framing focusing on the product with natural depth of field",
    "Proportional medium shot with expressive body language explaining the key value",
    "Proportional medium shot with confident posture and clear closing call to action"
]

def clear_custom_scenes():
    for fname in os.listdir("uploads/scenes"):
        fpath = os.path.join("uploads/scenes", fname)
        if os.path.isfile(fpath):
            os.remove(fpath)

def split_sentences(text: str, topic: str) -> list:
    clean_text = re.sub(r'[*#>\-_`]', '', text)
    raw_lines = [line.strip() for line in clean_text.splitlines() if len(line.strip()) > 8]
    sentences = []
    for line in raw_lines:
        parts = [p.strip() for p in re.split(r'[.!?]+', line) if len(p.strip()) > 8]
        sentences.extend(parts)
    if not sentences:
        sentences = [topic]
    while len(sentences) < 4:
        sentences.append(sentences[-1])
    return sentences[:4]

def build_consistent_background(visual_text: str, topic: str, use_bg: bool) -> str:
    clean_vis = re.sub(r'[*#>\-_`]', '', visual_text)
    lines = [re.sub(r'^\d+[\).\s:-]+', '', l).strip() for l in clean_vis.splitlines() if len(l.strip()) > 8]
    combined = f"{topic} {visual_text}".lower()

    if use_bg:
        setting_phrase = "the exact uploaded background location with consistent surroundings, street/room layout, and lighting"
    elif any(k in combined for k in ["jalan", "jalanan", "street", "trotoar", "warung", "ruko", "motor", "indonesia"]):
        setting_phrase = (
            "an authentic Indonesian street sidewalk (trotoar) with local shopfronts/warung, tropical trees, "
            "overhead utility lines, and natural daytime sunlight"
        )
    else:
        setting_phrase = ""
        if lines:
            m = re.search(r'(?:in|inside|at|on)\s+(?:a|an|the)\s+([^.,;\n]+)', lines[0], flags=re.IGNORECASE)
            if m:
                setting_phrase = m.group(0).strip()
        if not setting_phrase:
            setting_phrase = "a consistent modern outdoor/studio location with natural lighting and coherent background details"

    return (
        f"Consistent background: stay in {setting_phrase} across all 4 scenes, "
        f"keeping the same environment, background elements, and natural light direction for '{topic}'."
    )

def build_flow_prompts(visual_text: str, sentences: list, topic: str, use_char: bool, use_prod: bool, use_bg: bool) -> list:
    clean_vis = re.sub(r'[*#>\-_`]', '', visual_text)
    lines = [re.sub(r'^\d+[\).\s:-]+', '', l).strip() for l in clean_vis.splitlines() if len(l.strip()) > 8]
    bg_lock = build_consistent_background(visual_text, topic, use_bg)

    prompts = []
    for i in range(4):
        base_action = lines[i] if i < len(lines) else f"Action for: {sentences[i]}"
        parts = [
            base_action,
            bg_lock,
            PROPORTIONAL_CAMERA_GUIDES[i]
        ]
        if use_char:
            parts.append("Keep the uploaded character's face, hair, and outfit consistent and naturally placed in the environment")
        if use_prod:
            parts.append("Show the uploaded product clearly and naturally integrated with matching lighting and shadows")
        parts.append("Vertical 9:16 framing, natural proportions, cohesive lighting, no text or watermarks")
        prompts.append(". ".join(parts) + ".")
    return prompts

def build_unified_scene_script(scene_num: int, visual_prompt: str, voice_text: str, bg_lock: str) -> str:
    return (
        f"Scene {scene_num} [Consistent Background + Proportional Camera + Voice]:\n"
        f"{bg_lock}\n"
        f"Camera & Visual: {visual_prompt}\n"
        f"Voiceover (Indonesian): \"{voice_text}\"\n"
        f"Delivery: Natural, engaging Indonesian voice matching the scene and proportional framing, vertical 9:16."
    )

@app.post("/upload-character")
async def upload_character(file: UploadFile = File(...)):
    content = await file.read()
    img = Image.open(io.BytesIO(content)).convert("RGBA")
    img.save("uploads/character.png", "PNG")
    return {"status": "ok", "message": "Foto karakter berhasil diperbarui!"}

@app.post("/upload-product")
async def upload_product(file: UploadFile = File(...)):
    content = await file.read()
    img = Image.open(io.BytesIO(content)).convert("RGBA")
    img.save("uploads/product.png", "PNG")
    return {"status": "ok", "message": "Foto produk berhasil diperbarui!"}

@app.post("/upload-background")
async def upload_background(file: UploadFile = File(...)):
    content = await file.read()
    img = Image.open(io.BytesIO(content)).convert("RGB")
    img.save("uploads/background.jpg", "JPEG", quality=92)
    return {"status": "ok", "message": "Latar belakang tetap berhasil diperbarui!"}

@app.post("/upload-flow-scenes")
async def upload_flow_scenes(files: List[UploadFile] = File(...)):
    clear_custom_scenes()
    saved = 0
    for idx, f in enumerate(files[:4]):
        content = await f.read()
        img = Image.open(io.BytesIO(content)).convert("RGB")
        img.save(f"uploads/scenes/flow_{idx+1}.jpg", "JPEG", quality=92)
        saved += 1
    return {"status": "ok", "count": saved, "message": f"{saved} foto adegan dari Flow siap dipakai!"}

@app.post("/clear-flow-scenes")
async def clear_flow_scenes():
    clear_custom_scenes()
    return {"status": "ok", "message": "Mode otomatis AI diaktifkan kembali."}

def create_scene_image(scene_prompt: str, idx: int, W: int, H: int, use_char: bool, use_prod: bool, use_bg: bool) -> Image.Image:
    full_w, full_h = W + 80, H + 140
    flow_path = f"uploads/scenes/flow_{idx+1}.jpg"
    char_path = "uploads/character.png"
    prod_path = "uploads/product.png"
    bg_path = "uploads/background.jpg"

    has_flow = os.path.exists(flow_path)
    has_char = use_char and os.path.exists(char_path)
    has_prod = use_prod and os.path.exists(prod_path)
    has_bg = use_bg and os.path.exists(bg_path)

    base_img = None

    if has_flow:
        flow_img = Image.open(flow_path).convert("RGB")
        base_img = ImageOps.fit(flow_img, (full_w, full_h), Image.Resampling.LANCZOS)

    if base_img is None and client:
        try:
            contents = []
            if has_bg:
                contents.append(Image.open(bg_path).convert("RGB"))
            if has_char:
                contents.append(Image.open(char_path).convert("RGB"))
            if has_prod:
                contents.append(Image.open(prod_path).convert("RGB"))
            contents.append(scene_prompt)

            res = client.models.generate_content(
                model="gemini-2.5-flash-image",
                contents=contents,
                config=types.GenerateContentConfig(
                    response_modalities=["IMAGE", "TEXT"]
                )
            )
            if res.candidates:
                for part in res.candidates[0].content.parts:
                    if getattr(part, "inline_data", None) and part.inline_data.data:
                        gen_img = Image.open(io.BytesIO(part.inline_data.data)).convert("RGB")
                        base_img = ImageOps.fit(gen_img, (full_w, full_h), Image.Resampling.LANCZOS)
                        break
        except Exception as e:
            print(f"[Info gemini-2.5-flash-image Scene {idx+1}]: {e}")

        if base_img is None:
            try:
                res_img = client.models.generate_images(
                    model="imagen-3.0-generate-002",
                    prompt=scene_prompt,
                    config=types.GenerateImagesConfig(
                        number_of_images=1,
                        aspect_ratio="9:16",
                        output_mime_type="image/jpeg"
                    )
                )
                if res_img.generated_images:
                    img_bytes = res_img.generated_images[0].image.image_bytes
                    gen_img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
                    base_img = ImageOps.fit(gen_img, (full_w, full_h), Image.Resampling.LANCZOS)
            except Exception as e2:
                print(f"[Info imagen-3.0 Scene {idx+1}]: {e2}")

    # Fallback konsisten: memakai latar belakang tetap yang sama di semua adegan
    if base_img is None:
        if has_bg:
            bg_raw = Image.open(bg_path).convert("RGB")
            base_img = ImageOps.fit(bg_raw, (full_w, full_h), Image.Resampling.LANCZOS)
        else:
            c1, c2 = (30, 58, 95), (125, 165, 195)
            base_img = Image.new("RGB", (full_w, full_h), c1)
            d = ImageDraw.Draw(base_img)
            for y in range(full_h):
                r = int(c1[0] + (c2[0] - c1[0]) * (y / full_h))
                g = int(c1[1] + (c2[1] - c1[1]) * (y / full_h))
                b = int(c1[2] + (c2[2] - c1[2]) * (y / full_h))
                d.line([(0, y), (full_w, y)], fill=(r, g, b))
            # Suasana jalanan/ruang konsisten
            d.rectangle([0, full_h - 420, full_w, full_h - 240], fill=(71, 85, 105))
            d.rectangle([0, full_h - 240, full_w, full_h], fill=(100, 116, 139))
            d.line([(0, full_h - 120), (full_w, full_h - 120)], fill=(250, 204, 21), width=6)

        canvas = base_img.convert("RGBA")
        if has_char:
            c_img = Image.open(char_path).convert("RGBA")
            c_img = ImageOps.contain(c_img, (340, 440), Image.Resampling.LANCZOS)
            cx = 36 if has_prod else ((full_w - c_img.width) // 2)
            cy = (full_h // 2) - 240
            canvas.paste(c_img, (cx, cy), c_img)
        if not has_flow and has_prod:
            prod = Image.open(prod_path).convert("RGBA")
            prod = ImageOps.contain(prod, (320, 320), Image.Resampling.LANCZOS)
            card_w, card_h = prod.width + 28, prod.height + 28
            px = (full_w - card_w - 36) if has_char else ((full_w - card_w) // 2)
            py = (full_h // 2) - 180
            overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            od = ImageDraw.Draw(overlay)
            od.rounded_rectangle([px, py, px + card_w, py + card_h], radius=22, fill=(255, 255, 255, 235), outline=(250, 204, 21, 255), width=4)
            canvas = Image.alpha_composite(canvas, overlay)
            canvas.paste(prod, (px + 14, py + 14), prod)
        base_img = canvas.convert("RGB")

    scene_file = f"static/scenes/scene_{idx+1}.jpg"
    base_img.save(scene_file, "JPEG", quality=90)
    return base_img

def build_proportional_frame(base_img: Image.Image, prog: float, idx: int, W: int, H: int) -> Image.Image:
    # Kamera proporsional: gerak zoom halus dan wajar per adegan tanpa kaku
    base_zoom = 1.0 + (0.04 * (idx % 2))
    zoom = base_zoom + (0.04 * prog)
    crop_w = int((W + 80) / zoom)
    crop_h = int((H + 140) / zoom)
    left = ((W + 80) - crop_w) // 2
    top = ((H + 140) - crop_h) // 2
    return base_img.crop((left, top, left + crop_w, top + crop_h)).resize((W, H), Image.Resampling.BILINEAR)

async def render_video_from_scenes(sentences: list, scenes_bg: list, out_file: str = "output_kantor_ai.mp4"):
    voice_text = ". ".join(sentences) + "."
    communicate = edge_tts.Communicate(voice_text, "id-ID-ArdiNeural")
    await communicate.save("voice.mp3")

    res = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", "voice.mp3"
    ])
    total_dur = max(4.0, float(res.strip()))
    per_scene = total_dur / len(sentences)
    blend_window = min(0.25, per_scene * 0.2)

    W, H, fps = 720, 1280, 24
    total_frames = int(total_dur * fps)
    font = ImageFont.truetype("Roboto-Bold.ttf", 36) if os.path.exists("Roboto-Bold.ttf") else ImageFont.load_default()
    font_tag = ImageFont.truetype("Roboto-Bold.ttf", 24) if os.path.exists("Roboto-Bold.ttf") else ImageFont.load_default()

    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-s", f"{W}x{H}", "-pix_fmt", "rgb24", "-r", str(fps),
        "-i", "-", "-i", "voice.mp3",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-shortest", out_file
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)

    for f_idx in range(total_frames):
        t = f_idx / fps
        s_idx = min(int(t / per_scene), len(sentences) - 1)
        scene_start = s_idx * per_scene
        prog = (t - scene_start) / per_scene

        frame = build_proportional_frame(scenes_bg[s_idx], prog, s_idx, W, H)

        if s_idx > 0 and (t - scene_start) < blend_window:
            alpha = (t - scene_start) / blend_window
            prev_frame = build_proportional_frame(scenes_bg[s_idx - 1], 1.0, s_idx - 1, W, H)
            frame = Image.blend(prev_frame, frame, alpha)

        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        odraw = ImageDraw.Draw(overlay)
        odraw.rounded_rectangle([32, H - 370, W - 32, H - 135], radius=24, fill=(15, 23, 42, 205))
        frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(frame)

        draw.rounded_rectangle([36, 52, 330, 98], radius=20, fill=(250, 204, 21))
        draw.text((183, 75), f"SCENE {s_idx+1}/{len(sentences)}", fill=(15, 23, 42), font=font_tag, anchor="mm")

        bar_w = int((t / total_dur) * (W - 72))
        draw.rectangle([36, H - 105, 36 + bar_w, H - 95], fill=(56, 189, 248))

        wrapped = textwrap.fill(sentences[s_idx], width=28)
        draw.multiline_text((W // 2, H - 252), wrapped, fill=(255, 255, 255), font=font, anchor="mm", align="center", spacing=12)

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    proc.wait()

HTML_DASHBOARD = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Kantor 3D AI - Latar Konsisten & Kamera Proporsional</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 16px; }
  .header { text-align: center; padding: 10px 0 14px; border-bottom: 1px solid #1e293b; }
  .header h1 { margin: 0; font-size: 1.3rem; color: #38bdf8; }
  .header p { margin: 4px 0 0; font-size: 0.8rem; color: #94a3b8; }
  .lock-banner { background: #172554; border: 1px solid #3b82f6; border-radius: 10px; padding: 9px 12px; font-size: 0.78rem; color: #bfdbfe; margin-top: 10px; }
  .asset-grid { display: grid; grid-template-columns: 1fr; gap: 10px; margin: 12px 0; }
  .upload-card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 11px; }
  .upload-card.flow-card { border-style: dashed; border-color: #a855f7; }
  .upload-title { font-size: 0.85rem; font-weight: bold; color: #38bdf8; }
  .flow-card .upload-title { color: #c084fc; }
  .upload-row { display: flex; align-items: center; gap: 8px; margin-top: 7px; }
  input[type="file"] { font-size: 0.78rem; color: #cbd5e1; flex: 1; }
  .preview-thumb { width: 46px; height: 46px; object-fit: cover; border-radius: 8px; display: none; border: 2px solid #22c55e; }
  .status-txt { font-size: 0.73rem; color: #94a3b8; margin-top: 4px; }
  .mini-btn { background: #334155; color: #e2e8f0; border: none; font-size: 0.75rem; padding: 6px 10px; border-radius: 7px; margin-top: 6px; cursor: pointer; }
  .input-box { display: flex; flex-direction: column; gap: 10px; margin: 12px 0; }
  textarea { width: 100%; box-sizing: border-box; background: #1e293b; color: #fff; border: 1px solid #334155; border-radius: 10px; padding: 12px; font-size: 0.9rem; min-height: 70px; }
  button.main-btn { background: linear-gradient(135deg, #0284c7, #2563eb); color: white; border: none; padding: 13px; border-radius: 10px; font-weight: bold; font-size: 0.95rem; cursor: pointer; }
  button:disabled { opacity: 0.5; }
  .video-box { display: none; background: #1e293b; border: 2px solid #22c55e; border-radius: 12px; padding: 14px; margin: 14px 0; text-align: center; }
  video { width: 100%; max-height: 400px; border-radius: 8px; background: #000; }
  .dl-btn { display: inline-block; margin-top: 10px; background: #16a34a; color: #fff; text-decoration: none; padding: 11px 18px; border-radius: 8px; font-weight: bold; font-size: 0.9rem; }
  .scene-pack-list { display: grid; grid-template-columns: 1fr; gap: 10px; margin-top: 10px; }
  .scene-pack { background: #0f172a; border: 1px solid #334155; border-radius: 10px; padding: 10px; }
  .scene-pack-head { font-weight: bold; color: #facc15; font-size: 0.85rem; margin-bottom: 6px; }
  .sub-label { font-size: 0.72rem; color: #94a3b8; margin-top: 6px; font-weight: bold; }
  .copy-box { background: #1e293b; border-radius: 8px; padding: 8px; font-size: 0.8rem; color: #e2e8f0; margin-top: 3px; line-height: 1.4; white-space: pre-line; }
  .copy-actions { display: flex; gap: 6px; margin-top: 8px; flex-wrap: wrap; }
  .copy-btn { background: #4f46e5; color: #fff; border: none; border-radius: 7px; padding: 6px 10px; font-size: 0.75rem; font-weight: bold; cursor: pointer; }
  .copy-btn.visual { background: #2563eb; }
  .copy-btn.voice { background: #0d9488; }
  .scene-gallery { display: grid; grid-template-columns: repeat(2, 1fr); gap: 8px; margin-top: 10px; }
  .scene-item { background: #0f172a; border-radius: 8px; padding: 6px; text-align: center; border: 1px solid #334155; }
  .scene-item img { width: 100%; border-radius: 6px; aspect-ratio: 9/16; object-fit: cover; }
  .scene-item a { display: block; margin-top: 4px; font-size: 0.75rem; color: #38bdf8; text-decoration: none; }
  .grid { display: grid; grid-template-columns: 1fr; gap: 12px; margin-top: 14px; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 14px; }
  .card-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }
  .agent-name { font-weight: bold; color: #38bdf8; font-size: 0.95rem; }
  .badge { font-size: 0.72rem; padding: 3px 8px; border-radius: 99px; background: #334155; color: #cbd5e1; }
  .badge.working { background: #ca8a04; color: #fff; }
  .badge.done { background: #16a34a; color: #fff; }
  .output { font-size: 0.85rem; line-height: 1.45; white-space: pre-wrap; color: #e2e8f0; max-height: 220px; overflow-y: auto; }
</style>
</head>
<body>
  <div class="header">
    <h1>🏢 Kantor 3D AI Studio</h1>
    <p>Latar Konsisten • Kamera Proporsional • Adegan + Suara Menyatu</p>
    <div class="lock-banner">📍 Mode Aktif: <b>Latar Belakang Konsisten</b> (tetap di lokasi yang sama) + <b>Kamera Proporsional</b> (framing wajar & natural tiap adegan).</div>
  </div>

  <div class="asset-grid">
    <div class="upload-card">
      <div class="upload-title">🧑 1. Foto Karakter (Bisa Diganti Tiap Ganti Produk)</div>
      <div class="upload-row">
        <input type="file" id="charFile" accept="image/*" onchange="uploadAsset('char')">
        <img id="charThumb" class="preview-thumb">
      </div>
      <div id="charStatus" class="status-txt">Kosongkan jika ingin memakai karakter bawaan otomatis.</div>
    </div>

    <div class="upload-card">
      <div class="upload-title">📦 2. Foto Produk (Opsional)</div>
      <div class="upload-row">
        <input type="file" id="prodFile" accept="image/*" onchange="uploadAsset('prod')">
        <img id="prodThumb" class="preview-thumb">
      </div>
      <div id="prodStatus" class="status-txt">Pilih foto produk dari galeri HP untuk ditampilkan di adegan.</div>
    </div>

    <div class="upload-card">
      <div class="upload-title">🛣️ 3. Latar Belakang Tetap (Opsional)</div>
      <div class="upload-row">
        <input type="file" id="bgFile" accept="image/*" onchange="uploadAsset('bg')">
        <img id="bgThumb" class="preview-thumb">
      </div>
      <div id="bgStatus" class="status-txt">Unggah 1 foto latar (mis. jalanan Indonesia) agar semua adegan tetap di latar yang sama.</div>
    </div>

    <div class="upload-card flow-card">
      <div class="upload-title">✨ 4. Upload Foto Adegan dari Google Flow (Opsional)</div>
      <div class="upload-row">
        <input type="file" id="flowFiles" accept="image/*" multiple onchange="uploadFlowScenes()">
      </div>
      <div id="flowStatus" class="status-txt">Pilih hingga 4 gambar hasil Google Flow, atau biarkan kosong agar otomatis.</div>
      <button type="button" class="mini-btn" onclick="clearFlow()">♻️ Pakai Mode Otomatis</button>
    </div>
  </div>

  <div class="input-box">
    <textarea id="topic" placeholder="Tulis topik konten atau review produk (mis. review produk di jalanan Indonesia)..."></textarea>
    <button id="runBtn" class="main-btn" onclick="startAgents()">🚀 Jalankan 6 Karyawan AI & Render Video</button>
  </div>

  <div id="videoBox" class="video-box">
    <h3 style="margin:0 0 10px; color:#4ade80;">🎬 Video Selesai Dirender!</h3>
    <video id="player" controls playsinline></video><br>
    <a class="dl-btn" href="/download-video" download="video_kantor_3d_ai.mp4">⬇️ Download Video MP4 ke HP</a>
  </div>

  <div class="grid">
    <div class="card"><div class="card-header"><span class="agent-name">🔍 1. Researcher</span><span id="status-Researcher" class="badge">Siap</span></div><div id="out-Researcher" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">✍️ 2. Scriptwriter</span><span id="status-Scriptwriter" class="badge">Siap</span></div><div id="out-Scriptwriter" class="output">Menunggu instruksi...</div></div>
    <div class="card">
      <div class="card-header"><span class="agent-name">🎬 3. Visual Director (Latar Konsisten & Kamera Proporsional)</span><span id="status-Visual Director" class="badge">Siap</span></div>
      <div id="out-Visual Director" class="output">Menunggu instruksi...</div>
      <div id="sceneCopyList" class="scene-pack-list"></div>
    </div>
    <div class="card">
      <div class="card-header"><span class="agent-name">🎨 4. Scene Artist</span><span id="status-Scene Artist" class="badge">Siap</span></div>
      <div id="out-Scene Artist" class="output">Menyiapkan 4 foto adegan dengan latar konsisten...</div>
      <div id="sceneGallery" class="scene-gallery"></div>
    </div>
    <div class="card"><div class="card-header"><span class="agent-name">📢 5. Marketing</span><span id="status-Marketing" class="badge">Siap</span></div><div id="out-Marketing" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎥 6. Video Producer (FFmpeg + TTS)</span><span id="status-Video Producer" class="badge">Siap</span></div><div id="out-Video Producer" class="output">Menggabungkan foto adegan + suara TTS menjadi video MP4...</div></div>
  </div>

<script>
  let hasChar = false, hasProd = false, hasBg = false;
  let scenePacksCache = [];

  function copyText(txt, btnEl) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(txt).catch(() => fallbackCopy(txt));
    } else {
      fallbackCopy(txt);
    }
    const old = btnEl.innerText;
    btnEl.innerText = '✅ Tersalin!';
    setTimeout(() => { btnEl.innerText = old; }, 1400);
  }

  function fallbackCopy(txt) {
    const ta = document.createElement('textarea');
    ta.value = txt;
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    document.body.removeChild(ta);
  }

  function copySceneByIndex(idx, kind, btnEl) {
    const item = scenePacksCache[idx];
    if (!item) return;
    let val = item.unified_script;
    if (kind === 'visual') val = item.visual_prompt;
    else if (kind === 'voice') val = item.voice_text;
    copyText(val, btnEl);
  }

  function renderSceneCopyCards(packs) {
    scenePacksCache = packs || [];
    const wrap = document.getElementById('sceneCopyList');
    if (!scenePacksCache.length) {
      wrap.innerHTML = '';
      return;
    }
    wrap.innerHTML = scenePacksCache.map((p, i) => `
      <div class="scene-pack">
        <div class="scene-pack-head">Adegan ${i + 1} (Latar Konsisten & Suara Menyatu)</div>
        <div class="sub-label">Paket Adegan + Suara Menyatu:</div>
        <div class="copy-box">${p.unified_script}</div>
        <div class="copy-actions">
          <button type="button" class="copy-btn" onclick="copySceneByIndex(${i}, 'unified', this)">🔗 Salin Adegan + Suara ${i + 1}</button>
          <button type="button" class="copy-btn visual" onclick="copySceneByIndex(${i}, 'visual', this)">📋 Visual Saja</button>
          <button type="button" class="copy-btn voice" onclick="copySceneByIndex(${i}, 'voice', this)">🎙️ Suara Saja</button>
        </div>
      </div>
    `).join('');
  }

  async function uploadAsset(type) {
    const map = {
      char: { input: 'charFile', thumb: 'charThumb', status: 'charStatus', url: '/upload-character', ok: '✅ Foto karakter aktif!' },
      prod: { input: 'prodFile', thumb: 'prodThumb', status: 'prodStatus', url: '/upload-product', ok: '✅ Foto produk aktif!' },
      bg:   { input: 'bgFile',   thumb: 'bgThumb',   status: 'bgStatus',   url: '/upload-background', ok: '✅ Latar belakang tetap aktif!' }
    };
    const cfg = map[type];
    const input = document.getElementById(cfg.input);
    if (!input.files.length) return;
    const file = input.files[0];
    const fd = new FormData();
    fd.append('file', file);
    const statusEl = document.getElementById(cfg.status);
    statusEl.innerText = '⏳ Mengunggah...';
    const res = await fetch(cfg.url, { method: 'POST', body: fd });
    if (res.ok) {
      if (type === 'char') hasChar = true;
      else if (type === 'prod') hasProd = true;
      else if (type === 'bg') hasBg = true;
      const thumb = document.getElementById(cfg.thumb);
      thumb.src = URL.createObjectURL(file);
      thumb.style.display = 'block';
      statusEl.innerText = cfg.ok;
      statusEl.style.color = '#4ade80';
    }
  }

  async function uploadFlowScenes() {
    const input = document.getElementById('flowFiles');
    if (!input.files.length) return;
    const fd = new FormData();
    for (let i = 0; i < Math.min(input.files.length, 4); i++) {
      fd.append('files', input.files[i]);
    }
    const statusEl = document.getElementById('flowStatus');
    statusEl.innerText = '⏳ Mengunggah gambar dari Google Flow...';
    const res = await fetch('/upload-flow-scenes', { method: 'POST', body: fd });
    const data = await res.json();
    if (res.ok) {
      statusEl.innerText = '✅ ' + data.message;
      statusEl.style.color = '#c084fc';
    }
  }

  async function clearFlow() {
    document.getElementById('flowFiles').value = '';
    const res = await fetch('/clear-flow-scenes', { method: 'POST' });
    const data = await res.json();
    const statusEl = document.getElementById('flowStatus');
    statusEl.innerText = '♻️ ' + data.message;
    statusEl.style.color = '#94a3b8';
  }

  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  let ws;
  function connect() {
    ws = new WebSocket(`${proto}//${location.host}/ws`);
    ws.onmessage = (e) => {
      const data = JSON.parse(e.data);
      if (data.agent) {
        const badge = document.getElementById('status-' + data.agent);
        const out = document.getElementById('out-' + data.agent);
        if (data.status === 'working') {
          badge.className = 'badge working'; badge.innerText = 'Bekerja...';
          out.innerText = data.message;
        } else if (data.status === 'done') {
          badge.className = 'badge done'; badge.innerText = 'Selesai';
          out.innerText = data.output;
        }
      }
      if (data.scene_packs) {
        renderSceneCopyCards(data.scene_packs);
      }
      if (data.scenes) {
        const gal = document.getElementById('sceneGallery');
        gal.innerHTML = data.scenes.map((url, i) => `
          <div class="scene-item">
            <img src="${url}?t=${Date.now()}">
            <a href="${url}" download="adegan_${i+1}.jpg">⬇️ Adegan ${i+1}</a>
          </div>
        `).join('');
      }
      if (data.video_ready) {
        const box = document.getElementById('videoBox');
        const player = document.getElementById('player');
        box.style.display = 'block';
        player.src = '/download-video?t=' + Date.now();
      }
      if (data.status === 'completed' || data.error) {
        document.getElementById('runBtn').disabled = false;
        document.getElementById('runBtn').innerText = '🚀 Jalankan 6 Karyawan AI & Render Video';
        if (data.error) alert(data.error);
      }
    };
    ws.onclose = () => setTimeout(connect, 2000);
  }
  connect();

  function startAgents() {
    const topic = document.getElementById('topic').value.trim();
    if (!topic) return alert('Isi topik atau deskripsi produk terlebih dahulu!');
    document.getElementById('videoBox').style.display = 'none';
    document.getElementById('sceneGallery').innerHTML = '';
    document.getElementById('sceneCopyList').innerHTML = '';
    document.getElementById('runBtn').disabled = true;
    document.getElementById('runBtn').innerText = '⏳ 6 Karyawan AI Sedang Bekerja...';
    ['Researcher','Scriptwriter','Visual Director','Scene Artist','Marketing','Video Producer'].forEach(a => {
      document.getElementById('status-' + a).className = 'badge';
      document.getElementById('status-' + a).innerText = 'Antre';
      document.getElementById('out-' + a).innerText = 'Menunggu giliran...';
    });
    ws.send(JSON.stringify({ topic, use_char: hasChar, use_prod: hasProd, use_bg: hasBg }));
  }
</script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
async def root():
    return HTML_DASHBOARD

@app.get("/download-video")
async def download_video():
    return FileResponse("output_kantor_ai.mp4", media_type="video/mp4", filename="video_kantor_3d_ai.mp4")

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_text()
            payload = json.loads(data)
            topic = payload.get("topic", "Konten motivasi")
            use_char = payload.get("use_char", False)
            use_prod = payload.get("use_prod", False)
            use_bg = payload.get("use_bg", False)

            if not client:
                await websocket.send_json({"error": "GEMINI_API_KEY belum diatur di .env"})
                continue

            context = f"Topik utama: {topic}\n"
            script_output = topic
            visual_output = ""

            for agent_name in ["Researcher", "Scriptwriter", "Visual Director"]:
                await websocket.send_json({"agent": agent_name, "status": "working", "message": f"{agent_name} sedang bekerja..."})
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=f"{AGENTS[agent_name]}\n\nKonteks proyek sejauh ini:\n{context}"
                )
                result_text = response.text or ""
                if agent_name == "Scriptwriter":
                    script_output = result_text
                elif agent_name == "Visual Director":
                    visual_output = result_text
                context += f"\n--- Hasil {agent_name} ---\n{result_text}\n"
                await websocket.send_json({"agent": agent_name, "status": "done", "output": result_text})

            sentences = split_sentences(script_output, topic)
            bg_lock = build_consistent_background(visual_output, topic, use_bg)
            flow_prompts = build_flow_prompts(visual_output, sentences, topic, use_char, use_prod, use_bg)
            scene_packs = [
                {
                    "scene": i + 1,
                    "visual_prompt": flow_prompts[i],
                    "voice_text": sentences[i],
                    "unified_script": build_unified_scene_script(i + 1, flow_prompts[i], sentences[i], bg_lock)
                }
                for i in range(len(sentences))
            ]
            await websocket.send_json({
                "agent": "Visual Director",
                "status": "done",
                "output": visual_output,
                "scene_packs": scene_packs
            })

            await websocket.send_json({"agent": "Scene Artist", "status": "working", "message": f"Menyiapkan {len(sentences)} foto adegan dengan latar konsisten..."})
            loop = asyncio.get_event_loop()
            tasks = [loop.run_in_executor(None, create_scene_image, flow_prompts[i], i, 720, 1280, use_char, use_prod, use_bg) for i in range(len(sentences))]
            scenes_bg = await asyncio.gather(*tasks)
            scene_urls = [f"/static/scenes/scene_{i+1}.jpg" for i in range(len(sentences))]
            await websocket.send_json({
                "agent": "Scene Artist",
                "status": "done",
                "output": f"{len(sentences)} foto adegan siap dengan latar konsisten! Klik gambar di bawah untuk mengunduh satuan.",
                "scenes": scene_urls
            })

            await websocket.send_json({"agent": "Marketing", "status": "working", "message": "Marketing sedang menyusun caption & hashtag..."})
            res_mkt = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=f"{AGENTS['Marketing']}\n\nKonteks proyek sejauh ini:\n{context}"
            )
            await websocket.send_json({"agent": agent_name if False else "Marketing", "status": "done", "output": res_mkt.text or ""})

            await websocket.send_json({"agent": "Video Producer", "status": "working", "message": "Menggabungkan semua adegan & suara narasi ke MP4..."})
            await render_video_from_scenes(sentences, scenes_bg, "output_kantor_ai.mp4")
            await websocket.send_json({"agent": "Video Producer", "status": "done", "output": "Video MP4 selesai dirender!"})
            await websocket.send_json({"status": "completed", "video_ready": True})
    except WebSocketDisconnect:
        pass
