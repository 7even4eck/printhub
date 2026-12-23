# -*- coding: utf-8 -*-
"""Живая камера принтеров Creality.

Новые прошивки K1 Max / K1C отдают видео по WebRTC (порт 8000), старые — MJPEG (порт 8080).
Обычно видео показывает сам PrintHub (player.py). Запасной путь — отдельное окно Microsoft Edge
без вкладок. В обоих случаях запрос к камере идёт через этот модуль: он исправляет две особенности камер Creality (проверено на K1 Max):

  1. Браузер прячет адрес компьютера за именем «xxxx.local». Принтер его не понимает и не начинает
     передачу, поэтому подставляем настоящий адрес.
  2. Принтер в ответе пишет «видео под номером 0», а шлёт под номером последнего H264 из запроса.
     Перечисляем в ответе все форматы H264, которые предложил браузер.

Сервер слушает только 127.0.0.1, в адресе есть случайный ключ: другие компьютеры и сайты к камере не попадут.
"""
import base64
import html
import http.server
import json
import logging
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request
import webbrowser

log = logging.getLogger(__name__)
_NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))

PAGE = """<!doctype html><html lang=ru><meta charset=utf-8><title>__TITLE__ — камера</title>
<style>
*{box-sizing:border-box}html,body{height:100%;margin:0}
body{background:#0E1512;color:#F3F4F6;font:15px "Segoe UI",sans-serif;display:flex;flex-direction:column}
#w{flex:1;min-height:0;position:relative;display:flex;align-items:center;justify-content:center}
video,img{width:100%;height:100%;object-fit:contain}
#m{position:absolute;padding:14px 20px;border-radius:14px;background:#18201CE6;max-width:80%;text-align:center}
footer{display:flex;gap:10px;align-items:center;padding:10px 16px;background:#18201C}
#s{flex:1;color:#A3ADA8;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
button{font:inherit;font-weight:600;color:#fff;background:#16A34A;border:0;border-radius:999px;padding:8px 16px;cursor:pointer}
button:focus-visible{outline:2px solid #86EFAC;outline-offset:2px}[hidden]{display:none!important}
</style>
<div id=w><video id=v autoplay muted playsinline></video><img id=i alt="Камера" hidden><div id=m role=status>Подключаюсь к камере…</div></div>
<footer><span id=s></span><button id=shot __SHOT__>Снимок</button><button id=full>На весь экран</button></footer>
<script>
const $=id=>document.getElementById(id),v=$('v'),img=$('i'),m=$('m'),s=$('s');
let pc=null,kind='',stop=false;
const say=t=>{m.textContent=t;m.hidden=!t};
const post=(u,b)=>fetch(u,{method:'POST',body:b||''}).then(async r=>{const t=await r.text();if(!r.ok)throw new Error(t);return t});
const sleep=t=>new Promise(r=>setTimeout(r,t));
async function session(){
 pc=new RTCPeerConnection();const p=pc;
 p.ontrack=e=>{try{e.receiver.playoutDelayHint=0}catch(_){}v.srcObject=e.streams[0]||new MediaStream([e.track])};
 p.addTransceiver('video',{direction:'recvonly'});
 await p.setLocalDescription(await p.createOffer());
 for(let n=0;n<30&&p.iceGatheringState!='complete';n++)await sleep(100);
 await p.setRemoteDescription({type:'answer',sdp:await post('offer',p.localDescription.sdp)});
 let last=0,idle=0,first=true;
 while(!stop){
  await sleep(1000);let f=0,fps=0;
  (await p.getStats()).forEach(x=>{if(x.type=='inbound-rtp'){f=x.framesDecoded||0;fps=x.framesPerSecond||0}});
  if(f>last){idle=0;say('');s.textContent=v.videoWidth+'×'+v.videoHeight+' · '+Math.round(fps)+' кадр/с';
   if(first){first=false;post('note','видео пошло '+v.videoWidth+'x'+v.videoHeight).catch(()=>{})}}
  else idle++;
  last=f;
  if(idle>=10||p.connectionState=='failed')throw new Error(first?'Камера не прислала видео':'Видео прервалось');
 }
}
async function run(){
 let wait=3;
 while(!stop){
  const t0=Date.now();
  try{
   kind=await post('kind');
   if(kind=='mjpeg'){v.hidden=true;img.hidden=false;img.src='mjpeg';say('');s.textContent='MJPEG';return}
   if(kind!='webrtc')throw new Error('Камера не отвечает. Проверьте, что принтер включён и в нём есть камера');
   await session();
  }catch(e){
   if(pc){pc.close();pc=null}
   const text=e instanceof TypeError?'PrintHub закрыт — откройте его и нажмите F5':e.message;
   post('note',text).catch(()=>{});
   if(Date.now()-t0>60000)wait=3;
   s.textContent='';say(text+'. Повторю через '+wait+' с…');
   await sleep(wait*1000);wait=Math.min(30,wait*2);
  }
 }
}
$('shot').onclick=()=>{
 const el=kind=='mjpeg'?img:v,w=el.videoWidth||el.naturalWidth,h=el.videoHeight||el.naturalHeight;if(!w)return;
 const c=document.createElement('canvas');c.width=w;c.height=h;c.getContext('2d').drawImage(el,0,0);
 const a=document.createElement('a');a.href=c.toDataURL('image/jpeg',.92);
 const d=new Date(),z=n=>String(n).padStart(2,'0');
 a.download='PrintHub_'+d.getFullYear()+'-'+z(d.getMonth()+1)+'-'+z(d.getDate())+'_'+z(d.getHours())+'-'+z(d.getMinutes())+'-'+z(d.getSeconds())+'.jpg';a.click();
};
$('full').onclick=()=>document.fullscreenElement?document.exitFullscreen():$('w').requestFullscreen();
addEventListener('pagehide',()=>{stop=true;if(pc)pc.close()});
run();
</script></html>"""


