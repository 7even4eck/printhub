# -*- coding: utf-8 -*-
"""Камера K1 Max / K1C в обычном браузере + проверка через go2rtc. Только просмотр, на печать не влияет.

Скрипт открывает страницу http://127.0.0.1:8765 (видна только на этом компьютере). Браузер готовит
WebRTC-запрос, а скрипт передаёт его принтеру, исправляя две особенности камер Creality:
  * браузер прячет адрес компьютера за именем «xxxx.local», принтер такое имя не понимает —
    подставляем настоящий адрес (см. R87 в документации ha_creality_ws);
  * принтер в ответе называет не те номера видеоформатов, которыми шлёт видео (issue #46 там же) —
    перечисляем в ответе все форматы H264, которые предложил браузер.
"""
import datetime
import base64
import http.server
import json
import os
import platform
import re
import socket
import threading
import time
import webbrowser

import check_go2rtc as g
from check_camera import signal

PORT = 8765
out, log = g.out, g.log
state = {"ip": "", "tag": "", "stats": None, "frames": 0, "done": threading.Event(), "offers": 0}

PAGE = """<!doctype html><meta charset=utf-8><title>PrintHub — камера</title>
<style>body{font:16px sans-serif;background:#18201c;color:#f3f4f6;text-align:center;margin:24px}
video{width:min(960px,95vw);background:#000;border-radius:16px}</style>
<h2>Камера принтера</h2><video id=v autoplay muted playsinline></video><p id=s>Подключаюсь…</p>
<script>
const s=document.getElementById('s'),v=document.getElementById('v');
const post=(u,b)=>fetch(u,{method:'POST',body:b}).then(r=>r.text());
(async()=>{
 const pc=new RTCPeerConnection();const hist=[];
 const note=()=>hist.push('ice='+pc.iceConnectionState+' conn='+pc.connectionState);
 pc.oniceconnectionstatechange=note;pc.onconnectionstatechange=note;
 pc.ontrack=e=>{v.srcObject=e.streams[0]||new MediaStream([e.track])};
 pc.addTransceiver('video',{direction:'recvonly'});
 await pc.setLocalDescription(await pc.createOffer());
 await new Promise(r=>{if(pc.iceGatheringState=='complete')r();
   pc.onicegatheringstatechange=()=>pc.iceGatheringState=='complete'&&r();setTimeout(r,3000)});
 let err='';
 try{const a=await post('/offer',pc.localDescription.sdp);
   if(!a.startsWith('v=0'))throw new Error(a);
   await pc.setRemoteDescription({type:'answer',sdp:a});}catch(e){err=String(e)}
 let shots=0;
 for(let i=0;i<15;i++){await new Promise(r=>setTimeout(r,1000));
  const st=[];(await pc.getStats()).forEach(x=>{if(['inbound-rtp','transport','candidate-pair','codec'].includes(x.type))st.push(x)});
  const inb=st.find(x=>x.type=='inbound-rtp')||{};
  s.textContent=err||('Соединение: '+pc.connectionState+' · кадров: '+(inb.framesDecoded||0)+' · '+v.videoWidth+'×'+v.videoHeight);
  await post('/stats',JSON.stringify({err,hist,ua:navigator.userAgent,w:v.videoWidth,h:v.videoHeight,sec:i+1,st}));
  if(v.videoWidth&&shots<3&&i%3==0){const c=document.createElement('canvas');c.width=v.videoWidth;c.height=v.videoHeight;
   c.getContext('2d').drawImage(v,0,0);await post('/frame',c.toDataURL('image/jpeg',.9));shots++}
  if(err)break}
 pc.close();await post('/done','');s.textContent+=' — проверка закончена, вкладку можно закрыть';
})();
</script>"""


