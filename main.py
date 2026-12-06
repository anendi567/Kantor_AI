import os, io, json, re, math, asyncio, subprocess, textwrap
from typing import List
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from google import genai
from google.genai import types
import edge_tts
from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageEnhance

load_dotenv()

os.makedirs("static/scenes", exist_ok=True)
os.makedirs("uploads/scenes", exist_ok=True)

app = FastAPI(title="Kantor 3D AI - Riset Tren & Multi-Mode Review")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory="static"), name="static")

API_KEY = os.getenv("GEMINI_API_KEY", "")
client = genai.Client(api_key=API_KEY) if API_KEY else None

AGENTS = {
    "Researcher": (
        "Kamu adalah AI Researcher spesialis tren produk TikTok Affiliate & YouTube Shorts di Kantor 3D AI. "
        "Berikan riset tajam berisi: 1) Potensi tren & target pembeli, 2) Masalah utama audiens yang diselesaikan, "
        "3) Hook terkuat 3 detik pertama, dan 4) Rekomendasi gaya konten (Voice, Gerakan Saja, Dialog Ber-2, atau Unboxing Tangan)."
    ),
    "Scriptwriter": (
        "Kamu adalah AI Scriptwriter profesional untuk konten review produk TikTok Affiliate. "
        "Tulis tepat 4 kalimat pendek yang saling menyambung mulus antar-transisi. "
        "Baris 1: Hook & daya tarik utama. "
        "Baris 2: Detail fisik/bahan/fitur produk. "
        "Baris 3: Manfaat nyata saat dipakai/diperagakan. "
        "Baris 4: Ajakan penutup cek keranjang kuning. "
        "Pisahkan tepat 4 baris baru, tanpa nomor atau tanda kutip."
    ),
    "Visual Director": (
        "Kamu adalah AI Visual Director di Kantor 3D AI. Buat tepat 4 prompt adegan visual bahasa Inggris "
        "yang selaras dan menyambung mulus dengan 4 adegan naskah, masing-masing 1 baris per adegan tanpa nomor atau bullet. "
        "Jaga latar tempat, suasana lingkungan, dan pencahayaan tetap konsisten di semua adegan, "
        "dengan framing kamera proporsional dan mengalir."
    ),
    "Marketing": "Kamu adalah AI Marketing di Kantor 3D AI. Buat judul viral, caption jualan yang mengarahkan ke keranjang kuning, dan hashtag TikTok Affiliate."
}

PROPORTIONAL_CAMERA_GUIDES = [
    "Proportional medium shot at eye level with comfortable headroom, engaging opening hook",
    "Smoothly bridged medium close-up keeping full head and upper torso visible while showcasing product detail",
    "Seamless medium shot with natural movement/gesture demonstrating comfort and real-world use",
    "Confident medium shot with warm smile, inviting viewer to check the yellow shopping basket (keranjang kuning)"
]

UNBOXING_HAND_GUIDES = [
    "Top-down POV overhead shot: clean hands rotating and opening a sleek product mailer box on a consistent textured surface",
    "Top-down POV overhead shot: hands pulling back protective wrapping tissue paper and lifting the main product toward the camera",
    "Top-down POV close-up: hands holding and tilting the product packaging to highlight label details, finish, and texture in natural daylight",
    "Top-down flat-lay POV shot: all unboxed items neatly arranged together on the exact same surface, aesthetic showcase for call to action"
]

def clear_custom_scenes():
    for fname in os.listdir("uploads/scenes"):
        fpath = os.path.join("uploads/scenes", fname)
        if os.path.isfile(fpath):
            os.remove(fpath)

def split_sentences(text: str, topic: str, mode: str) -> list:
    clean_text = re.sub(r'[*#>\-_`"]', '', text)
    raw_lines = [line.strip() for line in clean_text.splitlines() if len(line.strip()) > 6]
    sentences = []
    for line in raw_lines:
        parts = [p.strip() for p in re.split(r'[.!?]+', line) if len(p.strip()) > 6]
        sentences.extend(parts)
    if not sentences:
        sentences = [f"Lagi lihat {topic} yang menarik dipakai"]
    while len(sentences) < 4:
        if len(sentences) == 3:
            sentences.append("Langsung aja cek keranjang kuning di bawah sebelum stoknya habis")
        else:
            sentences.append(sentences[-1])
    sentences = sentences[:4]

    if "keranjang kuning" not in sentences[3].lower():
        sentences[3] = sentences[3].rstrip(".") + ", langsung cek keranjang kuning sekarang"

    if mode == "dialogue_2":
        speakers = ["Orang 1", "Orang 2", "Orang 1", "Orang 2"]
        formatted = []
        for idx, s in enumerate(sentences):
            s_clean = re.sub(r'^(orang\s*1|orang\s*2|host\s*a|host\s*b|budi|sari)\s*:\s*', '', s, flags=re.IGNORECASE).strip()
            formatted.append(f"{speakers[idx]}: {s_clean}")
        return formatted

    if mode == "motion_only":
        motion_labels = [
            "Gerak 1: Angkat & perlihatkan produk dengan ekspresi tertarik",
            "Gerak 2: Pakai / putar perlahan agar detail & jatuhnya terlihat",
            "Gerak 3: Sentuh bagian detail & peragakan kenyamanan pemakaian",
            "Gerak 4: Senyum & arahkan gestur ke keranjang kuning"
        ]
        return [motion_labels[idx] if len(s.split()) > 10 else s for idx, s in enumerate(sentences)]

    if mode == "unboxing_hands":
        return [
            "Unboxing 1: Tangan memutar & membuka tutup boks paket dari atas",
            "Unboxing 2: Tangan menyibak kertas pelindung & mengangkat isi utama",
            "Unboxing 3: Tangan mendekatkan detail kemasan produk ke kamera",
            "Unboxing 4: Tampilan flat-lay rapi semua isi paket & keranjang kuning"
        ]

    return sentences

