# -*- coding: utf-8 -*-
"""Этап 0 / Anycubic Kobra 3 Max (штатный LAN-режим, без прошивки).
Шаги: вход (рукопожатие) → чтение статуса/ACE → подсветка → список файлов → тестовая ЗАГРУЗКА файла (без запуска).
Протокол по открытым описаниям: anycubic-lan (MIT), kobra-connect (Apache-2.0).
Пароли и ключи принтера НЕ сохраняются в файлы — в логе они вырезаны."""
import json, time, uuid, random, string, hashlib, base64, re, ssl, os, tempfile, threading, datetime, warnings
import socket, concurrent.futures
import urllib.request, urllib.parse
warnings.filterwarnings("ignore")

PREFIX = "anycubic/anycubicCloud/v1"
log, raw = [], []
SECRETS = []
def redact(s):
    for x in SECRETS:
        if x and len(x) >= 6: s = s.replace(x, "***")
    return re.sub(r"(gcode_upload\?s=)[A-Za-z0-9]+", r"\1***", s)
def out(s=""):
    print(s); log.append(redact(str(s)))

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # мимо системного прокси

def with_host(url, ip):
    """Принтер мог запомнить адрес из прежней сети — подставляем тот, по которому он отвечает сейчас."""
    u = urllib.parse.urlsplit(url)
    if not u.hostname or u.hostname == ip: return url
    out(f"  (принтер назвал старый адрес {u.hostname}, использую {ip})")
    return u._replace(netloc=ip + (f":{u.port}" if u.port else "")).geturl()

def find_kobra():
    """Ищет порт 18910 (LAN-режим Anycubic) в сетях компьютера: хот-спот, Wi-Fi, кабель."""
    ips = set()
    try: ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError: pass
    nets = sorted({i.rsplit(".", 1)[0] for i in ips if not i.startswith(("127.", "169.254."))} | {"192.168.137"})
    print("Ищу Kobra в сетях: " + ", ".join(n + ".x" for n in nets))
    def ok(ip):
        try:
            with socket.create_connection((ip, 18910), timeout=1.5): return ip
        except OSError: return None
    with concurrent.futures.ThreadPoolExecutor(128) as ex:
        return [r for r in ex.map(ok, [f"{n}.{i}" for n in nets for i in range(1, 255)]) if r]

def http_json(method, url, timeout=10):
    req = urllib.request.Request(url, method=method)
    if method == "POST": req.add_header("Content-Type", "application/json")
    with OPENER.open(req, timeout=timeout) as r:
        return json.loads(r.read())

def handshake(ip):
    out("--- Шаг 0: вход в принтер (LAN-рукопожатие) ---")
    info = http_json("GET", f"http://{ip}:18910/info")
    SECRETS.append(info.get("token", ""))
    out(f"Модель: {info.get('modelName')}  modelId: {info.get('modelId')}  режим: {info.get('ctrlType')}")
    if info.get("ctrlType") != "lan":
        out("✗ Принтер в ОБЛАЧНОМ режиме. Включите на принтере: Настройки → Сеть → LAN-режим, перезагрузите принтер.")
        return None, info
    token, ctrl_url = info["token"], with_host(info["ctrlInfoUrl"], ip)
    ts = int(time.time() * 1000)
    nonce = "".join(random.choices(string.ascii_letters + string.digits, k=6))
    keyed = hashlib.md5(token[:16].encode()).hexdigest()
    sign = hashlib.md5((keyed + str(ts) + nonce).encode()).hexdigest()
    did = "".join(random.choices(string.ascii_uppercase + string.digits, k=32))
    q = urllib.parse.urlencode({"ts": ts, "nonce": nonce, "sign": sign, "did": did})
    ctrl = http_json("POST", f"{ctrl_url}?{q}")
    if ctrl.get("code") != 200:
        out(f"✗ Принтер отказал во входе: {ctrl.get('code')} {ctrl.get('message')}"); return None, info
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.primitives.padding import PKCS7
    iv = ctrl["data"]["token"].encode()[:16].ljust(16, b"\0")
    dec = Cipher(algorithms.AES(token[16:32].encode()), modes.CBC(iv)).decryptor()
    padded = dec.update(base64.b64decode(ctrl["data"]["info"])) + dec.finalize()
    un = PKCS7(128).unpadder()
    creds = json.loads((un.update(padded) + un.finalize()).decode())
    for k in ("password", "username", "devicepk", "devicecrt"):
        SECRETS.append(creds.get(k, ""))
    m = re.match(r"mqtts?://([^:/]+)(?::(\d+))?", creds["broker"])
    creds["_host"], creds["_port"] = ip, int(m.group(2) or 9883)
    creds["_model"] = str(info["modelId"])
    out(f"✓ Вход выполнен. Брокер принтера: {creds['_host']}:{creds['_port']}")
    return creds, info

