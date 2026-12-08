#!/usr/bin/env python3
"""
Bot de Telegram -> Conrad (opencode serve en el Medion).

Requisitos: Python 3 (sin librerías externas).
Variables de entorno:
  TELEGRAM_BOT_TOKEN  (obligatoria)
  OPENCODE_URL        (por defecto http://127.0.0.1:4096)
  OPENCODE_AGENT      (opcional, p.ej. "conrad")
  OPENCODE_MODEL      (opcional, formato provider/model, p.ej. "google/gemini-2.0-flash")
  ALLOWED_CHAT_IDS    (opcional, lista separada por comas; si se pone, solo responde a esos chats)
  GROQ_API_KEY        (opcional, para transcribir notas de voz con Whisper en Groq)
  GROQ_WHISPER_MODEL  (opcional, por defecto whisper-large-v3-turbo)

Uso:
  export TELEGRAM_BOT_TOKEN="123:ABC..."
  python3 telegram_bot_medion.py
"""
from __future__ import annotations
import json, os, time, urllib.request, urllib.parse, urllib.error, traceback, uuid
from typing import Any

BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
OPENCODE_URL = os.environ.get("OPENCODE_URL", "http://127.0.0.1:4096").rstrip("/")
AGENT = os.environ.get("OPENCODE_AGENT", "").strip() or None
MODEL = os.environ.get("OPENCODE_MODEL", "").strip() or None
ALLOWED = {x.strip() for x in os.environ.get("ALLOWED_CHAT_IDS", "").split(",") if x.strip()}
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_WHISPER_MODEL = os.environ.get("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo").strip()

TG_API = f"https://api.telegram.org/bot{BOT_TOKEN}"
TG_FILE_API = f"https://api.telegram.org/file/bot{BOT_TOKEN}"
STATE_PATH = os.path.expanduser("~/.local/share/conrad-telegram/state.json")
POLL_TIMEOUT = 30

def log(msg: str):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)

def load_state() -> dict:
    try:
        with open(STATE_PATH) as f:
            return json.load(f)
    except Exception:
        return {"offset": 0, "sessions": {}}

def save_state(state: dict):
    os.makedirs(os.path.dirname(STATE_PATH), exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_PATH)

def http_json(method: str, url: str, payload: dict | None = None, timeout: int = 60, headers: dict | None = None) -> Any:
    data = None
    hdrs = dict(headers or {})
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        if not raw:
            return None
        return json.loads(raw.decode("utf-8"))

def tg_call(method: str, payload: dict) -> dict:
    return http_json("POST", f"{TG_API}/{method}", payload, timeout=POLL_TIMEOUT + 20)

def tg_send(chat_id: int, text: str):
    text = text or "(respuesta vacía)"
    for i in range(0, len(text), 4000):
        chunk = text[i:i+4000]
        tg_call("sendMessage", {"chat_id": chat_id, "text": chunk})

def tg_typing(chat_id: int):
    try:
        tg_call("sendChatAction", {"chat_id": chat_id, "action": "typing"})
    except Exception:
        pass

def tg_download_file(file_id: str) -> tuple[bytes, str]:
    info = tg_call("getFile", {"file_id": file_id})
    result = (info or {}).get("result", {})
    file_path = result.get("file_path")
    if not file_path:
        raise RuntimeError("Telegram no devolvió file_path")
    url = f"{TG_FILE_API}/{file_path}"
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    name = os.path.basename(file_path) or "audio.ogg"
    return data, name

