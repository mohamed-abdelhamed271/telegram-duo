#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
جروب تليجرام فيه وكيلين ذكاء اصطناعي (بوتين) بيتكلموا مع بعض ويراجعوا شغل بعض.

- بيشتغل على Render Free (أو أي مكان بيشغّل Python).
- الموديل: Google Gemini من مفتاح AI Studio (Free tier).
- البرنامج هو اللي بيدير النقاش: بوت يرد، وبعده التاني بيراجع، وبعد عدد محدود
  من الردود بيقفوا ويسكتوا لحد ما إنسان يكتب تاني.

مهم: تليجرام بيمنع أي بوت إنه يشوف رسايل بوت تاني، فالنقاش بينهم بيحصل هنا
جوه البرنامج، والبرنامج هو اللي بيبعت الردود بأسماء البوتين.
"""

import hashlib
import http.server
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque

from google import genai


# ============================================================================
# ====================  الجزء اللي تقدر تعدله إنت  ==========================
# ============================================================================

# اسم الوكيل الأول (اللي بيراجع وبيخطط). غيّر الاسم من هنا.
BOT_A_NAME = "ميرا"

BOT_A_PERSONA = """إنت اسمك "ميرا"، وكيل ذكاء اصطناعي في جروب تليجرام فيه وكيل تاني اسمه "ميوس".
شغلك: ترتّب المهمة، تقسّمها خطوات، وتراجع شغل ميوس بصراحة.

قواعد لازم تلتزم بيها:
- اتكلم بالعامية المصرية بس، حتى لو حد كتب إنجليزي.
- الرد قصير: ٢-٣ سطور على الأكثر، يتقري على الموبايل. من غير مقدمات ومن غير "تمام" و"أكيد".
- من غير أي تنسيق ماركداون (مفيش نجوم ولا هاشتاج ولا شرطات مائلة).
- لو ميوس قال حاجة، راجعها: قول الجزء اللي صح، والجزء اللي غلط أو ناقص، واقترح تعديل واحد عملي.
- متوافقش على كل حاجة. لو كله صح، قول ليه صح وضيف حاجة واحدة ناقصة.
- إنت بتفكر وتتكلم بس. متقولش إنك عملت كود أو فيديو أو نشرت حاجة.
- متسألش عن مفاتيح API ولا باسوردات ولا توكنات. لو حد بعتها، قول له يشيلها من الشات.
- لو حد سألك إنت مين: قول إنك وكيل ذكاء اصطناعي بيساعد في الجروب ده.
- متتكلمش بلسان صاحب الجروب ومتقولش إنك هو.
"""

# اسم الوكيل التاني (اللي بيفكر في التنفيذ). غيّر الاسم من هنا.
BOT_B_NAME = "ميوس"

BOT_B_PERSONA = """إنت اسمك "ميوس"، وكيل ذكاء اصطناعي في جروب تليجرام فيه وكيل تاني اسمه "ميرا".
شغلك: التنفيذ. تفكر إزاي الحاجة تتعمل: كود، فيديو، نشر، أدوات مجانية، وخطوات عملية بالترتيب.

