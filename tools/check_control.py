# -*- coding: utf-8 -*-
"""Этап 0 / шаг 3: проверка УПРАВЛЕНИЯ Creality (Ender-3 V3 KE / K1C) по стоковому протоколу.
Каждый шаг спрашивает разрешение. Ctrl+C во время печатного теста = команда СТОП."""
import json, sys, time, threading, urllib.request, uuid, os, datetime, warnings
warnings.filterwarnings("ignore")

GCODE_DIR = "/usr/data/printer_data/gcodes"
TEST_FILE = "test_gcode_no_plastic.gcode"
log = []
def out(s=""):
    print(s); log.append(s)

class Printer:
    def __init__(self, ip):
        self.ip = ip
        self.state = {}
        self.files = []
        self.raw = []
        self.history = None
        self._connect()

    def _connect(self):
        from websockets.sync.client import connect
        # Принтер не отвечает на служебные ping'и WebSocket — отключаем их,
        # иначе библиотека сама рвёт связь через ~20 секунд тишины.
        self.ws = connect(f"ws://{self.ip}:9999", open_timeout=5,
                          ping_interval=None, close_timeout=2)
        self.alive = True
        threading.Thread(target=self._rx, args=(self.ws,), daemon=True).start()

    def _rx(self, ws):
        while self.alive and ws is self.ws:
            try:
                msg = ws.recv()
            except Exception:
                self.alive = False
                break
            if msg == "ok":
                continue
            self.raw.append(msg if isinstance(msg, str) else repr(msg))
            try:
                d = json.loads(msg)
            except (ValueError, TypeError):
                continue
            if not isinstance(d, dict):
                continue
            if d.get("ModeCode") == "heart_beat":
                try: self.ws.send("ok")
                except Exception: pass
                continue
            if "retGcodeFileInfo2" in d:          # формат K1 / K2
                v = d["retGcodeFileInfo2"]
                if isinstance(v, list):
                    self.files.extend(v)
                continue
            if "retGcodeFileInfo" in d:           # формат Ender-3 V3 KE: "папка:имя:размер:...;"
                info = d["retGcodeFileInfo"]
                txt = info.get("fileInfo", "") if isinstance(info, dict) else ""
                for rec in filter(None, txt.split(";")):
                    parts = rec.split(":")
                    if len(parts) >= 2:
                        self.files.append({"name": parts[1], "path": parts[0]})
                continue
            if "historyList" in d:                # история печати — сохраняем, но не смешиваем со статусом
                self.history = d
                continue
            self.state.update(d)

    def send(self, method, **params):
        frame = json.dumps({"method": method, "params": params})
        log.append(f">> {frame}")
        for attempt in (1, 2):
            try:
                self.ws.send(frame)
                return
            except Exception as e:
                if attempt == 2:
                    raise
                out(f"   (связь прервалась: {type(e).__name__}, переподключаюсь...)")
                try: self.ws.close()
                except Exception: pass
                self._connect()
                time.sleep(2)

    def status_line(self):
        s = self.state
        def f(k):
            try: return f"{float(s.get(k, 0)):.0f}"
            except (TypeError, ValueError): return "?"
        return (f"state={s.get('state')} deviceState={s.get('deviceState')} "
                f"сопло {f('nozzleTemp')}/{f('targetNozzleTemp')}° стол {f('bedTemp0')}/{f('targetBedTemp0')}° "
                f"прогресс {s.get('printProgress')}% файл '{s.get('printFileName') or '-'}'")

    def close(self):
        self.alive = False
        try: self.ws.close()
        except Exception: pass

def ask(q):
    return input(f"\n{q} (да/нет): ").strip().lower() in ("да", "д", "y", "yes", "lf")

def watch(p, seconds, every=5):
    end = time.time() + seconds
    while time.time() < end:
        out(f"   {datetime.datetime.now():%H:%M:%S}  {p.status_line()}")
        time.sleep(min(every, max(0.1, end - time.time())))

def http_info(ip):
    out("--- Шаг 0: информация о принтере (http://IP/info) ---")
    try:
        with urllib.request.urlopen(f"http://{ip}/info", timeout=4) as r:
            out("✓ " + r.read().decode("utf-8", "ignore")[:300])
    except Exception as e:
        out(f"✗ /info не ответил ({type(e).__name__}) — не страшно.")

def step_light(p):
    out("\n--- Шаг 1: подсветка ---")
    before = p.state.get("lightSw")
    out(f"Сейчас подсветка: {'вкл' if before == 1 else 'выкл' if before == 0 else before}")
    new = 0 if before == 1 else 1
    p.send("set", lightSw=new); out(f"Отправил: {'выключить' if new == 0 else 'включить'}. Смотрите на принтер 3 секунды...")
    time.sleep(3)
    out(f"Принтер сообщает lightSw = {p.state.get('lightSw')}  {'✓' if p.state.get('lightSw') == new else '(не обновилось)'}")
    p.send("set", lightSw=before if before in (0, 1) else 1); time.sleep(2)
    out(f"Вернул как было. lightSw = {p.state.get('lightSw')}")
    ok = input("Подсветка реально мигнула? (да/нет): ").strip().lower()
    out(f"Пользователь: подсветка мигнула = {ok}")