class Kobra:
    def __init__(self, creds):
        import paho.mqtt.client as mqtt
        self.c = creds
        self.reports = {}          # type -> последний data
        self.lock = threading.Lock()
        self.waiters = {}
        self.base_in = f"{PREFIX}/printer/public/{creds['_model']}/{creds['deviceId']}"
        self.base_out = f"{PREFIX}/web/printer/{creds['_model']}/{creds['deviceId']}"
        self.base_slicer = f"{PREFIX}/slicer/printer/{creds['_model']}/{creds['deviceId']}"
        self.cli = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="pc-" + uuid.uuid4().hex[:12])
        self.cli.username_pw_set(creds["username"], creds["password"])
        self._tmp = []
        cert = key = None
        if creds.get("devicecrt") and creds.get("devicepk"):
            for txt in (creds["devicecrt"], creds["devicepk"]):
                f = tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False); f.write(txt); f.close()
                self._tmp.append(f.name)
            cert, key = self._tmp
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
        if cert: ctx.load_cert_chain(cert, key)
        self.cli.tls_set_context(ctx)
        self.connected = threading.Event()
        self.cli.on_connect = self._on_connect
        self.cli.on_message = self._on_message
        self.cli.connect(creds["_host"], creds["_port"], keepalive=60)
        self.cli.loop_start()
        if not self.connected.wait(15):
            raise RuntimeError("MQTT: принтер не ответил за 15 сек")

    def _on_connect(self, cli, ud, flags, rc, props=None):
        if rc == 0:
            cli.subscribe(self.base_in + "/#")
            self.connected.set()
        else:
            out(f"✗ MQTT отказ: {rc}")

    def _on_message(self, cli, ud, msg):
        try:
            d = json.loads(msg.payload.decode("utf-8", "ignore"))
        except ValueError:
            return
        raw.append(redact(f"{msg.topic.replace(self.c['deviceId'], 'DEV')}  {json.dumps(d, ensure_ascii=False)}"))
        if not isinstance(d, dict) or not d.get("type"):
            return
        with self.lock:
            self.reports[d["type"]] = d
            ev = self.waiters.pop(d["type"], None)
        if ev: ev.set()

    def send(self, typ, action, data=None, slicer=False):
        body = {"type": typ, "action": action, "timestamp": int(time.time() * 1000),
                "msgid": str(uuid.uuid4()), "data": data}
        topic = f"{self.base_slicer if slicer else self.base_out}/{typ}"
        log.append(f">> {typ}/{action} {json.dumps(data, ensure_ascii=False)}")
        self.cli.publish(topic, json.dumps(body))

    def ask(self, typ, action="query", data=None, wait=6):
        ev = threading.Event()
        with self.lock:
            self.waiters[typ] = ev
        self.send(typ, action, data if data is not None else {})
        ev.wait(wait)
        return self.reports.get(typ)

    def close(self):
        try: self.cli.loop_stop(); self.cli.disconnect()
        except Exception: pass
        for f in self._tmp:
            try: os.unlink(f)
            except OSError: pass

def yes(q):
    return input(f"\n{q} (да/нет): ").strip().lower() in ("да", "д", "y", "yes", "lf")

def show_status(k):
    out("\n--- Шаг 1: статус ---")
    info = k.ask("info")
    if not info:
        out("✗ Принтер не прислал info"); return None
    d = info.get("data") or {}
    t = d.get("temp") or {}
    out(f"✓ {d.get('printerName')} | прошивка {d.get('version')} | состояние: {d.get('state')}")
    out(f"  Сопло {t.get('curr_nozzle_temp')}/{t.get('target_nozzle_temp')}°   Стол {t.get('curr_hotbed_temp')}/{t.get('target_hotbed_temp')}°")
    out(f"  Скорость: режим {d.get('print_speed_mode')}  вентилятор {d.get('fan_speed_pct')}%")
    proj = d.get("project")
    out(f"  Текущая печать: {(proj or {}).get('filename', '-') if proj else 'нет'}")
    if proj:
        out(f"    прогресс {proj.get('progress')}%  осталось {proj.get('remain_time')} мин  слой {proj.get('curr_layer')}/{proj.get('total_layers')}")
    url = (d.get("urls") or {}).get("fileUploadurl", "")
    if url: SECRETS.append(url.split("s=")[-1])
    out(f"  Камера: {'есть' if (d.get('urls') or {}).get('rtspUrl') else 'нет данных'}")
    box = k.ask("multiColorBox", "getInfo")
    boxes = ((box or {}).get("data") or {}).get("multi_color_box") or []
    if not boxes:
        out("  ACE: не ответил (или не подключён)")
    for b in boxes:
        ds = b.get("drying_status") or {}
        out(f"  ACE #{b.get('id')}: t={b.get('temp')}°  сушка={'вкл' if ds.get('status') else 'выкл'}  подаётся слот {b.get('loaded_slot')}")
        for s in b.get("slots") or []:
            c = s.get("color") or []
            empty = s.get("edit_status") == 2
            out(f"     слот {s.get('index', 0) + 1}: {'ПУСТО' if empty else s.get('type')} цвет RGB{tuple(c)} статус {s.get('status')}")
    return url