def build_consistent_background(visual_text: str, topic: str, use_bg: bool, mode: str) -> str:
    clean_vis = re.sub(r'[*#>\-_`]', '', visual_text)
    lines = [re.sub(r'^\d+[\).\s:-]+', '', l).strip() for l in clean_vis.splitlines() if len(l.strip()) > 8]
    combined = f"{topic} {visual_text}".lower()

    if use_bg:
        setting_phrase = "the exact uploaded background/surface with consistent surroundings and lighting"
    elif mode == "unboxing_hands":
        setting_phrase = "a consistent aesthetic patterned fabric/bedsheet or clean studio tabletop viewed from directly above (overhead top-down POV) with soft natural window daylight"
    elif any(k in combined for k in ["jalan", "jalanan", "street", "trotoar", "warung", "ruko", "motor", "indonesia"]):
        setting_phrase = "an authentic Indonesian street sidewalk (trotoar) with local shopfronts/warung, tropical trees, overhead utility lines, and natural daytime sunlight"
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
        f"keeping the exact same environment, background elements, and natural light direction for '{topic}'."
    )

def build_flow_prompts(visual_text: str, sentences: list, topic: str, use_char: bool, use_prod: bool, use_bg: bool, mode: str) -> list:
    clean_vis = re.sub(r'[*#>\-_`]', '', visual_text)
    lines = [re.sub(r'^\d+[\).\s:-]+', '', l).strip() for l in clean_vis.splitlines() if len(l.strip()) > 8]
    bg_lock = build_consistent_background(visual_text, topic, use_bg, mode)

    prompts = []
    for i in range(4):
        base_action = lines[i] if i < len(lines) else f"Action for scene {i+1}: {sentences[i]}"
        cam_guide = UNBOXING_HAND_GUIDES[i] if mode == "unboxing_hands" else PROPORTIONAL_CAMERA_GUIDES[i]
        parts = [base_action, bg_lock, cam_guide]
        if mode == "unboxing_hands":
            parts.append("First-person overhead hand unboxing aesthetic, clean manicured hands only (no face), realistic packaging shadows, smooth POV motion")
        elif mode == "dialogue_2":
            parts.append("Two people (Person 1 and Person 2) in the same consistent scene, conversing naturally while reviewing the product")
        elif mode == "motion_only":
            parts.append("Pure physical movement and try-on/product demonstration without lip-sync speech or spoken text")
        if use_char and mode != "unboxing_hands":
            parts.append("Keep the uploaded character's face, hair, and outfit identical and naturally placed in the environment")
        if use_prod:
            parts.append("Show the uploaded product clearly and naturally integrated with matching lighting and shadows")
        parts.append("Vertical 9:16 framing, balanced composition, smooth visual transition, no text or watermarks")
        prompts.append(". ".join(parts) + ".")
    return prompts

def build_unified_scene_script(scene_num: int, visual_prompt: str, voice_text: str, bg_lock: str, mode: str) -> str:
    label = "CTA Keranjang Kuning" if scene_num == 4 else f"Part {scene_num}"
    if mode == "unboxing_hands":
        return f"Scene {scene_num} ({label}) [Unboxing Gerakan Tangan POV]:\n{bg_lock}\nHand Action & POV Camera: {visual_prompt}\nStep Cue: {voice_text}"
    if mode == "motion_only":
        return f"Scene {scene_num} ({label}) [Gerakan Saja + Latar Konsisten]:\n{bg_lock}\nMovement & Camera: {visual_prompt}\nMotion Cue: {voice_text}"
    if mode == "dialogue_2":
        return f"Scene {scene_num} ({label}) [Dialog Ber-2 + Latar Konsisten]:\n{bg_lock}\nCamera & Visual: {visual_prompt}\nDialogue Line: {voice_text}"
    return f"Scene {scene_num} ({label}) [Review Voice + Latar Konsisten]:\n{bg_lock}\nCamera & Visual: {visual_prompt}\nVoiceover (Indonesian): \"{voice_text}\""

@app.post("/upload-character")
async def upload_character(file: UploadFile = File(...)):
    Image.open(io.BytesIO(await file.read())).convert("RGBA").save("uploads/character.png", "PNG")
    return {"status": "ok", "message": "Foto karakter berhasil diperbarui!"}

@app.post("/upload-product")
async def upload_product(file: UploadFile = File(...)):
    Image.open(io.BytesIO(await file.read())).convert("RGBA").save("uploads/product.png", "PNG")
    return {"status": "ok", "message": "Foto produk berhasil diperbarui!"}

@app.post("/upload-background")
async def upload_background(file: UploadFile = File(...)):
    Image.open(io.BytesIO(await file.read())).convert("RGB").save("uploads/background.jpg", "JPEG", quality=92)
    return {"status": "ok", "message": "Latar belakang / alas unboxing tetap berhasil diperbarui!"}

@app.post("/upload-flow-scenes")
async def upload_flow_scenes(files: List[UploadFile] = File(...)):
    clear_custom_scenes()
    saved = 0
    for idx, f in enumerate(files[:4]):
        Image.open(io.BytesIO(await f.read())).convert("RGB").save(f"uploads/scenes/flow_{idx+1}.jpg", "JPEG", quality=92)
        saved += 1
    return {"status": "ok", "count": saved, "message": f"{saved} foto adegan dari Flow siap dipakai!"}

