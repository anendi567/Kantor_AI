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

app = FastAPI(title="Kantor 3D AI - Character, Product & Flow Studio")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory="static"), name="static")

API_KEY = os.getenv("GEMINI_API_KEY", "")
client = genai.Client(api_key=API_KEY) if API_KEY else None

AGENTS = {
    "Researcher": "Kamu adalah AI Researcher di Kantor 3D AI. Buat riset singkat, masalah audiens, dan hook viral untuk topik/produk ini.",
    "Scriptwriter": "Kamu adalah AI Scriptwriter di Kantor 3D AI. Tulis naskah voiceover pendek (4 kalimat pendek dan persuasif) tanpa emoji atau simbol aneh agar siap dibacakan TTS.",
    "Visual Director": "Kamu adalah AI Visual Director di Kantor 3D AI. Buat 4 prompt visual adegan bahasa Inggris siap pakai untuk Google Flow atau AI image generator.",
    "Marketing": "Kamu adalah AI Marketing di Kantor 3D AI. Buat judul viral, caption jualan, dan hashtag TikTok Affiliate / YouTube Shorts."
}

def clear_custom_scenes():
    for fname in os.listdir("uploads/scenes"):
        fpath = os.path.join("uploads/scenes", fname)
        if os.path.isfile(fpath):
            os.remove(fpath)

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
    return {"status": "ok", "message": "Mode otomatis API diaktifkan kembali."}