def multipart_encode(fields: dict[str, str], files: dict[str, tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = "----ConradBoundary" + uuid.uuid4().hex
    body = bytearray()
    for name, value in fields.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += str(value).encode("utf-8")
        body += b"\r\n"
    for name, (filename, content, content_type) in files.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode()
        body += f"Content-Type: {content_type}\r\n\r\n".encode()
        body += content
        body += b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return bytes(body), boundary

def transcribe_audio(audio_bytes: bytes, filename: str) -> str:
    if not GROQ_API_KEY:
        raise RuntimeError("Falta GROQ_API_KEY en ~/.config/conrad-telegram.env")
    # guess content type
    lower = filename.lower()
    if lower.endswith(".ogg") or lower.endswith(".oga"):
        ctype = "audio/ogg"
    elif lower.endswith(".mp3"):
        ctype = "audio/mpeg"
    elif lower.endswith(".wav"):
        ctype = "audio/wav"
    elif lower.endswith(".m4a"):
        ctype = "audio/mp4"
    elif lower.endswith(".webm"):
        ctype = "audio/webm"
    else:
        ctype = "application/octet-stream"
    fields = {
        "model": GROQ_WHISPER_MODEL,
        "language": "es",
        "response_format": "json",
        "temperature": "0",
    }
    files = {"file": (filename, audio_bytes, ctype)}
    body, boundary = multipart_encode(fields, files)
    req = urllib.request.Request(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        data=body,
        headers={
            "Authorization": f"Bearer {GROQ_API_KEY}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "User-Agent": "ConradTelegramBot/1.0 (+https://opencode.ai)",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "ignore")[:500]
        except Exception:
            pass
        raise RuntimeError(f"Groq HTTP {e.code}: {detail}") from e
    text = (data.get("text") or "").strip()
    if not text:
        raise RuntimeError("Groq no devolvió texto transcrito")
    return text

def ensure_session(state: dict, chat_id: int) -> str:
    key = str(chat_id)
    sid = state.get("sessions", {}).get(key)
    if sid:
        return sid
    payload = {"title": f"Telegram {chat_id}"}
    s = http_json("POST", f"{OPENCODE_URL}/session", payload, timeout=30)
    sid = s["id"]
    state.setdefault("sessions", {})[key] = sid
    save_state(state)
    log(f"nueva sesión opencode para chat {chat_id}: {sid}")
    return sid

def extract_text(message_obj: dict) -> str:
    # expected: {"info": {...}, "parts": [...]}
    parts = message_obj.get("parts", []) or []
    texts = []
    for p in parts:
        if isinstance(p, dict) and p.get("type") == "text" and p.get("text"):
            texts.append(p["text"])
    if texts:
        return "\n".join(texts).strip()
    # sometimes nested
    info = message_obj.get("info", {}) or {}
    if isinstance(info, dict):
        err = info.get("error")
        if err:
            return f"(error del modelo) {err}"
        # some responses may carry summary/title only
    # fallback: look for any text-ish field
    for p in parts:
        if isinstance(p, dict) and isinstance(p.get("text"), str) and p.get("text").strip():
            return p["text"].strip()
    return "(sin respuesta de texto)"

def ask_opencode(state: dict, chat_id: int, text: str) -> str:
    sid = ensure_session(state, chat_id)
    body: dict[str, Any] = {
        "parts": [{"type": "text", "text": text}]
    }
    if AGENT:
        body["agent"] = AGENT
    if MODEL and "/" in MODEL:
        provider, model = MODEL.split("/", 1)
        body["model"] = {"providerID": provider, "modelID": model}
    url = f"{OPENCODE_URL}/session/{sid}/message"
    try:
        resp = http_json("POST", url, body, timeout=300)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            state.setdefault("sessions", {}).pop(str(chat_id), None)
            save_state(state)
            sid = ensure_session(state, chat_id)
            url = f"{OPENCODE_URL}/session/{sid}/message"
            resp = http_json("POST", url, body, timeout=300)
        else:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "ignore")[:500]
            except Exception:
                pass
            raise RuntimeError(f"HTTP {e.code} {detail}") from e
    return extract_text(resp or {})

def handle_update(state: dict, upd: dict):
    msg = upd.get("message") or upd.get("edited_message")
    if not msg:
        return
    chat = msg.get("chat", {})
    chat_id = chat.get("id")
    if chat_id is None:
        return
    if ALLOWED and str(chat_id) not in ALLOWED:
        log(f"chat no autorizado: {chat_id}")
        return

    text = (msg.get("text") or "").strip()

    # Soporte de notas de voz / audio
    voice = msg.get("voice") or msg.get("audio") or msg.get("video_note")
    if not text and voice:
        file_id = voice.get("file_id")
        if not file_id:
            tg_send(chat_id, "No pude leer el audio (sin file_id).")
            return
        tg_typing(chat_id)
        try:
            audio_bytes, filename = tg_download_file(file_id)
            # Telegram voice suele venir como .oga; Groq no acepta extensión .oga
            root, ext = os.path.splitext(filename or "")
            if not ext:
                ext = ".ogg"
            if ext.lower() == ".oga":
                ext = ".ogg"
            filename = (root or "voice") + ext
            text = transcribe_audio(audio_bytes, filename)
            log(f"voz transcrita chat {chat_id}: {text[:80]!r}")
            # Mostrar la transcripción para que Roberto vea qué entendió
            tg_send(chat_id, f"🎤 Entendido: {text}")
        except Exception as e:
            log("error transcribiendo voz:\n" + traceback.format_exc())
            tg_send(chat_id, f"No pude transcribir el audio: {e}")
            return

    # Documentos de audio (por si envía un audio como archivo)
    if not text and isinstance(msg.get("document"), dict):
        doc = msg["document"]
        mime = (doc.get("mime_type") or "").lower()
        if mime.startswith("audio/") or (doc.get("file_name") or "").lower().endswith((".ogg", ".oga", ".mp3", ".wav", ".m4a", ".webm")):
            file_id = doc.get("file_id")
            if file_id:
                tg_typing(chat_id)
                try:
                    audio_bytes, filename = tg_download_file(file_id)
                    filename = doc.get("file_name") or filename or "audio.ogg"
                    root, ext = os.path.splitext(filename or "")
                    if ext.lower() == ".oga":
                        filename = (root or "audio") + ".ogg"
                    text = transcribe_audio(audio_bytes, filename)
                    log(f"audio doc transcrito chat {chat_id}: {text[:80]!r}")
                    tg_send(chat_id, f"🎤 Entendido: {text}")
                except Exception as e:
                    log("error transcribiendo audio doc:\n" + traceback.format_exc())
                    tg_send(chat_id, f"No pude transcribir el audio: {e}")
                    return

    if not text:
        tg_send(chat_id, "De momento solo entiendo texto y notas de voz.")
        return

    if text == "/start":
        tg_send(chat_id, "Hola, soy Conrad. Escríbeme o mándame una nota de voz y te respondo por aquí.\nComandos: /reset /id /health")
        return
    if text == "/reset":
        state.setdefault("sessions", {}).pop(str(chat_id), None)
        save_state(state)
        tg_send(chat_id, "Listo. He empezado una conversación nueva.")
        return
    if text == "/id":
        tg_send(chat_id, f"Tu chat_id es: {chat_id}")
        return
    if text == "/health":
        try:
            h = http_json("GET", f"{OPENCODE_URL}/global/health", None, timeout=10)
            tg_send(chat_id, f"opencode: {h}")
        except Exception as e:
            tg_send(chat_id, f"opencode no responde: {e}")
        return

    tg_typing(chat_id)
    try:
        answer = ask_opencode(state, chat_id, text)
        tg_send(chat_id, answer)
    except Exception as e:
        log("error respondiendo:\n" + traceback.format_exc())
        tg_send(chat_id, f"Tuve un error hablando con opencode: {e}")

def main():
    if not BOT_TOKEN:
        raise SystemExit("Falta TELEGRAM_BOT_TOKEN")
    state = load_state()
    log("bot iniciado")
    log(f"opencode_url={OPENCODE_URL} agent={AGENT or '-'} model={MODEL or '-'} whisper={'groq' if GROQ_API_KEY else 'off'} allowed={sorted(ALLOWED) if ALLOWED else 'todos'}")
    while True:
        try:
            payload = {
                "timeout": POLL_TIMEOUT,
                "offset": state.get("offset", 0),
                "allowed_updates": ["message", "edited_message"],
            }
            req = urllib.request.Request(
                f"{TG_API}/getUpdates",
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=POLL_TIMEOUT + 20) as r:
                data = json.loads(r.read().decode("utf-8"))
            if not data.get("ok"):
                log(f"getUpdates no ok: {data}")
                time.sleep(3)
                continue
            for upd in data.get("result", []):
                state["offset"] = upd["update_id"] + 1
                save_state(state)
                handle_update(state, upd)
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                pass
            log(f"HTTPError {e.code}: {body}")
            time.sleep(3)
        except Exception:
            log("error en bucle principal:\n" + traceback.format_exc())
            time.sleep(3)

if __name__ == "__main__":
    main()