@app.post("/clear-flow-scenes")
async def clear_flow_scenes():
    clear_custom_scenes()
    return {"status": "ok", "message": "Mode otomatis AI diaktifkan kembali."}

def create_scene_image(scene_prompt: str, idx: int, W: int, H: int, use_char: bool, use_prod: bool, use_bg: bool, mode: str) -> Image.Image:
    full_w, full_h = W + 80, H + 140
    flow_path = f"uploads/scenes/flow_{idx+1}.jpg"
    char_path, prod_path, bg_path = "uploads/character.png", "uploads/product.png", "uploads/background.jpg"
    has_flow = os.path.exists(flow_path)
    has_char = use_char and mode != "unboxing_hands" and os.path.exists(char_path)
    has_prod = use_prod and os.path.exists(prod_path)
    has_bg = use_bg and os.path.exists(bg_path)

    base_img = None
    if has_flow:
        base_img = ImageOps.fit(Image.open(flow_path).convert("RGB"), (full_w, full_h), Image.Resampling.LANCZOS)

    if base_img is None and client:
        try:
            contents = []
            if has_bg: contents.append(Image.open(bg_path).convert("RGB"))
            if has_char: contents.append(Image.open(char_path).convert("RGB"))
            if has_prod: contents.append(Image.open(prod_path).convert("RGB"))
            contents.append(scene_prompt)
            res = client.models.generate_content(model="gemini-2.5-flash-image", contents=contents, config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]))
            if res.candidates:
                for part in res.candidates[0].content.parts:
                    if getattr(part, "inline_data", None) and part.inline_data.data:
                        base_img = ImageOps.fit(Image.open(io.BytesIO(part.inline_data.data)).convert("RGB"), (full_w, full_h), Image.Resampling.LANCZOS)
                        break
        except Exception as e:
            print(f"[Info gemini-2.5-flash-image Scene {idx+1}]: {e}")

        if base_img is None:
            try:
                res_img = client.models.generate_images(model="imagen-3.0-generate-002", prompt=scene_prompt, config=types.GenerateImagesConfig(number_of_images=1, aspect_ratio="9:16", output_mime_type="image/jpeg"))
                if res_img.generated_images:
                    base_img = ImageOps.fit(Image.open(io.BytesIO(res_img.generated_images[0].image.image_bytes)).convert("RGB"), (full_w, full_h), Image.Resampling.LANCZOS)
            except Exception as e2:
                print(f"[Info imagen-3.0 Scene {idx+1}]: {e2}")

    if base_img is None:
        if has_bg:
            base_img = ImageOps.fit(Image.open(bg_path).convert("RGB"), (full_w, full_h), Image.Resampling.LANCZOS)
        elif mode == "unboxing_hands":
            base_img = Image.new("RGB", (full_w, full_h), (226, 223, 218))
            ImageDraw.Draw(base_img).rounded_rectangle([90, 260, full_w - 90, full_h - 320], radius=32, fill=(203, 200, 194), outline=(168, 162, 158), width=5)
        else:
            c1, c2 = (30, 58, 95), (125, 165, 195)
            base_img = Image.new("RGB", (full_w, full_h), c1)
            d = ImageDraw.Draw(base_img)
            for y in range(full_h):
                d.line([(0, y), (full_w, y)], fill=(int(c1[0]+(c2[0]-c1[0])*(y/full_h)), int(c1[1]+(c2[1]-c1[1])*(y/full_h)), int(c1[2]+(c2[2]-c1[2])*(y/full_h))))
            d.rectangle([0, full_h - 420, full_w, full_h - 240], fill=(71, 85, 105))
            d.rectangle([0, full_h - 240, full_w, full_h], fill=(100, 116, 139))

        canvas = base_img.convert("RGBA")
        if has_char:
            c_img = ImageOps.contain(Image.open(char_path).convert("RGBA"), (340, 440), Image.Resampling.LANCZOS)
            canvas.paste(c_img, (36 if has_prod else ((full_w - c_img.width) // 2), (full_h // 2) - 240), c_img)
        if not has_flow and has_prod:
            prod = ImageOps.contain(Image.open(prod_path).convert("RGBA"), (340, 340), Image.Resampling.LANCZOS)
            card_w, card_h = prod.width + 28, prod.height + 28
            px = (full_w - card_w - 36) if has_char else ((full_w - card_w) // 2)
            py = (full_h // 2) - 180
            overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
            ImageDraw.Draw(overlay).rounded_rectangle([px, py, px + card_w, py + card_h], radius=22, fill=(255, 255, 255, 235), outline=(250, 204, 21, 255), width=4)
            canvas = Image.alpha_composite(canvas, overlay)
            canvas.paste(prod, (px + 14, py + 14), prod)
        base_img = canvas.convert("RGB")

    base_img.save(f"static/scenes/scene_{idx+1}.jpg", "JPEG", quality=90)
    return base_img

def ease_in_out_sine(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return -(math.cos(math.pi * x) - 1.0) / 2.0

def smoothstep(x: float) -> float:
    x = max(0.0, min(1.0, x))
    return x * x * (3.0 - 2.0 * x)

def build_continuous_frame(base_img: Image.Image, prog: float, idx: int, W: int, H: int) -> Image.Image:
    eased = ease_in_out_sine(prog)
    patterns = [(1.01, 1.045, -8, 8), (1.045, 1.015, 8, -4), (1.015, 1.05, -4, 8), (1.05, 1.01, 8, 0)]
    z0, z1, px0, px1 = patterns[idx % len(patterns)]
    zoom = z0 + (z1 - z0) * eased
    pan_x = int(px0 + (px1 - px0) * eased)
    crop_w, crop_h = int((W + 80) / zoom), int((H + 140) / zoom)
    max_left = (W + 80) - crop_w
    left = max(0, min(max_left, (max_left // 2) + pan_x))
    top = max(0, ((H + 140) - crop_h) // 2 - 14)
    return base_img.crop((left, top, left + crop_w, top + crop_h)).resize((W, H), Image.Resampling.BICUBIC)

def draw_tiktok_yellow_bag(frame: Image.Image, font_cta, label_text: str = "Cek Keranjang Kuning") -> Image.Image:
    overlay = Image.new("RGBA", frame.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    bx, by, bw, bh = 36, frame.height - 442, 315, 46
    od.rounded_rectangle([bx, by, bx + bw, by + bh], radius=12, fill=(30, 30, 34, 185))
    ix, iy, isz = bx + 7, by + 6, 34
    od.rounded_rectangle([ix, iy, ix + isz, iy + isz], radius=8, fill=(245, 166, 35, 255))
    od.arc([ix + 11, iy + 5, ix + 23, iy + 16], start=180, end=360, fill=(255, 255, 255, 255), width=2)
    od.rounded_rectangle([ix + 7, iy + 12, ix + 27, iy + 29], radius=4, fill=(255, 255, 255, 255))
    od.ellipse([ix + 11, iy + 16, ix + 14, iy + 19], fill=(245, 166, 35, 255))
    od.ellipse([ix + 20, iy + 16, ix + 23, iy + 19], fill=(245, 166, 35, 255))
    od.text((ix + isz + 10, by + bh // 2), label_text, fill=(255, 255, 255, 255), font=font_cta, anchor="lm")
    return Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")

def get_audio_duration(path: str) -> float:
    res = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path])
    return max(1.5, float(res.strip()))

async def render_video_from_scenes(sentences: list, scenes_bg: list, mode: str, out_file: str = "output_kantor_ai.mp4"):
    os.makedirs("temp_audio", exist_ok=True)
    W, H, fps = 720, 1280, 24
    if mode in ("motion_only", "unboxing_hands"):
        per_scene = 3.5
        scene_timings = [(i * per_scene, (i + 1) * per_scene) for i in range(len(sentences))]
        total_dur = len(sentences) * per_scene
        total_frames = int(total_dur * fps)
        audio_inputs, audio_args = [], ["-an"]
    else:
        pause_dur = 0.25
        subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", str(pause_dur), "-q:a", "9", "-acodec", "libmp3lame", "temp_audio/pause.mp3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        scene_timings, concat_lines, cursor = [], [], 0.0
        for i, sentence in enumerate(sentences):
            seg_path = f"temp_audio/seg_{i}.mp3"
            spoken_line = re.sub(r'^(orang\s*1|orang\s*2)\s*:\s*', '', sentence, flags=re.IGNORECASE).strip()
            voice_name = "id-ID-GadisNeural" if (mode == "dialogue_2" and sentence.lower().startswith("orang 2")) else "id-ID-ArdiNeural"
            pitch_val = "+2Hz" if voice_name == "id-ID-GadisNeural" else "+0Hz"
            await edge_tts.Communicate(spoken_line + ".", voice_name, rate="+3%", pitch=pitch_val).save(seg_path)
            seg_dur = get_audio_duration(seg_path)
            concat_lines.append(f"file '{os.path.abspath(seg_path)}'")
            extra = pause_dur if i < len(sentences) - 1 else 0.65
            if i < len(sentences) - 1:
                concat_lines.append(f"file '{os.path.abspath('temp_audio/pause.mp3')}'")
            else:
                subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", str(extra), "-q:a", "9", "-acodec", "libmp3lame", "temp_audio/end_pad.mp3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                concat_lines.append(f"file '{os.path.abspath('temp_audio/end_pad.mp3')}'")
            scene_timings.append((cursor, cursor + seg_dur + extra))
            cursor += seg_dur + extra
        with open("temp_audio/list.txt", "w") as f:
            f.write("\n".join(concat_lines))
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "temp_audio/list.txt", "-c", "copy", "voice.mp3"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        total_dur = max(4.0, cursor)
        total_frames = int(total_dur * fps)
        audio_inputs, audio_args = ["-i", "voice.mp3"], ["-shortest"]

    blend_window, fade_edge = 0.75, 0.55
    font = ImageFont.truetype("Roboto-Bold.ttf", 34) if os.path.exists("Roboto-Bold.ttf") else ImageFont.load_default()
    font_tag = ImageFont.truetype("Roboto-Bold.ttf", 23) if os.path.exists("Roboto-Bold.ttf") else ImageFont.load_default()
    font_cta = ImageFont.truetype("Roboto-Bold.ttf", 21) if os.path.exists("Roboto-Bold.ttf") else ImageFont.load_default()

    proc = subprocess.Popen(["ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-s", f"{W}x{H}", "-pix_fmt", "rgb24", "-r", str(fps), "-i", "-", *audio_inputs, "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", *audio_args, out_file], stdin=subprocess.PIPE)

    for f_idx in range(total_frames):
        t = f_idx / fps
        s_idx = len(scene_timings) - 1
        for idx_check, (st, en) in enumerate(scene_timings):
            if st <= t < en:
                s_idx = idx_check
                break
        scene_start, scene_end = scene_timings[s_idx]
        prog = (t - scene_start) / max(0.5, scene_end - scene_start)
        frame = build_continuous_frame(scenes_bg[s_idx], prog, s_idx, W, H)
        if s_idx > 0 and (t - scene_start) < blend_window:
            frame = Image.blend(build_continuous_frame(scenes_bg[s_idx - 1], 1.0, s_idx - 1, W, H), frame, smoothstep((t - scene_start) / blend_window))
        if t < fade_edge:
            frame = ImageEnhance.Brightness(frame).enhance(smoothstep(t / fade_edge))
        elif (total_dur - t) < fade_edge:
            frame = ImageEnhance.Brightness(frame).enhance(smoothstep((total_dur - t) / fade_edge))
        if s_idx == len(sentences) - 1:
            frame = draw_tiktok_yellow_bag(frame, font_cta, "Cek Keranjang Kuning")

        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(overlay).rounded_rectangle([32, H - 385, W - 32, H - 150], radius=24, fill=(15, 23, 42, 205))
        frame = Image.alpha_composite(frame.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(frame)
        mode_tag = {"voice": "VOICE", "motion_only": "GERAKAN", "dialogue_2": "DIALOG 2", "unboxing_hands": "UNBOXING"}.get(mode, "VOICE")
        draw.rounded_rectangle([36, 52, 410, 98], radius=20, fill=(250, 204, 21))
        draw.text((223, 75), f"SCENE {s_idx+1}/{len(sentences)} • {mode_tag}", fill=(15, 23, 42), font=font_tag, anchor="mm")
        draw.rectangle([36, H - 105, 36 + int((t / total_dur) * (W - 72)), H - 95], fill=(56, 189, 248))
        draw.multiline_text((W // 2, H - 268), textwrap.fill(sentences[s_idx], width=28), fill=(255, 255, 255), font=font, anchor="mm", align="center", spacing=12)
        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    proc.wait()

HTML_DASHBOARD = """
<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Kantor 3D AI - Riset Produk & Multi-Mode Review</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 16px; }
  .header { text-align: center; padding: 10px 0 14px; border-bottom: 1px solid #1e293b; }
  .header h1 { margin: 0; font-size: 1.3rem; color: #38bdf8; }
  .header p { margin: 4px 0 0; font-size: 0.8rem; color: #94a3b8; }
  .mode-box { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 12px; margin: 12px 0; }
  .mode-label { font-size: 0.85rem; font-weight: bold; color: #facc15; margin-bottom: 8px; display: block; }
  select.mode-select { width: 100%; background: #0f172a; color: #fff; border: 1px solid #475569; border-radius: 9px; padding: 10px; font-size: 0.88rem; }
  .mode-hint { font-size: 0.74rem; color: #94a3b8; margin-top: 6px; }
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
  .input-box { display: flex; flex-direction: column; gap: 9px; margin: 12px 0; }
  textarea { width: 100%; box-sizing: border-box; background: #1e293b; color: #fff; border: 1px solid #334155; border-radius: 10px; padding: 12px; font-size: 0.9rem; min-height: 70px; }
  .btn-row { display: grid; grid-template-columns: 1fr; gap: 8px; }
  button.research-btn { background: linear-gradient(135deg, #0d9488, #059669); color: white; border: none; padding: 12px; border-radius: 10px; font-weight: bold; font-size: 0.9rem; cursor: pointer; }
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
  .output { font-size: 0.85rem; line-height: 1.45; white-space: pre-wrap; color: #e2e8f0; max-height: 240px; overflow-y: auto; }
</style>
</head>
<body>
  <div class="header">
    <h1>🏢 Kantor 3D AI Studio</h1>
    <p>Riset Produk Tren • Voice • Gerakan • Dialog Ber-2 • Unboxing Tangan</p>
  </div>
  <div class="mode-box">
    <label for="reviewMode" class="mode-label">🎭 Pilih Gaya Review Konten</label>
    <select id="reviewMode" class="mode-select" onchange="updateModeHint()">
      <option value="voice">🎙️ Review dengan Voice (Narasi menyambung + TTS + Keranjang Kuning)</option>
      <option value="motion_only">🕺 Review Gerakan Saja (Fokus gerak/try-on tanpa suara TTS)</option>
      <option value="dialogue_2">👥 Review Dialog Ber-2 (Obrolan 2 orang + 2 suara TTS + Keranjang Kuning)</option>
      <option value="unboxing_hands">📦 Unboxing Gerakan Tangan (POV dari atas buka paket + flat-lay tanpa TTS)</option>
    </select>
    <div id="modeHint" class="mode-hint">Narasi 4 adegan menyambung mulus dengan suara TTS dan diakhiri ajakan cek keranjang kuning.</div>
  </div>
  <div class="asset-grid">
    <div class="upload-card"><div class="upload-title">🧑 1. Foto Karakter (Bisa Diganti Tiap Ganti Produk)</div><div class="upload-row"><input type="file" id="charFile" accept="image/*" onchange="uploadAsset('char')"><img id="charThumb" class="preview-thumb"></div><div id="charStatus" class="status-txt">Kosongkan jika memakai mode Unboxing Tangan atau karakter bawaan.</div></div>
    <div class="upload-card"><div class="upload-title">📦 2. Foto Produk (Opsional)</div><div class="upload-row"><input type="file" id="prodFile" accept="image/*" onchange="uploadAsset('prod')"><img id="prodThumb" class="preview-thumb"></div><div id="prodStatus" class="status-txt">Pilih foto produk dari galeri HP untuk ditampilkan di adegan.</div></div>
    <div class="upload-card"><div class="upload-title">🛣️ 3. Latar / Alas Unboxing Tetap (Opsional)</div><div class="upload-row"><input type="file" id="bgFile" accept="image/*" onchange="uploadAsset('bg')"><img id="bgThumb" class="preview-thumb"></div><div id="bgStatus" class="status-txt">Unggah 1 foto latar (jalan/ruangan) atau alas meja/kain untuk unboxing agar konsisten.</div></div>
    <div class="upload-card flow-card"><div class="upload-title">✨ 4. Upload Foto Adegan dari Google Flow (Opsional)</div><div class="upload-row"><input type="file" id="flowFiles" accept="image/*" multiple onchange="uploadFlowScenes()"></div><div id="flowStatus" class="status-txt">Pilih hingga 4 gambar hasil Google Flow, atau biarkan kosong agar otomatis.</div><button type="button" class="mini-btn" onclick="clearFlow()">♻️ Pakai Mode Otomatis</button></div>
  </div>
  <div class="input-box">
    <textarea id="topic" placeholder="Tulis kategori produk untuk diriset (mis. fashion pria / skincare) atau nama produk yang ingin direview..."></textarea>
    <div class="btn-row">
      <button id="resBtn" class="research-btn" onclick="startResearchOnly()">🔍 Riset Produk Tren Dulu (Karyawan 1 Saja)</button>
      <button id="runBtn" class="main-btn" onclick="startAgents()">🚀 Jalankan 6 Karyawan AI & Render Video</button>
    </div>
  </div>
  <div id="videoBox" class="video-box">
    <h3 style="margin:0 0 10px; color:#4ade80;">🎬 Video Review Selesai Dirender!</h3>
    <video id="player" controls playsinline></video><br>
    <a class="dl-btn" href="/download-video" download="video_kantor_3d_ai.mp4">⬇️ Download Video MP4 ke HP</a>
  </div>
  <div class="grid">
    <div class="card"><div class="card-header"><span class="agent-name">🔍 1. Researcher (Riset Produk Tren)</span><span id="status-Researcher" class="badge">Siap</span></div><div id="out-Researcher" class="output">Klik "Riset Produk Tren Dulu" untuk mencari ide produk & angle konten sebelum produksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">✍️ 2. Scriptwriter</span><span id="status-Scriptwriter" class="badge">Siap</span></div><div id="out-Scriptwriter" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎬 3. Visual Director</span><span id="status-Visual Director" class="badge">Siap</span></div><div id="out-Visual Director" class="output">Menunggu instruksi...</div><div id="sceneCopyList" class="scene-pack-list"></div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎨 4. Scene Artist</span><span id="status-Scene Artist" class="badge">Siap</span></div><div id="out-Scene Artist" class="output">Menyiapkan 4 foto adegan...</div><div id="sceneGallery" class="scene-gallery"></div></div>
    <div class="card"><div class="card-header"><span class="agent-name">📢 5. Marketing</span><span id="status-Marketing" class="badge">Siap</span></div><div id="out-Marketing" class="output">Menunggu instruksi...</div></div>
    <div class="card"><div class="card-header"><span class="agent-name">🎥 6. Video Producer</span><span id="status-Video Producer" class="badge">Siap</span></div><div id="out-Video Producer" class="output">Merakit video sesuai gaya review yang dipilih...</div></div>
  </div>
<script>
  let hasChar = false, hasProd = false, hasBg = false, scenePacksCache = [];
  function updateModeHint() {
    const mode = document.getElementById('reviewMode').value, hint = document.getElementById('modeHint');
    if (mode === 'unboxing_hands') hint.innerText = 'POV tangan dari atas membuka boks paket, mengeluarkan isi produk, detail kemasan, lalu flat-lay estetik (tanpa suara TTS).';
    else if (mode === 'motion_only') hint.innerText = 'Fokus pada peragaan gerak/try-on & prompt gerakan tanpa suara TTS.';
    else if (mode === 'dialogue_2') hint.innerText = 'Naskah & suara bergantian antara Orang 1 dan Orang 2 hingga ajakan keranjang kuning.';
    else hint.innerText = 'Narasi 4 adegan menyambung mulus dengan suara TTS dan diakhiri ajakan cek keranjang kuning.';
  }
  function copyText(txt, btnEl) {
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(txt).catch(() => fallbackCopy(txt));
    else fallbackCopy(txt);
    const old = btnEl.innerText; btnEl.innerText = '✅ Tersalin!';
    setTimeout(() => { btnEl.innerText = old; }, 1400);
  }
  function fallbackCopy(txt) {
    const ta = document.createElement('textarea'); ta.value = txt; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); document.body.removeChild(ta);
  }
  function copySceneByIndex(idx, kind, btnEl) {
    const item = scenePacksCache[idx]; if (!item) return;
    let val = item.unified_script;
    if (kind === 'visual') val = item.visual_prompt; else if (kind === 'voice') val = item.voice_text;
    copyText(val, btnEl);
  }
  function renderSceneCopyCards(packs) {
    scenePacksCache = packs || [];
    document.getElementById('sceneCopyList').innerHTML = scenePacksCache.map((p, i) => `
      <div class="scene-pack">
        <div class="scene-pack-head">Adegan ${i + 1}${i === 3 ? ' — Penutup & CTA Keranjang Kuning' : ''}</div>
        <div class="sub-label">Paket Adegan Menyatu:</div>
        <div class="copy-box">${p.unified_script}</div>
        <div class="copy-actions">
          <button type="button" class="copy-btn" onclick="copySceneByIndex(${i}, 'unified', this)">🔗 Salin Paket ${i + 1}</button>
          <button type="button" class="copy-btn visual" onclick="copySceneByIndex(${i}, 'visual', this)">📋 Visual Saja</button>
          <button type="button" class="copy-btn voice" onclick="copySceneByIndex(${i}, 'voice', this)">📝 Teks/Gerak Saja</button>
        </div>
      </div>
    `).join('');
  }
  async function uploadAsset(type) {
    const map = { char: { input: 'charFile', thumb: 'charThumb', status: 'charStatus', url: '/upload-character', ok: '✅ Foto karakter aktif!' }, prod: { input: 'prodFile', thumb: 'prodThumb', status: 'prodStatus', url: '/upload-product', ok: '✅ Foto produk aktif!' }, bg: { input: 'bgFile', thumb: 'bgThumb', status: 'bgStatus', url: '/upload-background', ok: '✅ Latar / alas tetap aktif!' } };
    const cfg = map[type], input = document.getElementById(cfg.input); if (!input.files.length) return;
    const file = input.files[0], fd = new FormData(); fd.append('file', file);
    const statusEl = document.getElementById(cfg.status); statusEl.innerText = '⏳ Mengunggah...';
    const res = await fetch(cfg.url, { method: 'POST', body: fd });
    if (res.ok) {
      if (type === 'char') hasChar = true; else if (type === 'prod') hasProd = true; else if (type === 'bg') hasBg = true;
      const thumb = document.getElementById(cfg.thumb); thumb.src = URL.createObjectURL(file); thumb.style.display = 'block';
      statusEl.innerText = cfg.ok; statusEl.style.color = '#4ade80';
    }
  }
  async function uploadFlowScenes() {
    const input = document.getElementById('flowFiles'); if (!input.files.length) return;
    const fd = new FormData(); for (let i = 0; i < Math.min(input.files.length, 4); i++) fd.append('files', input.files[i]);
    const statusEl = document.getElementById('flowStatus'); statusEl.innerText = '⏳ Mengunggah gambar dari Google Flow...';
    const res = await fetch('/upload-flow-scenes', { method: 'POST', body: fd }); const data = await res.json();
    if (res.ok) { statusEl.innerText = '✅ ' + data.message; statusEl.style.color = '#c084fc'; }
  }
  async function clearFlow() {
    document.getElementById('flowFiles').value = '';
    const res = await fetch('/clear-flow-scenes', { method: 'POST' }); const data = await res.json();
    const statusEl = document.getElementById('flowStatus'); statusEl.innerText = '♻️ ' + data.message; statusEl.style.color = '#94a3b8';
  }
  const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
  let ws;
  function setButtonsDisabled(flag) { document.getElementById('runBtn').disabled = flag; document.getElementById('resBtn').disabled = flag; }
  function connect() {
    ws = new WebSocket(`${proto}//${location.host}/ws`);
    ws.onmessage = (e) => {
      const data = JSON.parse(e.data);
      if (data.agent) {
        const badge = document.getElementById('status-' + data.agent), out = document.getElementById('out-' + data.agent);
        if (data.status === 'working') { badge.className = 'badge working'; badge.innerText = 'Bekerja...'; out.innerText = data.message; }
        else if (data.status === 'done') { badge.className = 'badge done'; badge.innerText = 'Selesai'; out.innerText = data.output; }
      }
      if (data.scene_packs) renderSceneCopyCards(data.scene_packs);
      if (data.scenes) document.getElementById('sceneGallery').innerHTML = data.scenes.map((url, i) => `<div class="scene-item"><img src="${url}?t=${Date.now()}"><a href="${url}" download="adegan_${i+1}.jpg">⬇️ Adegan ${i+1}</a></div>`).join('');
      if (data.video_ready) { document.getElementById('videoBox').style.display = 'block'; document.getElementById('player').src = '/download-video?t=' + Date.now(); }
      if (data.status === 'research_done' || data.status === 'completed' || data.error) {
        setButtonsDisabled(false);
        document.getElementById('resBtn').innerText = '🔍 Riset Produk Tren Dulu (Karyawan 1 Saja)';
        document.getElementById('runBtn').innerText = '🚀 Jalankan 6 Karyawan AI & Render Video';
        if (data.error) alert(data.error);
      }
    };
    ws.onclose = () => setTimeout(connect, 2000);
  }
  connect();
  function startResearchOnly() {
    const topic = document.getElementById('topic').value.trim() || 'Produk affiliate yang sedang tren dan laris di TikTok & Shorts saat ini';
    setButtonsDisabled(true); document.getElementById('resBtn').innerText = '⏳ Researcher Sedang Meriset Tren...';
    document.getElementById('status-Researcher').className = 'badge working'; document.getElementById('status-Researcher').innerText = 'Meriset...';
    document.getElementById('out-Researcher').innerText = 'Menganalisis produk potensial & tren konten...';
    ws.send(JSON.stringify({ action: 'research_only', topic }));
  }
  function startAgents() {
    const topic = document.getElementById('topic').value.trim(), mode = document.getElementById('reviewMode').value;
    if (!topic) return alert('Isi topik atau deskripsi produk terlebih dahulu!');
    document.getElementById('videoBox').style.display = 'none'; document.getElementById('sceneGallery').innerHTML = ''; document.getElementById('sceneCopyList').innerHTML = '';
    setButtonsDisabled(true); document.getElementById('runBtn').innerText = '⏳ 6 Karyawan AI Sedang Bekerja...';
    ['Researcher','Scriptwriter','Visual Director','Scene Artist','Marketing','Video Producer'].forEach(a => {
      document.getElementById('status-' + a).className = 'badge'; document.getElementById('status-' + a).innerText = 'Antre';
      document.getElementById('out-' + a).innerText = 'Menunggu giliran...';
    });
    ws.send(JSON.stringify({ action: 'full_run', topic, mode, use_char: hasChar, use_prod: hasProd, use_bg: hasBg }));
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
            payload = json.loads(await websocket.receive_text())
            action = payload.get("action", "full_run")
            topic = payload.get("topic", "Konten review produk")
            mode = payload.get("mode", "voice")
            use_char = payload.get("use_char", False)
            use_prod = payload.get("use_prod", False)
            use_bg = payload.get("use_bg", False)
            if not client:
                await websocket.send_json({"error": "GEMINI_API_KEY belum diatur di .env"})
                continue

            if action == "research_only":
                await websocket.send_json({"agent": "Researcher", "status": "working", "message": "Researcher sedang meriset tren produk & peluang konten..."})
                prompt_riset = f"{AGENTS['Researcher']}\n\nPermintaan riset: {topic}\nBerikan 3-5 rekomendasi ide produk spesifik yang sedang diminati, alasan kenapa mudah viral untuk affiliate, ide hook 3 detik pertama, dan rekomendasi mode video (Voice / Gerakan Saja / Dialog Ber-2 / Unboxing Gerakan Tangan)."
                res = client.models.generate_content(model="gemini-3.5-flash-lite", contents=prompt_riset)
                await websocket.send_json({"agent": "Researcher", "status": "done", "output": res.text or ""})
                await websocket.send_json({"status": "research_done"})
                continue

            mode_instruction = (
                "Mode aktif: UNBOXING GERAKAN TANGAN (POV TOP-DOWN). Fokus pada adegan tangan dari atas membuka paket, menyibak kertas pelindung, memperlihatkan detail kemasan produk, dan flat-lay estetik semua isi paket."
                if mode == "unboxing_hands" else
                "Mode aktif: REVIEW GERAKAN SAJA. Fokus pada instruksi gerakan tubuh, peragaan/try-on produk, dan ekspresi visual."
                if mode == "motion_only" else
                "Mode aktif: REVIEW DIALOG BER-2. Buat naskah percakapan 4 baris bergantian antara 'Orang 1:' dan 'Orang 2:' hingga ajakan keranjang kuning di baris ke-4."
                if mode == "dialogue_2" else
                "Mode aktif: REVIEW DENGAN VOICE. Buat 4 kalimat narasi voiceover menyambung mulus hingga ajakan cek keranjang kuning di kalimat ke-4."
            )

            context = f"Topik / Produk yang direview: {topic}\n{mode_instruction}\n"
            script_output, visual_output = topic, ""

            for agent_name in ["Researcher", "Scriptwriter", "Visual Director"]:
                await websocket.send_json({"agent": agent_name, "status": "working", "message": f"{agent_name} sedang bekerja..."})
                res = client.models.generate_content(model="gemini-3.5-flash-lite", contents=f"{AGENTS[agent_name]}\n\n{mode_instruction}\n\nKonteks proyek sejauh ini:\n{context}")
                result_text = res.text or ""
                if agent_name == "Scriptwriter": script_output = result_text
                elif agent_name == "Visual Director": visual_output = result_text
                context += f"\n--- Hasil {agent_name} ---\n{result_text}\n"
                await websocket.send_json({"agent": agent_name, "status": "done", "output": result_text})

            sentences = split_sentences(script_output, topic, mode)
            bg_lock = build_consistent_background(visual_output, topic, use_bg, mode)
            flow_prompts = build_flow_prompts(visual_output, sentences, topic, use_char, use_prod, use_bg, mode)
            scene_packs = [{"scene": i + 1, "visual_prompt": flow_prompts[i], "voice_text": sentences[i], "unified_script": build_unified_scene_script(i + 1, flow_prompts[i], sentences[i], bg_lock, mode)} for i in range(len(sentences))]
            await websocket.send_json({"agent": "Visual Director", "status": "done", "output": visual_output, "scene_packs": scene_packs})

            await websocket.send_json({"agent": "Scene Artist", "status": "working", "message": f"Menyiapkan {len(sentences)} foto adegan..."})
            loop = asyncio.get_event_loop()
            scenes_bg = await asyncio.gather(*[loop.run_in_executor(None, create_scene_image, flow_prompts[i], i, 720, 1280, use_char, use_prod, use_bg, mode) for i in range(len(sentences))])
            await websocket.send_json({"agent": "Scene Artist", "status": "done", "output": f"{len(sentences)} foto adegan siap!", "scenes": [f"/static/scenes/scene_{i+1}.jpg" for i in range(len(sentences))]})

            await websocket.send_json({"agent": "Marketing", "status": "working", "message": "Marketing sedang menyusun caption & hashtag..."})
            res_mkt = client.models.generate_content(model="gemini-3.5-flash-lite", contents=f"{AGENTS['Marketing']}\n\nKonteks proyek sejauh ini:\n{context}")
            await websocket.send_json({"agent": "Marketing", "status": "done", "output": res_mkt.text or ""})

            await websocket.send_json({"agent": "Video Producer", "status": "working", "message": f"Merender video mode '{mode}'..."})
            await render_video_from_scenes(sentences, scenes_bg, mode, "output_kantor_ai.mp4")
            await websocket.send_json({"agent": "Video Producer", "status": "done", "output": "Video MP4 selesai dirender!"})
            await websocket.send_json({"status": "completed", "video_ready": True})
    except WebSocketDisconnect:
        pass