def my_ip(ip):
    """Адрес этого компьютера, с которого виден принтер."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect((ip, 8000))
        return s.getsockname()[0]


def fix_offer(sdp, me):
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
    return "\r\n".join(res) + "\r\n"          # важно: CRLF, иначе камера зависает до перезагрузки (R90)


def fix_answer(answer, offer):
    """Номера форматов из ответа принтера заменяем на все H264 из предложения браузера."""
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


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, body, ctype="text/plain"):
        data = body.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(PAGE if self.path == "/" else "", "text/html")

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8", "replace")
        # чужие сайты не должны иметь возможности обращаться к этому адресу
        if self.headers.get("Origin") != f"http://127.0.0.1:{PORT}":
            self.send_error(403)
            return
        if self.path == "/offer":
            try:
                state["offers"] += 1
                offer = fix_offer(body, my_ip(state["ip"]))
                raw = signal(state["ip"], offer)
                fixed = fix_answer(raw, offer)
                with open(f"browser_sdp_{state['tag']}.txt", "w", encoding="utf-8") as f:
                    f.write(f"=== от браузера ===\n{body}\n=== отправлено принтеру ===\n{offer}\n"
                            f"=== ответ принтера ===\n{raw}\n=== отдано браузеру ===\n{fixed}\n")
                self.reply(fixed)
            except Exception as e:
                out(f"  ✗ Принтер не ответил на запрос: {type(e).__name__}: {e}")
                self.reply(f"Принтер не ответил: {type(e).__name__}: {e}")
        elif self.path == "/stats":
            state["stats"] = json.loads(body)
            self.reply("ok")
        elif self.path == "/frame":
            state["frames"] += 1
            fn = f"camera_{state['tag']}_browser_{state['frames']}.jpg"
            with open(fn, "wb") as f:
                f.write(base64.b64decode(body.split(",", 1)[1]))
            out(f"  ✓ Кадр сохранён: {fn}")
            self.reply("ok")
        elif self.path == "/done":
            self.reply("ok")
            state["done"].set()
        else:
            self.reply("")


def browser_check():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{PORT}/"
    out(f"  Открываю в браузере {url} (15 секунд, вкладку не закрывайте и не сворачивайте)")
    if not os.environ.get("NO_BROWSER"):
        webbrowser.open(url)
    if not state["done"].wait(60):
        out("  ✗ Страница не закончила проверку за 60 секунд" + ("" if state["offers"] else " (браузер её не открыл?)"))
    srv.shutdown()
    srv.server_close()
    st = state["stats"]
    if not st:
        return False
    out(f"  Браузер: {st['ua']}")
    out(f"  Ход соединения: {' → '.join(st['hist']) or 'нет событий'}" + (f"; ошибка: {st['err']}" if st["err"] else ""))
    keep = ("type", "state", "nominated", "dtlsState", "iceState", "bytesReceived", "bytesSent", "packetsReceived",
            "framesDecoded", "framesReceived", "framesPerSecond", "requestsReceived", "requestsSent", "responsesReceived",
            "responsesSent", "payloadType", "mimeType", "sdpFmtpLine", "decoderImplementation")
    for x in st["st"]:
        out("   " + json.dumps({k: x[k] for k in keep if k in x}, ensure_ascii=False))
    n = next((x.get("framesDecoded", 0) for x in st["st"] if x["type"] == "inbound-rtp"), 0)
    out(f"  Итог браузера: {'✓ видео есть' if n else '✗ видео нет'}, кадров {n} за {st['sec']} с, размер {st['w']}×{st['h']}")
    return n > 0


def main():
    last = "last_ip.txt"
    default = open(last).read().strip() if os.path.exists(last) else ""
    ip = input(f"IP принтера с камерой{f' [{default}]' if default else ''}: ").strip() or default
    open(last, "w").write(ip)
    tag = ip.replace(".", "_")
    state.update(ip=ip, tag=tag)
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  Принтер: {ip}  ({platform.platform()})")
    try:
        out("\n--- 1. Браузер ---")
        browser_check()
        time.sleep(3)                                  # даём камере освободиться
        out("\n--- 2. go2rtc v1.9.14 ---")
        g.run(ip, "v1.9.14")
    except Exception as e:
        out(f"✗ Ошибка: {type(e).__name__}: {e}")
    finally:
        with open(f"browser_result_{tag}.txt", "w", encoding="utf-8") as f:
            f.write("\n".join(log))
        print(f"\nГотово. Пришлите browser_result_{tag}.txt, browser_sdp_{tag}.txt, go2rtc_log_{tag}_v1.9.14.txt")


if __name__ == "__main__":
    main()