def _port_open(ip, port, timeout=2.0):
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def camera_kind(ip: str) -> str:
    """'webrtc' (новые прошивки), 'mjpeg' (старые) или 'none'."""
    if _port_open(ip, 8000):
        return "webrtc"
    return "mjpeg" if _port_open(ip, 8080) else "none"


def _my_ip(ip):
    """Адрес этого компьютера, с которого виден принтер (пакеты при этом не отправляются)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((ip, 8000))
        return s.getsockname()[0]


def fix_offer(sdp: str, me: str) -> str:
    """Вместо «xxxx.local» — настоящий адрес; оставляем только UDP и IPv4."""
    res = []
    for ln in sdp.replace("\r\n", "\n").split("\n"):
        if ln.startswith("a=candidate:"):
            f = ln.split(" ")
            if f[2].lower() != "udp" or ":" in f[4]:
                continue
            if f[4].endswith(".local"):
                f[4] = me
            ln = " ".join(f)
        if ln:
            res.append(ln)
    return "\r\n".join(res) + "\r\n"      # только CRLF: от «голого» LF служба камеры зависает до перезагрузки


def fix_answer(answer: str, offer: str) -> str:
    """Номера форматов из ответа принтера заменяем на все H264 из запроса браузера."""
    offer_lines = offer.replace("\r\n", "\n").split("\n")
    h264 = [m.group(1) for ln in offer_lines if (m := re.match(r"a=rtpmap:(\d+) H264/90000", ln))]
    if not h264:
        return answer
    res = []
    for ln in answer.replace("\r\n", "\n").split("\n"):
        if not ln or ln.startswith(("a=rtpmap:", "a=fmtp:", "a=rtcp-fb:")):
            continue
        if ln.startswith("m=video "):
            ln = " ".join(ln.split(" ")[:3] + h264)
        res.append(ln)
    for pt in h264:
        res.append(f"a=rtpmap:{pt} H264/90000")
        res += [ln for ln in offer_lines if ln.startswith(f"a=fmtp:{pt} ")]
        res += [f"a=rtcp-fb:{pt} nack", f"a=rtcp-fb:{pt} nack pli"]
    return "\r\n".join(res) + "\r\n"


def fix_answer_go2rtc(answer: str, offer: str) -> str:
    """Для go2rtc в ответе должен остаться ровно один формат — тот, под которым пойдёт видео.
    Обычно это последний H264 из запроса; если принтер честно назвал другой номер из запроса — верим ему.
    Первый номер go2rtc в режиме creality пропускает, поэтому ставим перед ним пустышку."""
    h264 = re.findall(r"^a=rtpmap:(\d+) H264/90000", offer, re.M)
    named = re.search(r"^m=video \S+ \S+ (.+?)\r?$", answer, re.M)
    if not h264 or not named:
        return answer
    pt = next((x for x in named.group(1).split()[1:] if x in h264), h264[-1])
    fixed = []
    for ln in fix_answer(answer, offer).split("\r\n"):
        m = re.match(r"a=(?:rtpmap|fmtp|rtcp-fb):(\d+)", ln)
        if m and m.group(1) != pt:
            continue
        if ln.startswith("m=video "):
            ln = " ".join(ln.split(" ")[:3] + ["1", pt])
        fixed.append(ln)
    return "\r\n".join(fixed)


def exchange(ip: str, offer: str, fix=fix_answer) -> str:
    """Обмен с камерой: base64(JSON) туда и обратно, как в веб-интерфейсе Creality."""
    offer = fix_offer(offer, _my_ip(ip))
    body = base64.b64encode(json.dumps({"type": "offer", "sdp": offer}, separators=(",", ":")).encode())
    origin = f"http://{ip}:8000"
    req = urllib.request.Request(f"{origin}/call/webrtc_local", data=body, method="POST", headers={
        "Accept": "*/*", "Content-Type": "plain/text", "Origin": origin, "Referer": origin + "/"})
    with _NOPROXY.open(req, timeout=10) as r:
        payload = r.read().decode("utf-8", "ignore").strip()
    if not payload.startswith("v=0"):
        payload = json.loads(base64.b64decode(payload).decode("utf-8", "ignore"))["sdp"]
    return fix(payload, offer)


class CameraServer:
    """Маленький веб-сервер для окон камер. Запускается при первом открытии камеры."""

    def __init__(self, settings):
        self.settings = settings
        self.token = secrets.token_urlsafe(16)
        self.entries = {}                     # номер камеры → запись принтера (IP берём свежий при каждом запросе)
        self.srv = None

    def relay_url(self, entry) -> str:
        """Адрес «камеры» для go2rtc: отвечает как принтер, но с исправленными номерами форматов."""
        return self.url_for(entry) + "webrtc_local"

    def url_for(self, entry) -> str:
        if self.srv is None:
            self._start()
        key = next((k for k, e in self.entries.items() if e is entry), None)
        if key is None:
            key = str(len(self.entries) + 1)
            self.entries[key] = entry
        return f"http://127.0.0.1:{self.srv.server_address[1]}/{self.token}/{key}/"

    def open(self, entry):
        url = self.url_for(entry)
        exe = _app_browser()
        if exe:
            try:
                subprocess.Popen([exe, f"--app={url}", "--window-size=1100,720"])
                return
            except OSError as e:
                log.warning("Окно камеры не открылось через %s: %s", exe, e)
        webbrowser.open(url)

    def _start(self):
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, body, ctype="text/plain", code=200):
                data = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", ctype + "; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("Referrer-Policy", "no-referrer")
                self.end_headers()
                self.wfile.write(data)

            def route(self):
                """(запись принтера, действие) или (None, "") — если ключ или адрес не наши."""
                port = self.server.server_address[1]
                parts = self.path.split("?")[0].split("/")
                if (self.headers.get("Host") != f"127.0.0.1:{port}" or len(parts) != 4
                        or not secrets.compare_digest(parts[1].encode(), outer.token.encode())):
                    return None, ""
                return outer.entries.get(parts[2]), parts[3]

            def do_GET(self):
                entry, action = self.route()
                if entry is None:
                    self.reply("Нет такой камеры", code=404)
                elif action == "":
                    self.reply(PAGE.replace("__TITLE__", html.escape(entry.title))
                               .replace("__SHOT__", "" if outer.settings.camera_snapshots else "hidden"), "text/html")
                elif action == "mjpeg":
                    self.mjpeg(entry.ip)
                else:
                    self.reply("", code=404)

            def mjpeg(self, ip):
                started = False
                try:
                    with _NOPROXY.open(f"http://{ip}:8080/?action=stream", timeout=10) as r:
                        self.send_response(200)
                        self.send_header("Content-Type", r.headers.get("Content-Type", "multipart/x-mixed-replace"))
                        self.end_headers()
                        started = True
                        while chunk := r.read1(65536):
                            self.wfile.write(chunk)
                except OSError as e:                  # окно закрыли или принтер выключили
                    log.info("MJPEG %s остановлен: %s", ip, e)
                    if not started:
                        self.reply("Камера не ответила", code=502)
                self.close_connection = True

            def do_POST(self):
                entry, action = self.route()
                body = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 200_000)).decode("utf-8", "replace")
                if entry is not None and action == "webrtc_local" and not self.headers.get("Origin"):
                    try:                                  # запрос от go2rtc: формат как у принтера
                        offer = json.loads(base64.b64decode(body))["sdp"]
                        sdp = exchange(entry.ip, offer, fix_answer_go2rtc)
                        self.reply(base64.b64encode(json.dumps({"type": "answer", "sdp": sdp}).encode()).decode())
                    except Exception as e:
                        log.warning("Камера %s не приняла запрос: %s: %s", entry.ip, type(e).__name__, e)
                        self.reply("", code=502)
                elif entry is None or self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_address[1]}":
                    self.reply("Доступ закрыт", code=403)
                elif action == "kind":
                    self.reply(camera_kind(entry.ip))
                elif action == "offer":
                    try:
                        self.reply(exchange(entry.ip, body))
                    except Exception as e:
                        log.warning("Камера %s не приняла запрос: %s: %s", entry.ip, type(e).__name__, e)
                        self.reply("Камера не ответила на запрос", code=502)
                elif action == "note":
                    log.info("Камера %s: %s", entry.title, body[:200].replace("\n", " "))
                    self.reply("ok")
                else:
                    self.reply("", code=404)

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.srv.daemon_threads = True
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


def _app_browser():
    """Edge или Chrome умеют открывать страницу отдельным окном без вкладок. Нет их — обычный браузер."""
    if sys.platform != "win32":
        return None
    roots = [os.environ.get(k) for k in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]
    for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
        for root in filter(None, roots):
            path = os.path.join(root, rel)
            if os.path.exists(path):
                return path
    return shutil.which("msedge") or shutil.which("chrome")
