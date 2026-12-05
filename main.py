import os, json, re, asyncio, subprocess, textwrap
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from google import genai
import edge_tts
from PIL import Image, ImageDraw, ImageFont

load_dotenv()

app = FastAPI(title="Kantor 3D AI Studio")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

API_KEY = os.getenv("GEMINI_API_KEY", "")
client = genai.Client(api_key=API_KEY) if API_KEY else None

AGENTS = {
    "Researcher": "Kamu adalah AI Researcher di Kantor 3D AI. Buat riset singkat dan hook viral untuk topik ini.",
    "Scriptwriter": "Kamu adalah AI Scriptwriter di Kantor 3D AI. Tulis naskah voiceover pendek (4-5 kalimat pendek) untuk karakter Nendi tanpa emoji atau simbol aneh agar siap dibacakan TTS.",
    "Visual Director": "Kamu adalah AI Visual Director di Kantor 3D AI. Buat 4 prompt visual adegan yang menarik.",
    "Marketing": "Kamu adalah AI Marketing di Kantor 3D AI. Buat judul viral, caption, dan hashtag TikTok Affiliate / YouTube Shorts."
}

async def render_auto_video(topic: str, script_text: str, out_file: str = "output_kantor_ai.mp4"):
    # Ekstrak kalimat bersih untuk voiceover & subtitle
    clean_text = re.sub(r'[*#>\-_`]', '', script_text)
    sentences = [s.strip() for s in re.split(r'[.\n!?]+', clean_text) if len(s.strip()) > 12][:6]
    if not sentences:
        sentences = [topic]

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
    font = ImageFont.truetype("Roboto-Bold.ttf", 40) if os.path.exists("Roboto-Bold.ttf") else ImageFont.load_default()
    font_tag = ImageFont.truetype("Roboto-Bold.ttf", 26) if os.path.exists("Roboto-Bold.ttf") else ImageFont.load_default()

    # Buat 4 background gradasi sinematik dinamis
    palettes = [((15, 23, 42), (30, 58, 138)), ((24, 24, 27), (120, 53, 15)), ((17, 24, 39), (6, 78, 59)), ((30, 27, 75), (131, 24, 67))]
    scenes_bg = []
    for idx in range(len(sentences)):
        c1, c2 = palettes[idx % len(palettes)]
        bg = Image.new("RGB", (W, H), c1)
        draw_bg = ImageDraw.Draw(bg)
        for y in range(H):
            r = int(c1[0] + (c2[0] - c1[0]) * (y / H))
            g = int(c1[1] + (c2[1] - c1[1]) * (y / H))
            b = int(c1[2] + (c2[2] - c1[2]) * (y / H))
            draw_bg.line([(0, y), (W, y)], fill=(r, g, b))
        scenes_bg.append(bg)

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

        frame = scenes_bg[s_idx].copy()
        draw = ImageDraw.Draw(frame)

        # Header badge & progress bar
        draw.rounded_rectangle([40, 60, 290, 108], radius=20, fill=(255, 255, 255))
        draw.text((165, 84), f"SCENE {s_idx+1}/{len(sentences)}", fill=(15, 23, 42), font=font_tag, anchor="mm")
        bar_w = int((t / total_dur) * (W - 80))
        draw.rectangle([40, H - 110, 40 + bar_w, H - 100], fill=(250, 204, 21))

        # Animasi teks subtitle muncul halus
        wrapped = textwrap.fill(sentences[s_idx], width=24)
        offset_y = int((1.0 - min(1.0, prog * 5)) * 30)
        draw.multiline_text((W // 2, (H // 2) + offset_y), wrapped, fill=(255, 255, 255), font=font, anchor="mm", align="center", spacing=16)

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    proc.wait()

HTML_DASHBOARD = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Kantor 3D AI - Auto Video Studio</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 16px; }
  .header { text-align: center; padding: 10px 0 18px; border-bottom: 1px solid #1e293b; }
  .header h1 { margin: 0; font-size: 1.35rem; color: #38bdf8; }
  .header p { margin: 4px 0 0; font-size: 0.82rem; color: #94a3b8; }
  .input-box { display: flex; flex-direction: column; gap: 10px; margin: 14px 0; }
  textarea { width: 100%; box-sizing: border-box; background: #1e293b; color: #fff; border: 1px solid #334155; border-radius: 10px; padding: 12px; font-size: 0.92rem; min-height: 70px; }
  button { background: linear-gradient(135deg, #0284c7, #2563eb); color: white; border: none; padding: 13px; border-radius: 10px; font-weight: bold; font-size: 0.95rem; cursor: pointer; }
  button:disabled { opacity: 0.5; }
  .video-box { display: none; background: #1e293b; border: 2px solid #22c55e; border-radius: 12px; padding: 14px; margin: 14px 0; text-align: center; }
  video { width: 100%; max-height: 380px; border-radius: 8px; background: #000; }
  .dl-btn { display: inline-block; margin-top: 10px; background: #16a34a; color: #fff; text-decoration: none; padding: 11px 18px; border-radius: 8px; font-weight: bold; font-size: 0.9rem; }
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
    <p>Riset • Naskah • Visual • Marketing • Render Video MP4 Otomatis</p>
  </div>
  <div class="input-box">
    <textarea id="topic" placeholder="Tulis topik video atau produk TikTok Affiliate..."></textarea>
    <button id="runBtn" onclick="startAgents()">🚀 Buat Naskah & Render Video Otomatis</button>
  </div>
  <div id="videoBox" class="video-box">
    <h3 style="margin:0 0 10px; color:#4ade80;">🎬 Video Selesai Dirender!</h3>
    <video id="player" controls playsinline></video><br>
    <a class="dl-btn" href="/download-video" download="video_kantor_ai.mp4">⬇️ Download Video MP4 ke HP</a>
  </div>
  <div class="grid">
    <div class="card"><div class="card-header"><span class="agent-name">🔍 Researcher</span><span id="status-Researcher" class="badge">Siap</span></div><div id="out-Researcher" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">✍️ Scriptwriter</span><span id="status-Scriptwriter" class="badge">Siap</span></div><div id="out-Scriptwriter" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎬 Visual Director</span><span id="status-Visual Director" class="badge">Siap</span></div><div id="out-Visual Director" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">📢 Marketing</span><span id="status-Marketing" class="badge">Siap</span></div><div id="out-Marketing" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎥 Video Producer (FFmpeg + TTS)</span><span id="status-Video Producer" class="badge">Siap</span></div><div id="out-Video Producer" class="output">Otomatis merender video MP4 setelah naskah selesai...</div></div>
  </div>
<script>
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
      if (data.video_ready) {
        const box = document.getElementById('videoBox');
        const player = document.getElementById('player');
        box.style.display = 'block';
        player.src = '/download-video?t=' + Date.now();
      }
      if (data.status === 'completed' || data.error) {
        document.getElementById('runBtn').disabled = false;
        document.getElementById('runBtn').innerText = '🚀 Buat Naskah & Render Video Otomatis';
        if (data.error) alert(data.error);
      }
    };
    ws.onclose = () => setTimeout(connect, 2000);
  }
  connect();

  function startAgents() {
    const topic = document.getElementById('topic').value.trim();
    if (!topic) return alert('Isi topik terlebih dahulu!');
    document.getElementById('videoBox').style.display = 'none';
    document.getElementById('runBtn').disabled = true;
    document.getElementById('runBtn').innerText = '⏳ Memproses Naskah & Video...';
    ['Researcher','Scriptwriter','Visual Director','Marketing','Video Producer'].forEach(a => {
      document.getElementById('status-' + a).className = 'badge';
      document.getElementById('status-' + a).innerText = 'Antre';
      document.getElementById('out-' + a).innerText = 'Menunggu giliran...';
    });
    ws.send(JSON.stringify({ topic }));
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
    return FileResponse("output_kantor_ai.mp4", media_type="video/mp4", filename="video_kantor_ai.mp4")

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    try:
        while True:
            data = await websocket.receive_text()
            payload = json.loads(data)
            topic = payload.get("topic", "Konten motivasi Nendi")

            if not client:
                await websocket.send_json({"error": "GEMINI_API_KEY belum diatur di .env"})
                continue

            context = f"Topik utama: {topic}\n"
            script_output = topic

            for agent_name, role_prompt in AGENTS.items():
                await websocket.send_json({"agent": agent_name, "status": "working", "message": f"{agent_name} sedang bekerja..."})
                response = client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=f"{role_prompt}\n\nKonteks proyek sejauh ini:\n{context}"
                )
                result_text = response.text or ""
                if agent_name == "Scriptwriter":
                    script_output = result_text
                context += f"\n--- Hasil {agent_name} ---\n{result_text}\n"
                await websocket.send_json({"agent": agent_name, "status": "done", "output": result_text})

            # Agen ke-5: Render Video MP4 otomatis di Cloud Shell
            await websocket.send_json({"agent": "Video Producer", "status": "working", "message": "Merender suara TTS & video MP4 di server cloud..."})
            await render_auto_video(topic, script_output, "output_kantor_ai.mp4")
            await websocket.send_json({"agent": "Video Producer", "status": "done", "output": "Video MP4 selesai dirender! Putar atau unduh di kotak atas."})
            await websocket.send_json({"status": "completed", "video_ready": True})
    except WebSocketDisconnect:
        pass
