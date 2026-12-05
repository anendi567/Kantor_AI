import os, io, json, re, time, asyncio, subprocess, textwrap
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
os.makedirs("uploads", exist_ok=True)

app = FastAPI(title="Kantor 3D AI - Product & Scene Studio")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory="static"), name="static")

API_KEY = os.getenv("GEMINI_API_KEY", "")
client = genai.Client(api_key=API_KEY) if API_KEY else None

AGENTS = {
    "Researcher": "Kamu adalah AI Researcher di Kantor 3D AI. Buat riset singkat, masalah audiens, dan hook viral untuk topik/produk ini.",
    "Scriptwriter": "Kamu adalah AI Scriptwriter di Kantor 3D AI. Tulis naskah voiceover pendek (4 kalimat pendek dan persuasif) untuk karakter Nendi tanpa emoji atau simbol aneh agar siap dibacakan TTS.",
    "Visual Director": "Kamu adalah AI Visual Director di Kantor 3D AI. Buat 4 deskripsi adegan visual bahasa Inggris untuk karakter 3D animasi bernama Nendi.",
    "Marketing": "Kamu adalah AI Marketing di Kantor 3D AI. Buat judul viral, caption jualan, dan hashtag TikTok Affiliate / YouTube Shorts."
}

@app.post("/upload-product")
async def upload_product(file: UploadFile = File(...)):
    save_path = "uploads/product.png"
    content = await file.read()
    img = Image.open(io.BytesIO(content)).convert("RGBA")
    img.save(save_path, "PNG")
    return {"status": "ok", "message": "Foto produk berhasil disimpan!"}