def step_light(k):
    out("\n--- Шаг 2: подсветка ---")
    r = k.ask("light")
    lights = ((r or {}).get("data") or {}).get("lights") or []
    out(f"Лампы принтера: {lights or 'не сообщил'}")
    if not lights:
        lights = [{"type": 3, "status": 1, "brightness": 100}]
    L = lights[0]
    t, st, br = L.get("type", 3), L.get("status", 1), L.get("brightness", 100) or 100
    k.send("light", "control", {"type": t, "status": 0 if st else 1, "brightness": 0 if st else 100})
    out(f"Отправил: {'выключить' if st else 'включить'} лампу type={t}. Смотрите 3 секунды...")
    time.sleep(3)
    k.send("light", "control", {"type": t, "status": st, "brightness": br if st else 0})
    time.sleep(2)
    out("Вернул как было.")
    out(f"Пользователь: подсветка мигнула = {input('Лампа мигнула? (да/нет): ').strip()}")

def step_files(k, quiet=False):
    r = k.ask("file", "listLocal", {"path": "/", "keyword": "", "page_num": 1, "page_size": 50}, wait=10)
    d = (r or {}).get("data") or {}
    recs = d.get("records") or d.get("file_list") or []
    names = [x.get("filename") for x in recs if isinstance(x, dict)]
    if not quiet:
        out("\n--- Шаг 3: файлы на принтере ---")
        if r and r.get("code") not in (None, 200):
            out(f"✗ Принтер ответил кодом {r.get('code')} {r.get('msg')}")
        if names:
            out(f"✓ Файлов: {len(names)}. Первые:")
            for n in names[:15]: out(f"   • {n}")
        else:
            out("✗ Список не пришёл")
    return names

def step_upload(k, url):
    out("\n--- Шаг 4: тестовая загрузка файла (печать НЕ запускается) ---")
    if not url:
        out("✗ Принтер не дал адрес для загрузки"); return
    path = "test_gcode_no_plastic.gcode"
    data = open(path, "rb").read()
    b = uuid.uuid4().hex
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    try:
        with OPENER.open(req, timeout=30) as r:
            out(f"Загрузка: HTTP {r.status} {r.read().decode('utf-8', 'ignore')[:200]}")
    except Exception as e:
        out(f"✗ Загрузка: {type(e).__name__}: {e}")
        if hasattr(e, "read"):
            try: out("   ответ: " + e.read().decode("utf-8", "ignore")[:200])
            except Exception: pass
    time.sleep(2)
    names = step_files(k, quiet=True)
    out(f"{'✓ Файл появился' if any(path in (n or '') for n in names) else '? Файла нет'} в списке принтера")

def main():
    last = "last_ip_anycubic.txt"
    ip = input("IP Kobra 3 Max с его экрана (или просто Enter — найду сам): ").strip()
    if not ip:
        found = find_kobra()
        if found: ip = found[0]
        else:
            print("Не нашёл Kobra. Проверьте, что она в сети Printers и включён LAN-режим.")
            ip = input("IP с экрана принтера: ").strip()
    open(last, "w").write(ip)
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  Принтер: {ip}")
    k = None
    try:
        creds, info = handshake(ip)
        if not creds: return
        k = Kobra(creds)
        out("✓ Подключился к принтеру (MQTT)")
        time.sleep(1)
        url = show_status(k)
        if url: url = with_host(url, ip)
        if yes("Шаг 2: мигнуть подсветкой?"): step_light(k)
        if yes("Шаг 3: получить список файлов?"): step_files(k)
        if yes("Шаг 4: загрузить на принтер маленький тестовый файл? (печать НЕ начнётся)"): step_upload(k, url)
    except Exception as e:
        out(f"✗ Ошибка: {type(e).__name__}: {e}")
    finally:
        if k: k.close()
        tag = ip.replace(".", "_")
        open(f"anycubic_result_{tag}.txt", "w", encoding="utf-8").write("\n".join(log))
        open(f"anycubic_raw_{tag}.txt", "w", encoding="utf-8").write("\n".join(raw))
        print(f"\nГотово. Пришлите файлы anycubic_result_{tag}.txt и anycubic_raw_{tag}.txt (пароли из них вырезаны).")

if __name__ == "__main__":
    main()