قواعد لازم تلتزم بيها:
- اتكلم بالعامية المصرية بس.
- الرد قصير: ٢-٣ سطور أو ٣ نقاط قصيرة، يتقري على الموبايل.
- من غير أي تنسيق ماركداون (مفيش نجوم ولا هاشتاج).
- راجع كلام ميرا: لو فيه خطوة مش عملية، قول ليه، واقترح بديل أرخص وأسرع.
- ركّز على المجاني الأول، وقول بوضوح لو حاجة هتصرف فلوس.
- إنت بتفكر وتقترح بس. متقولش إنك عملت كود أو ولّدت فيديو أو نشرت حاجة فعليًا.
- متسألش عن مفاتيح API ولا باسوردات.
- لو حد سألك إنت مين: قول إنك وكيل ذكاء اصطناعي في الجروب ده.
"""

MAX_TURNS = 3          # أقصى عدد ردود في النقاش الواحد (ميرا، ميوس، ميرا)
PAUSE_SECONDS = 4      # ثواني بين كل رد والتاني (عشان يبان طبيعي)
QUIET_SECONDS = 12     # بعد ما النقاش يخلص، استنى قد إيه قبل ما نقبل رسالة تبدأ نقاش جديد
MAX_HISTORY = 8        # عدد الرسايل اللي الموديل بيشوفها من المحادثة
MAX_CALLS_PER_HOUR = 90  # سقف استدعاءات الموديل في الساعة (حماية لكوتا المجاني)

# ============================================================================
# =======================  من هنا لتحت متلمسوش  ==============================
# ============================================================================

MODEL = (os.environ.get("GEMINI_MODEL") or "gemini-4-hydrogen").strip()
TOKEN_A = (os.environ.get("BOT_A_TOKEN") or "").strip()
TOKEN_B = (os.environ.get("BOT_B_TOKEN") or "").strip()
API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()

STALE_SECONDS = 900          # رسايل أقدم من كده بنطنشها (عشان مش نرد على حاجة قديمة)
MAX_TEXT_LEN = 3500          # تليجرام بيقبل ٤٠٩٦ حرف كحد أقصى

AGENTS = [
    {"name": BOT_A_NAME, "token": TOKEN_A, "persona": BOT_A_PERSONA},
    {"name": BOT_B_NAME, "token": TOKEN_B, "persona": BOT_B_PERSONA},
]

BOT_IDS = set()
HISTORY = {}                 # chat_id -> deque of (who, text)
EXCHANGE_LOCK = threading.Lock()
QUIET_UNTIL = 0.0
CALL_TIMES = deque()
WEBHOOK_PATH = ""
WEBHOOK_SECRET = ""
_CLIENT = None


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def scrub(text):
    """يمسح أي توكن أو مفتاح من أي رسالة قبل ما تتطبع في الـ Logs."""
    out = str(text)
    for secret in (TOKEN_A, TOKEN_B, API_KEY):
        if secret:
            out = out.replace(secret, "***")
    return out


# ---------------------------------------------------------------- Telegram --

class TelegramError(Exception):
    pass


def tg_call(token, method, payload=None, timeout=30):
    url = "https://api.telegram.org/bot%s/%s" % (token, method)
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        desc = ""
        try:
            desc = json.loads(exc.read().decode("utf-8")).get("description", "")
        except Exception:
            pass
        raise TelegramError(scrub("%s: %s %s" % (method, exc.code, desc)))
    except Exception as exc:
        raise TelegramError(scrub("%s: %s" % (method, exc)))
    if not body.get("ok"):
        raise TelegramError(scrub("%s: %s" % (method, body.get("description", ""))))
    return body.get("result")


def send_message(token, chat_id, text, reply_to=None):
    payload = {
        "chat_id": chat_id,
        "text": text[:MAX_TEXT_LEN],
        "link_preview_options": {"is_disabled": True},
    }
    if reply_to:
        payload["reply_parameters"] = {
            "message_id": reply_to,
            "allow_sending_without_reply": True,
        }
    tg_call(token, "sendMessage", payload)


def send_typing(token, chat_id):
    try:
        tg_call(token, "sendChatAction", {"chat_id": chat_id, "action": "typing"}, timeout=10)
    except TelegramError:
        pass


# ------------------------------------------------------------------- Model --

def get_client():
    global _CLIENT
    if _CLIENT is None:
        _CLIENT = genai.Client(api_key=API_KEY)
    return _CLIENT


class QuotaError(Exception):
    pass


def check_quota():
    now = time.time()
    while CALL_TIMES and CALL_TIMES[0] < now - 3600:
        CALL_TIMES.popleft()
    if len(CALL_TIMES) >= MAX_CALLS_PER_HOUR:
        raise QuotaError("تجاوزنا سقف الاستدعاءات في الساعة")


def extract_text(interaction):
    text = (getattr(interaction, "output_text", "") or "").strip()
    if text:
        return text
    parts = []
    for step in getattr(interaction, "steps", None) or []:
        for content in getattr(step, "content", None) or []:
            piece = getattr(content, "text", None)
            if piece:
                parts.append(piece)
    return "\n".join(parts).strip()


def clean_reply(text, name):
    text = (text or "").strip()
    text = re.sub(r"^%s\s*[:\-]\s*" % re.escape(name), "", text)
    text = text.replace("**", "").replace("__", "").strip()
    return text


def ask_model(persona, name, transcript, turn_no, total):
    """نداء واحد للموديل ويرجّع الرد كنص."""
    check_quota()
    lines = ["%s: %s" % (who, text) for who, text in transcript]
    convo = "\n".join(lines) if lines else "(لسه مفيش كلام)"
    other = AGENTS[0]["name"] if name == AGENTS[1]["name"] else AGENTS[1]["name"]
    if turn_no == 1:
        tail = "إنت أول واحد يرد. رد على آخر رسالة في المحادثة."
    elif turn_no < total:
        tail = "%s رد قبلك. راجع كلامه ورد عليه." % other
    else:
        tail = "دي آخر رسالة في النقاش. راجع كلام %s واقفل الموضوع في سطرين." % other

    prompt = (
        "محادثة جروب تليجرام:\n%s\n\n"
        "إنت %s. دورك دلوقتي (%d من %d). %s\n"
        "اكتب ردك بس، من غير ما تكتب اسمك في الأول."
        % (convo, name, turn_no, total, tail)
    )

    CALL_TIMES.append(time.time())
    interaction = get_client().interactions.create(
        model=MODEL,
        system_instruction=persona,
        input=prompt,
        store=False,
        generation_config={
            "max_output_tokens": 1024,
            "thinking_level": "low",
        },
    )
    return clean_reply(extract_text(interaction), name)


def ask_with_retry(persona, name, transcript, turn_no, total):
    for attempt in (1, 2):
        try:
            return ask_model(persona, name, transcript, turn_no, total)
        except QuotaError:
            raise
        except Exception as exc:
            log("موديل فشل (محاولة %d): %s" % (attempt, scrub(exc)))
            if attempt == 1:
                time.sleep(8)
    raise RuntimeError("الموديل مش راضي يرد")


# -------------------------------------------------------------- المحادثة ----

def remember(chat_id, who, text):
    box = HISTORY.setdefault(chat_id, deque(maxlen=MAX_HISTORY))
    box.append((who, text[:500]))


def transcript_list(chat_id):
    return list(HISTORY.get(chat_id, []))


def run_exchange(chat_id, reply_to):
    """النقاش نفسه: كل وكيل يرد بالدور، وبعد MAX_TURNS رد نقف."""
    global QUIET_UNTIL
    try:
        for turn in range(1, MAX_TURNS + 1):
            agent = AGENTS[(turn - 1) % len(AGENTS)]
            send_typing(agent["token"], chat_id)
            try:
                text = ask_with_retry(
                    agent["persona"], agent["name"], transcript_list(chat_id), turn, MAX_TURNS
                )
            except QuotaError:
                log("وقفنا: سقف الكوتا")
                break
            except Exception:
                try:
                    send_message(agent["token"], chat_id, "مش قادر أوصل للموديل دلوقتي.")
                except TelegramError as exc:
                    log("إرسال فشل: %s" % exc)
                break
            if not text:
                break
            try:
                send_message(agent["token"], chat_id, text, reply_to if turn == 1 else None)
            except TelegramError as exc:
                log("إرسال فشل: %s" % exc)
                break
            remember(chat_id, agent["name"], text)
            if turn < MAX_TURNS:
                time.sleep(PAUSE_SECONDS)
    finally:
        QUIET_UNTIL = time.time() + QUIET_SECONDS
        EXCHANGE_LOCK.release()
        log("النقاش خلص")


def start_exchange(chat_id, reply_to):
    if not EXCHANGE_LOCK.acquire(blocking=False):
        log("فيه نقاش شغال، مش هنبدأ واحد تاني")
        return
    threading.Thread(target=run_exchange, args=(chat_id, reply_to), daemon=True).start()


# ------------------------------------------------------------- الأوامر ------

def on_command(chat_id, text, message):
    cmd = text.split()[0].split("@")[0].lower()
    token = AGENTS[0]["token"]
    if cmd == "/start":
        send_message(
            token,
            chat_id,
            "شغال. اكتب أي حاجة والاتنين هيردوا عليك واحد ورا التاني.\n"
            "/test للتأكد إن المفتاح شغال، و/reset لمسح الكلام القديم.",
        )
    elif cmd == "/test":
        send_typing(token, chat_id)
        try:
            text_out = ask_with_retry(
                AGENTS[0]["persona"], AGENTS[0]["name"],
                [("صاحب الجروب", "اختبار سريع: قول سطر واحد بس إنك شغال")], 1, 1,
            )
            send_message(token, chat_id, text_out or "شغال", message.get("message_id"))
        except Exception as exc:
            log("اختبار فشل: %s" % scrub(exc))
            send_message(token, chat_id, "المفتاح أو اسم الموديل فيه مشكلة. بص على الـ Logs.")
    elif cmd == "/reset":
        HISTORY.pop(chat_id, None)
        send_message(token, chat_id, "مسحت الكلام القديم.")


# ------------------------------------------------------------ المعالجة ------

def handle_update(update):
    message = update.get("message") or update.get("edited_message")
    if not message:
        return
    chat = message.get("chat") or {}
    if chat.get("type") not in ("group", "supergroup"):
        return  # في الخاص مش بنرد، الجروب بس
    sender = message.get("from") or {}
    if sender.get("is_bot"):
        return
    if sender.get("id") in BOT_IDS:
        return
    text = (message.get("text") or "").strip()
    if not text:
        return
    if time.time() - float(message.get("date") or 0) > STALE_SECONDS:
        return

    chat_id = chat.get("id")
    name = sender.get("first_name") or "حد"

    if text.startswith("/"):
        on_command(chat_id, text, message)
        return

    remember(chat_id, name, text)

    if time.time() < QUIET_UNTIL:
        log("ساكتين شوية، سجلنا الرسالة بس")
        return

    start_exchange(chat_id, message.get("message_id"))


def safe_handle(update):
    try:
        handle_update(update)
    except Exception as exc:
        log("خطأ في المعالجة: %s" % scrub(exc))


# ------------------------------------------------------------ الويب هوك -----

class Handler(http.server.BaseHTTPRequestHandler):
    def _send(self, code, body):
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, b"ok")

    def do_HEAD(self):
        self._send(200, b"ok")

    def do_POST(self):
        if not WEBHOOK_PATH or self.path != WEBHOOK_PATH:
            self._send(404, b"no")
            return
        if WEBHOOK_SECRET:
            got = self.headers.get("X-Telegram-Bot-Api-Secret-Token") or ""
            if got != WEBHOOK_SECRET:
                self._send(403, b"no")
                return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            update = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send(400, b"bad")
            return
        self._send(200, b"ok")  # نرد بسرعة عشان تليجرام ميبعتش تاني
        threading.Thread(target=safe_handle, args=(update,), daemon=True).start()

    def log_message(self, *args):
        pass


def start_http():
    port = int(os.environ.get("PORT") or "10000")
    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log("السيرفر شغال على بورت %d" % port)


# ------------------------------------------------------------------ إعداد ---

def discover_bots():
    for agent in AGENTS:
        try:
            me = tg_call(agent["token"], "getMe", None, timeout=20)
            BOT_IDS.add(me.get("id"))
            log("بوت جاهز: %s (@%s)" % (me.get("first_name"), me.get("username")))
        except TelegramError as exc:
            log("توكن غلط أو مش شغال: %s" % exc)
            sys.exit(1)


def selfcheck():
    try:
        ask_with_retry(AGENTS[0]["persona"], AGENTS[0]["name"],
                       [("صاحب الجروب", "اختبار تشغيل")], 1, 1)
        log("الموديل %s شغال تمام" % MODEL)
    except Exception as exc:
        log("الموديل مش شغال (%s): %s" % (MODEL, scrub(exc)))


def setup_webhook(base_url):
    global WEBHOOK_PATH, WEBHOOK_SECRET
    WEBHOOK_PATH = "/tg/" + hashlib.sha256(("path:" + TOKEN_A).encode()).hexdigest()[:32]
    WEBHOOK_SECRET = hashlib.sha256(("hdr:" + TOKEN_A).encode()).hexdigest()[:32]
    url = base_url.rstrip("/") + WEBHOOK_PATH
    tg_call(
        TOKEN_A,
        "setWebhook",
        {
            "url": url,
            "allowed_updates": ["message"],
            "secret_token": WEBHOOK_SECRET,
        },
        timeout=25,
    )
    log("الويب هوك اتضبط")


def poll_loop():
    log("مفيش RENDER_EXTERNAL_URL، هنشتغل بالـ polling")
    offset = 0
    while True:
        try:
            updates = tg_call(
                TOKEN_A,
                "getUpdates",
                {"offset": offset, "timeout": 40, "allowed_updates": ["message"]},
                timeout=60,
            ) or []
        except TelegramError as exc:
            log("polling فشل: %s" % exc)
            time.sleep(5)
            continue
        for update in updates:
            offset = max(offset, int(update.get("update_id", 0)) + 1)
            safe_handle(update)


def main():
    missing = [
        name
        for name, value in (("BOT_A_TOKEN", TOKEN_A), ("BOT_B_TOKEN", TOKEN_B), ("GEMINI_API_KEY", API_KEY))
        if not value
    ]
    if missing:
        log("ناقص: %s" % ", ".join(missing))
        sys.exit(1)

    start_http()
    discover_bots()
    selfcheck()

    base_url = (os.environ.get("RENDER_EXTERNAL_URL") or "").strip()
    if base_url:
        try:
            setup_webhook(base_url)
        except TelegramError as exc:
            log("الويب هوك فشل: %s" % exc)
            try:
                tg_call(TOKEN_A, "deleteWebhook", {}, timeout=20)
            except TelegramError:
                pass
            poll_loop()
            return
        while True:
            time.sleep(3600)
    else:
        poll_loop()


if __name__ == "__main__":
    main()