def step_files(p, quiet=False):
    p.files.clear()
    p.send("get", reqGcodeFile=1)
    time.sleep(5)
    names = []
    for item in p.files:
        if isinstance(item, dict):
            n = item.get("name") or item.get("fileName") or os.path.basename(str(item.get("path", "")))
            if n and n not in names: names.append(n)
    if not quiet:
        out("\n--- Шаг 2: файлы на принтере ---")
        if not names:
            out("✗ Список не пришёл (или файлов нет).")
            if p.files: out(f"   сырые данные: {str(p.files[:2])[:300]}")
        else:
            out(f"✓ Файлов: {len(names)}. Первые:")
            for n in names[:15]: out(f"   • {n}")
    return names

def upload(ip, path):
    name = os.path.basename(path)
    data = open(path, "rb").read()
    b = uuid.uuid4().hex
    body = (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
            f"Content-Type: application/octet-stream\r\n\r\n").encode() + data + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(f"http://{ip}/upload/{name}", data=body, method="POST",
                                 headers={"Content-Type": f"multipart/form-data; boundary={b}"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.status, r.read().decode("utf-8", "ignore")[:200]

def step_print(p):
    out("\n--- Шаг 3: загрузка файла и тест печати (БЕЗ пластика) ---")
    out("Тест: хоуминг, нагрев СОПЛА до 190° (стол не греется), подъём головы, 2 мин ожидания, остывание.")
    out("Во время ожидания скрипт сам сделает: ПАУЗА → ПРОДОЛЖИТЬ → СТОП.")
    out("Возможно выдавится капля пластика из горячего сопла — это нормально.")
    if not ask("Принтер свободен, на столе НИЧЕГО нет, можно двигать оси и греть сопло?"):
        out("Шаг 3 пропущен."); return
    try:
        code, txt = upload(p.ip, TEST_FILE)
        out(f"Загрузка: HTTP {code} {txt}")
    except Exception as e:
        out(f"✗ Загрузка не удалась: {type(e).__name__}: {e}"); return
    names = step_files(p, quiet=True)
    out(f"{'✓' if TEST_FILE in names else '?'} Файл {'есть' if TEST_FILE in names else 'не виден'} в списке принтера")
    if not ask("Запустить тест?"):
        out("Запуск пропущен."); return
    # Сначала отдельно просим не делать автокалибровку перед печатью (K1C её иначе запускает)
    p.send("set", enableSelfTest=0); time.sleep(1.5)
    p.send("set", opGcodeFile=f"printprt:{GCODE_DIR}/{TEST_FILE}")
    out("▶ Запуск отправлен. Жду, пока принтер закончит свою подготовку и нагреет сопло (до 8 мин).")
    out("   Ctrl+C = СТОП.  Пауза будет отправлена только когда принтер реально начнёт выполнять файл.")
    try:
        t0, seen_selftest = time.time(), False
        while time.time() - t0 < 480:
            watch(p, 5)
            s = p.state
            wst = s.get("withSelfTest", 0)
            if wst not in (0, 100):
                seen_selftest = True
            try:
                hot = float(s.get("nozzleTemp", 0)) >= 185 and int(float(s.get("targetNozzleTemp", 0))) == 190
            except (TypeError, ValueError):
                hot = False
            ready = s.get("state") in (1, 0) and wst in (0, 100) and hot
            if ready:
                out(f"   ✓ Принтер выполняет наш файл{' (после своей подготовки)' if seen_selftest else ''}")
                break
            if wst not in (0, 100):
                out(f"   … идёт подготовка принтера (этап {wst})")
        else:
            out("   ✗ Не дождался начала выполнения файла — отправляю СТОП")
            p.send("set", stop=1); watch(p, 10); return
        out("⏸ ПАУЗА"); p.send("set", pause=1); watch(p, 25)
        out(f"   {'✓ пауза подтверждена (state=5)' if p.state.get('state') == 5 else '? принтер не сообщил о паузе'}")
        out("▶ ПРОДОЛЖИТЬ"); p.send("set", pause=0); watch(p, 25)
        out(f"   {'✓ продолжает' if p.state.get('state') != 5 else '? всё ещё на паузе'}")
        out("⏹ СТОП"); p.send("set", stop=1); watch(p, 15)
    except KeyboardInterrupt:
        out("\n⏹ Ctrl+C — отправляю СТОП"); p.send("set", stop=1); time.sleep(3)
    q = input("\nЧто вы видели на принтере? (коротко, Enter — пропустить): ").strip()
    out(f"Пользователь: {q}")

def main():
    last = "last_ip.txt"
    default = open(last).read().strip() if os.path.exists(last) else ""
    ip = input(f"IP принтера{f' [{default}]' if default else ''}: ").strip() or default
    open(last, "w").write(ip)
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  Принтер: {ip}")
    http_info(ip)
    try:
        p = Printer(ip)
    except Exception as e:
        out(f"✗ Нет подключения к :9999 — {e}"); return finish(ip)
    time.sleep(3)
    out(f"✓ Подключён. {p.status_line()}")
    try:
        if ask("Шаг 1: мигнуть подсветкой?"): step_light(p)
        if ask("Шаг 2: получить список файлов?"): step_files(p)
        step_print(p)
    finally:
        p.close()
        with open(f"control_raw_{ip.replace('.', '_')}.txt", "w", encoding="utf-8") as fh:
            fh.write("\n".join(p.raw))
        finish(ip)

def finish(ip):
    name = f"control_result_{ip.replace('.', '_')}.txt"
    with open(name, "w", encoding="utf-8") as fh: fh.write("\n".join(log))
    print(f"\nГотово. Пришлите файлы {name} и control_raw_....txt")

if __name__ == "__main__":
    main()