def create_scene_image(scene_text: str, idx: int, W: int, H: int, use_product: bool) -> Image.Image:
    full_w, full_h = W + 80, H + 140
    product_path = "uploads/product.png"
    has_product = use_product and os.path.exists(product_path)

    base_img = None
    # 1. Coba generate latar/adegan 3D Nendi dengan Imagen 3
    if client:
        try:
            prompt = (
                f"3D Pixar-style animated scene of Nendi, a friendly 34-year-old Indonesian man "
                f"with neat short black hair, glasses, and modern dark casual jacket, "
                f"presenting and explaining: '{scene_text}'. Clean modern studio background, "
                f"warm cinematic lighting, vertical 9:16 composition, no text."
            )
            res = client.models.generate_images(
                model="imagen-3.0-generate-002",
                prompt=prompt,
                config=types.GenerateImagesConfig(
                    number_of_images=1,
                    aspect_ratio="9:16",
                    output_mime_type="image/jpeg"
                )
            )
            if res.generated_images:
                img_bytes = res.generated_images[0].image.image_bytes
                base_img = Image.open(io.BytesIO(img_bytes)).convert("RGB").resize((full_w, full_h), Image.Resampling.LANCZOS)
        except Exception as e:
            print(f"[Info Scene Artist {idx+1}]: {e}")

    # 2. Fallback studio sinematik + karakter Nendi jika Imagen sedang limit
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

        # Posisi Nendi geser sedikit ke kiri jika ada foto produk di kanan
        cx = (full_w // 2 - 120) if has_product else (full_w // 2)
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

    # 3. Tempelkan Foto Produk Asli ke dalam adegan dengan bingkai showcase elegan
    if has_product:
        prod = Image.open(product_path).convert("RGBA")
        # Variasi posisi/ukuran showcase produk per adegan agar dinamis
        box_size = 330 if idx % 2 == 0 else 360
        prod = ImageOps.contain(prod, (box_size, box_size), Image.Resampling.LANCZOS)

        card_w, card_h = prod.width + 32, prod.height + 32
        px = full_w - card_w - 65 if idx % 2 == 0 else (full_w - card_w) // 2
        py = (full_h // 2) - 180 if idx % 2 == 0 else (full_h // 2) - 240

        canvas = base_img.convert("RGBA")
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.rounded_rectangle([px, py, px + card_w, py + card_h], radius=24, fill=(255, 255, 255, 235), outline=(250, 204, 21, 255), width=5)
        canvas = Image.alpha_composite(canvas, overlay)
        canvas.paste(prod, (px + 16, py + 16), prod)
        base_img = canvas.convert("RGB")

    # Simpan preview adegan ke folder static agar tampil di dashboard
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
        draw.text((183, 75), f"NENDI • SCENE {s_idx+1}/{len(sentences)}", fill=(15, 23, 42), font=font_tag, anchor="mm")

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
<title>Kantor 3D AI - Product & Scene Studio</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 16px; }
  .header { text-align: center; padding: 10px 0 16px; border-bottom: 1px solid #1e293b; }
  .header h1 { margin: 0; font-size: 1.3rem; color: #38bdf8; }
  .header p { margin: 4px 0 0; font-size: 0.8rem; color: #94a3b8; }
  .upload-card { background: #1e293b; border: 1px dashed #38bdf8; border-radius: 12px; padding: 12px; margin: 14px 0; }
  .upload-row { display: flex; align-items: center; gap: 10px; margin-top: 8px; }
  input[type="file"] { font-size: 0.82rem; color: #cbd5e1; flex: 1; }
  .preview-thumb { width: 54px; height: 54px; object-fit: cover; border-radius: 8px; display: none; border: 2px solid #22c55e; }
  .input-box { display: flex; flex-direction: column; gap: 10px; margin: 12px 0; }
  textarea { width: 100%; box-sizing: border-box; background: #1e293b; color: #fff; border: 1px solid #334155; border-radius: 10px; padding: 12px; font-size: 0.92rem; min-height: 70px; }
  button { background: linear-gradient(135deg, #0284c7, #2563eb); color: white; border: none; padding: 13px; border-radius: 10px; font-weight: bold; font-size: 0.95rem; cursor: pointer; }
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
    <h1>🏢 Kantor 3D AI • 6 Karyawan Spesialis</h1>
    <p>Upload Produk • Riset • Naskah • Render Foto Adegan • Video MP4</p>
  </div>

  <div class="upload-card">
    <div style="font-size:0.88rem; font-weight:bold; color:#38bdf8;">📦 Foto Produk TikTok Affiliate (Opsional)</div>
    <div class="upload-row">
      <input type="file" id="prodFile" accept="image/*" onchange="uploadProduct()">
      <img id="prodThumb" class="preview-thumb">
    </div>
    <div id="uploadStatus" style="font-size:0.75rem; color:#94a3b8; margin-top:4px;">Pilih foto produk dari galeri HP agar otomatis masuk ke tiap adegan video.</div>
  </div>

  <div class="input-box">
    <textarea id="topic" placeholder="Tulis review produk atau motivasi Nendi... (Contoh: Review jaket kulit pria anti angin untuk pengendara motor)"></textarea>
    <button id="runBtn" onclick="startAgents()">🚀 Jalankan 6 Karyawan AI & Render Video</button>
  </div>

  <div id="videoBox" class="video-box">
    <h3 style="margin:0 0 10px; color:#4ade80;">🎬 Video Selesai Dirender!</h3>
    <video id="player" controls playsinline></video><br>
    <a class="dl-btn" href="/download-video" download="video_nendi_produk.mp4">⬇️ Download Video MP4 ke HP</a>
  </div>

  <div class="grid">
    <div class="card"><div class="card-header"><span class="agent-name">🔍 1. Researcher</span><span id="status-Researcher" class="badge">Siap</span></div><div id="out-Researcher" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">✍️ 2. Scriptwriter</span><span id="status-Scriptwriter" class="badge">Siap</span></div><div id="out-Scriptwriter" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎬 3. Visual Director</span><span id="status-Visual Director" class="badge">Siap</span></div><div id="out-Visual Director" class="output">Menunggu instruksi...</div></div>
    <div class="card">
      <div class="card-header"><span class="agent-name">🎨 4. Scene Artist (Render Foto Adegan)</span><span id="status-Scene Artist" class="badge">Siap</span></div>
      <div id="out-Scene Artist" class="output">Otomatis merender 4 foto adegan karakter Nendi + produk...</div>
      <div id="sceneGallery" class="scene-gallery"></div>
    </div>
    <div class="card"><div class="card-header"><span class="agent-name">📢 5. Marketing</span><span id="status-Marketing" class="badge">Siap</span></div><div id="out-Marketing" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎥 6. Video Producer (FFmpeg + TTS)</span><span id="status-Video Producer" class="badge">Siap</span></div><div id="out-Video Producer" class="output">Menggabungkan foto adegan + suara TTS menjadi video MP4...</div></div>
  </div>

<script>
  let hasProduct = false;
  async function uploadProduct() {
    const fileInput = document.getElementById('prodFile');
    if (!fileInput.files.length) return;
    const file = fileInput.files[0];
    const formData = new FormData();
    formData.append('file', file);
    document.getElementById('uploadStatus').innerText = '⏳ Mengunggah foto produk...';
    const res = await fetch('/upload-product', { method: 'POST', body: formData });
    if (res.ok) {
      hasProduct = true;
      const thumb = document.getElementById('prodThumb');
      thumb.src = URL.createObjectURL(file);
      thumb.style.display = 'block';
      document.getElementById('uploadStatus').innerText = '✅ Foto produk siap digabungkan ke dalam adegan!';
      document.getElementById('uploadStatus').style.color = '#4ade80';
    }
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
    ws.send(JSON.stringify({ topic, use_product: hasProduct }));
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
    return FileResponse("output_kantor_ai.mp4", media_type="video/mp4", filename="video_nendi_produk.mp4")

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_text()
            payload = json.loads(data)
            topic = payload.get("topic", "Konten motivasi Nendi")
            use_product = payload.get("use_product", False)

            if not client:
                await websocket.send_json({"error": "GEMINI_API_KEY belum diatur di .env"})
                continue

            context = f"Topik utama: {topic}\n"
            script_output = topic

            # 1-3: Researcher, Scriptwriter, Visual Director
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

            # Pecah naskah menjadi 4 kalimat adegan
            clean_text = re.sub(r'[*#>\-_`]', '', script_output)
            sentences = [s.strip() for s in re.split(r'[.\n!?]+', clean_text) if len(s.strip()) > 12][:4]
            if not sentences:
                sentences = [topic]

            # 4: Karyawan Baru -> Scene Artist (Render Foto Adegan per Adegan)
            await websocket.send_json({"agent": "Scene Artist", "status": "working", "message": f"Merender {len(sentences)} foto adegan Nendi {'+ Produk' if use_product else ''}..."})
            loop = asyncio.get_event_loop()
            tasks = [loop.run_in_executor(None, create_scene_image, s, i, 720, 1280, use_product) for i, s in enumerate(sentences)]
            scenes_bg = await asyncio.gather(*tasks)
            scene_urls = [f"/static/scenes/scene_{i+1}.jpg" for i in range(len(sentences))]
            await websocket.send_json({
                "agent": "Scene Artist",
                "status": "done",
                "output": f"Berhasil merender {len(sentences)} foto adegan! Klik gambar di bawah untuk mengunduh satuan.",
                "scenes": scene_urls
            })

            # 5: Marketing
            await websocket.send_json({"agent": "Marketing", "status": "working", "message": "Marketing sedang menyusun caption & hashtag..."})
            res_mkt = client.models.generate_content(
                model="gemini-3.5-flash-lite",
                contents=f"{AGENTS['Marketing']}\n\nKonteks proyek sejauh ini:\n{context}"
            )
            await websocket.send_json({"agent": "Marketing", "status": "done", "output": res_mkt.text or ""})

            # 6: Video Producer (Gabungkan foto adegan + TTS menjadi MP4)
            await websocket.send_json({"agent": "Video Producer", "status": "working", "message": "Menggabungkan semua adegan & suara narasi ke MP4..."})
            await render_video_from_scenes(sentences, scenes_bg, "output_kantor_ai.mp4")
            await websocket.send_json({"agent": "Video Producer", "status": "done", "output": "Video MP4 selesai dirender!"})
            await websocket.send_json({"status": "completed", "video_ready": True})
    except WebSocketDisconnect:
        pass