def create_scene_image(scene_text: str, idx: int, W: int, H: int, use_char: bool, use_prod: bool) -> Image.Image:
    full_w, full_h = W + 80, H + 140
    flow_path = f"uploads/scenes/flow_{idx+1}.jpg"
    char_path = "uploads/character.png"
    prod_path = "uploads/product.png"

    has_flow = os.path.exists(flow_path)
    has_char = use_char and os.path.exists(char_path)
    has_prod = use_prod and os.path.exists(prod_path)

    base_img = None

    # Prioritas 1: Foto adegan hasil buatan Google Flow yang diunggah user
    if has_flow:
        flow_img = Image.open(flow_path).convert("RGB")
        base_img = ImageOps.fit(flow_img, (full_w, full_h), Image.Resampling.LANCZOS)

    # Prioritas 2: Generate otomatis lewat Gemini API (gemini-2.5-flash-image lalu imagen-3.0-generate-002)
    if base_img is None and client:
        prompt = (
            f"3D animated character scene presenting '{scene_text}'. "
            f"Expressive Indonesian presenter with glasses and modern casual jacket, "
            f"cinematic studio lighting, vertical 9:16 composition, high detail, no text."
        )
        # 2a. Coba gemini-2.5-flash-image (sertakan foto karakter/produk jika ada)
        try:
            contents = []
            if has_char:
                contents.append(Image.open(char_path).convert("RGB"))
                prompt += " Keep the exact same face, hair, and outfit as the provided character image."
            if has_prod:
                contents.append(Image.open(prod_path).convert("RGB"))
                prompt += " Prominently feature the provided product in the scene."
            contents.append(prompt)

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

        # 2b. Coba imagen-3.0-generate-002 jika 2a belum menghasilkan gambar
        if base_img is None:
            try:
                res_img = client.models.generate_images(
                    model="imagen-3.0-generate-002",
                    prompt=prompt,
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

    # Prioritas 3: Komposisi latar gradasi + foto karakter/avatar + foto produk
    if base_img is None:
        palettes = [((15, 23, 42), (30, 58, 138)), ((24, 24, 27), (120, 53, 15)), ((17, 24, 39), (6, 78, 59)), ((30, 27, 75), (131, 24, 67))]
        c1, c2 = palettes[idx % len(palettes)]
        base_img = Image.new("RGB", (full_w, full_h), c1)
        d = ImageDraw.Draw(base_img)
        for y in range(full_h):
            r = int(c1[0] + (c2[0] - c1[0]) * (y / full_h))
            g = int(c1[1] + (c2[1] - c1[1]) * (y / full_h))
            b = int(c1[2] + (c2[2] - c1[2]) * (y / full_h))
            d.line([(0, y), (full_w, y)], fill=(r, g, b))

        if has_char:
            c_img = Image.open(char_path).convert("RGBA")
            c_img = ImageOps.contain(c_img, (420, 520), Image.Resampling.LANCZOS)
            cx = (full_w // 2 - 120) if has_prod else ((full_w - c_img.width) // 2)
            cy = (full_h // 2) - 240
            if has_prod:
                cx = max(35, cx - c_img.width // 2)
            canvas = base_img.convert("RGBA")
            canvas.paste(c_img, (cx, cy), c_img)
            base_img = canvas.convert("RGB")
        else:
            cx = (full_w // 2 - 120) if has_prod else (full_w // 2)
            cy = (full_h // 2) - 90
            d.ellipse([cx - 180, cy - 180, cx + 180, cy + 180], outline=(56, 189, 248), width=4)
            d.pieslice([cx - 150, cy + 80, cx + 150, cy + 320], 180, 360, fill=(30, 41, 59))
            d.ellipse([cx - 85, cy - 100, cx + 85, cy + 85], fill=(234, 179, 138))
            d.pieslice([cx - 92, cy - 115, cx + 92, cy + 12], 175, 365, fill=(20, 20, 25))
            d.rounded_rectangle([cx - 65, cy - 25, cx - 8, cy + 12], radius=7, outline=(15, 23, 42), width=4, fill=(255, 255, 255))
            d.rounded_rectangle([cx + 8, cy - 25, cx + 65, cy + 12], radius=7, outline=(15, 23, 42), width=4, fill=(255, 255, 255))
            d.line([(cx - 8, cy - 8), (cx + 8, cy - 8)], fill=(15, 23, 42), width=4)
            d.ellipse([cx - 42, cy - 12, cx - 28, cy + 2], fill=(15, 23, 42))
            d.ellipse([cx + 28, cy - 12, cx + 42, cy + 2], fill=(15, 23, 42))
            d.arc([cx - 30, cy + 22, cx + 30, cy + 55], 15, 165, fill=(120, 53, 15), width=4)

    # Jika tidak memakai foto Flow (mode AI/komposisi), tempelkan foto produk agar selalu terlihat jelas
    if not has_flow and has_prod:
        prod = Image.open(prod_path).convert("RGBA")
        box_size = 330 if idx % 2 == 0 else 360
        prod = ImageOps.contain(prod, (box_size, box_size), Image.Resampling.LANCZOS)
        card_w, card_h = prod.width + 32, prod.height + 32
        px = full_w - card_w - 50 if idx % 2 == 0 else (full_w - card_w) // 2
        py = (full_h // 2) - 180 if idx % 2 == 0 else (full_h // 2) - 240

        canvas = base_img.convert("RGBA")
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.rounded_rectangle([px, py, px + card_w, py + card_h], radius=24, fill=(255, 255, 255, 235), outline=(250, 204, 21, 255), width=5)
        canvas = Image.alpha_composite(canvas, overlay)
        canvas.paste(prod, (px + 16, py + 16), prod)
        base_img = canvas.convert("RGB")

    scene_file = f"static/scenes/scene_{idx+1}.jpg"
    base_img.save(scene_file, "JPEG", quality=90)
    return base_img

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
        prog = (t - s_idx * per_scene) / per_scene

        base_img = scenes_bg[s_idx]
        zoom = 1.0 + (0.08 * prog)
        crop_w = int((W + 80) / zoom)
        crop_h = int((H + 140) / zoom)
        left = ((W + 80) - crop_w) // 2
        top = ((H + 140) - crop_h) // 2
        frame = base_img.crop((left, top, left + crop_w, top + crop_h)).resize((W, H), Image.Resampling.BILINEAR)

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
<title>Kantor 3D AI - Studio Lengkap</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 16px; }
  .header { text-align: center; padding: 10px 0 14px; border-bottom: 1px solid #1e293b; }
  .header h1 { margin: 0; font-size: 1.3rem; color: #38bdf8; }
  .header p { margin: 4px 0 0; font-size: 0.8rem; color: #94a3b8; }
  .asset-grid { display: grid; grid-template-columns: 1fr; gap: 10px; margin: 12px 0; }
  .upload-card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 11px; }
  .upload-card.flow-card { border-style: dashed; border-color: #a855f7; }
  .upload-title { font-size: 0.85rem; font-weight: bold; color: #38bdf8; }
  .flow-card .upload-title { color: #c084fc; }
  .upload-row { display: flex; align-items: center; gap: 8px; margin-top: 7px; }
  input[type="file"] { font-size: 0.78rem; color: #cbd5e1; flex: 1; }
  .preview-thumb { width: 46px; height: 46px; object-fit: cover; border-radius: 8px; display: none; border: 2px solid #22c55e; }
  .status-txt { font-size: 0.73rem; color: #94a3b8; margin-top: 4px; }
  .mini-btn { background: #334155; color: #e2e8f0; font-size: 0.75rem; padding: 6px 10px; border-radius: 7px; margin-top: 6px; }
  .input-box { display: flex; flex-direction: column; gap: 10px; margin: 12px 0; }
  textarea { width: 100%; box-sizing: border-box; background: #1e293b; color: #fff; border: 1px solid #334155; border-radius: 10px; padding: 12px; font-size: 0.9rem; min-height: 70px; }
  button.main-btn { background: linear-gradient(135deg, #0284c7, #2563eb); color: white; border: none; padding: 13px; border-radius: 10px; font-weight: bold; font-size: 0.95rem; cursor: pointer; }
  button:disabled { opacity: 0.5; }
  .video-box { display: none; background: #1e293b; border: 2px solid #22c55e; border-radius: 12px; padding: 14px; margin: 14px 0; text-align: center; }
  video { width: 100%; max-height: 400px; border-radius: 8px; background: #000; }
  .dl-btn { display: inline-block; margin-top: 10px; background: #16a34a; color: #fff; text-decoration: none; padding: 11px 18px; border-radius: 8px; font-weight: bold; font-size: 0.9rem; }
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
    <p>Karakter Kustom • Produk • Google Flow • 6 Karyawan AI • MP4</p>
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

    <div class="upload-card flow-card">
      <div class="upload-title">✨ 3. Upload Foto Adegan dari Google Flow (Opsional)</div>
      <div class="upload-row">
        <input type="file" id="flowFiles" accept="image/*" multiple onchange="uploadFlowScenes()">
      </div>
      <div id="flowStatus" class="status-txt">Pilih hingga 4 gambar hasil Google Flow, atau biarkan kosong agar Scene Artist merender otomatis via AI.</div>
      <button type="button" class="mini-btn" onclick="clearFlow()">♻️ Pakai Mode Otomatis AI</button>
    </div>
  </div>

  <div class="input-box">
    <textarea id="topic" placeholder="Tulis topik konten atau review produk..."></textarea>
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
    <div class="card"><div class="card-header"><span class="agent-name">🎬 3. Visual Director</span><span id="status-Visual Director" class="badge">Siap</span></div><div id="out-Visual Director" class="output">Menunggu instruksi...</div></div>
    <div class="card">
      <div class="card-header"><span class="agent-name">🎨 4. Scene Artist (Render / Flow Adegan)</span><span id="status-Scene Artist" class="badge">Siap</span></div>
      <div id="out-Scene Artist" class="output">Menyiapkan 4 foto adegan...</div>
      <div id="sceneGallery" class="scene-gallery"></div>
    </div>
    <div class="card"><div class="card-header"><span class="agent-name">📢 5. Marketing</span><span id="status-Marketing" class="badge">Siap</span></div><div id="out-Marketing" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎥 6. Video Producer (FFmpeg + TTS)</span><span id="status-Video Producer" class="badge">Siap</span></div><div id="out-Video Producer" class="output">Menggabungkan foto adegan + suara TTS menjadi video MP4...</div></div>
  </div>

<script>
  let hasChar = false, hasProd = false;

  async function uploadAsset(type) {
    const input = document.getElementById(type === 'char' ? 'charFile' : 'prodFile');
    if (!input.files.length) return;
    const file = input.files[0];
    const fd = new FormData();
    fd.append('file', file);
    const statusEl = document.getElementById(type === 'char' ? 'charStatus' : 'prodStatus');
    statusEl.innerText = '⏳ Mengunggah...';
    const url = type === 'char' ? '/upload-character' : '/upload-product';
    const res = await fetch(url, { method: 'POST', body: fd });
    if (res.ok) {
      if (type === 'char') hasChar = true; else hasProd = true;
      const thumb = document.getElementById(type === 'char' ? 'charThumb' : 'prodThumb');
      thumb.src = URL.createObjectURL(file);
      thumb.style.display = 'block';
      statusEl.innerText = type === 'char' ? '✅ Foto karakter aktif!' : '✅ Foto produk aktif!';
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
    document.getElementById('runBtn').disabled = true;
    document.getElementById('runBtn').innerText = '⏳ 6 Karyawan AI Sedang Bekerja...';
    ['Researcher','Scriptwriter','Visual Director','Scene Artist','Marketing','Video Producer'].forEach(a => {
      document.getElementById('status-' + a).className = 'badge';
      document.getElementById('status-' + a).innerText = 'Antre';
      document.getElementById('out-' + a).innerText = 'Menunggu giliran...';
    });
    ws.send(JSON.stringify({ topic, use_char: hasChar, use_prod: hasProd }));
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

            if not client:
                await websocket.send_json({"error": "GEMINI_API_KEY belum diatur di .env"})
                continue

            context = f"Topik utama: {topic}\n"
            script_output = topic

            for agent_name in ["Researcher", "Scriptwriter", "Visual Director"]:
                await websocket.send_json({"agent": agent_name, "status": "working", "message": f"{agent_name} sedang bekerja..."})
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=f"{AGENTS[agent_name]}\n\nKonteks proyek sejauh ini:\n{context}"
                )
                result_text = response.text or ""
                if agent_name == "Scriptwriter":
                    script_output = result_text
                context += f"\n--- Hasil {agent_name} ---\n{result_text}\n"
                await websocket.send_json({"agent": agent_name, "status": "done", "output": result_text})

            clean_text = re.sub(r'[*#>\-_`]', '', script_output)
            sentences = [s.strip() for s in re.split(r'[.\n!?]+', clean_text) if len(s.strip()) > 12][:4]
            if not sentences:
                sentences = [topic]

            await websocket.send_json({"agent": "Scene Artist", "status": "working", "message": f"Menyiapkan {len(sentences)} foto adegan..."})
            loop = asyncio.get_event_loop()
            tasks = [loop.run_in_executor(None, create_scene_image, s, i, 720, 1280, use_char, use_prod) for i, s in enumerate(sentences)]
            scenes_bg = await asyncio.gather(*tasks)
            scene_urls = [f"/static/scenes/scene_{i+1}.jpg" for i in range(len(sentences))]
            await websocket.send_json({
                "agent": "Scene Artist",
                "status": "done",
                "output": f"{len(sentences)} foto adegan siap! Klik gambar di bawah untuk mengunduh satuan.",
                "scenes": scene_urls
            })

            await websocket.send_json({"agent": "Marketing", "status": "working", "message": "Marketing sedang menyusun caption & hashtag..."})
            res_mkt = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=f"{AGENTS['Marketing']}\n\nKonteks proyek sejauh ini:\n{context}"
            )
            await websocket.send_json({"agent": "Marketing", "status": "done", "output": res_mkt.text or ""})

            await websocket.send_json({"agent": "Video Producer", "status": "working", "message": "Menggabungkan semua adegan & suara narasi ke MP4..."})
            await render_video_from_scenes(sentences, scenes_bg, "output_kantor_ai.mp4")
            await websocket.send_json({"agent": "Video Producer", "status": "done", "output": "Video MP4 selesai dirender!"})
            await websocket.send_json({"status": "completed", "video_ready": True})
    except WebSocketDisconnect:
        pass
