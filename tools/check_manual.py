# -*- coding: utf-8 -*-
"""Проверка ручного управления Creality (K1 / K1C / K1 Max / Ender-3 V3 KE), стоковая прошивка.

Хоуминг, движение, нагрев сопла, выдавить/втянуть 5 мм. Только на СВОБОДНОМ принтере с пустым столом,
каждый шаг спрашивает разрешение. Ctrl+C = остудить сопло и остановиться.
Команды отправляются через {"method":"set","params":{"gcodeCmd": "..."}} — так делает и интеграция ha_creality_ws.
"""
import datetime
import json
import os
import threading
import time
import warnings

warnings.filterwarnings("ignore")
log, raw = [], []


def out(s=""):
    print(s)
    log.append(str(s))


def yes(q):
    return input(f"\n{q} (да/нет): ").strip().lower() in ("да", "д", "y", "yes", "lf")


# ---------------- ручное управление ----------------
class Printer:
    def __init__(self, ip):
        from websockets.sync.client import connect
        self.ws = connect(f"ws://{ip}:9999", open_timeout=5, ping_interval=None, close_timeout=2, proxy=None)
        self.state = {}
        self.alive = True
        threading.Thread(target=self._rx, daemon=True).start()

    def _rx(self):
        while self.alive:
            try:
                msg = self.ws.recv()
            except Exception:
                self.alive = False
                break
            if msg == "ok":
                continue
            raw.append(msg if isinstance(msg, str) else repr(msg))
            try:
                d = json.loads(msg)
            except (ValueError, TypeError):
                continue
            if isinstance(d, dict):
                if d.get("ModeCode") == "heart_beat":
                    try:
                        self.ws.send("ok")
                    except Exception:
                        pass
                elif "retGcodeFileInfo" not in d and "historyList" not in d:
                    self.state.update(d)

    def set(self, **params):
        frame = json.dumps({"method": "set", "params": params})
        log.append(f">> {frame}")
        self.ws.send(frame)

    def g(self, *lines):
        for ln in lines:
            out(f"   G-code: {ln}")
            self.set(gcodeCmd=ln)
            time.sleep(0.4)

    def num(self, k):
        try:
            return float(self.state.get(k, 0))
        except (TypeError, ValueError):
            return 0.0

    def line(self):
        s = self.state
        return (f"state={s.get('state')} dev={s.get('deviceState')} сопло {self.num('nozzleTemp'):.0f}/{self.num('targetNozzleTemp'):.0f}° "
                f"стол {self.num('bedTemp0'):.0f}° хоуминг {s.get('autohome')} позиция {s.get('curPosition')}")

    def watch(self, sec, every=2):
        end = time.time() + sec
        while time.time() < end:
            out(f"   {datetime.datetime.now():%H:%M:%S}  {self.line()}")
            time.sleep(every)


def manual_part(ip):
    out("\n=== Ручное управление ===")
    p = Printer(ip)
    time.sleep(3)
    out(f"Сейчас: {p.line()}")
    if not p.state:
        out("✗ Принтер не прислал своё состояние — ничего не трогаю.")
        return
    # свободен = не занят заданием и не стоит на паузе (0/4 — ожидание, 2 — печать завершена)
    if str(p.state.get("deviceState")) == "1" or str(p.state.get("state", "0")) not in ("0", "2", "4"):
        out("✗ Принтер занят заданием — ручное управление проверяем только на свободном принтере.")
        return
    if not yes("Принтер свободен, на столе НИЧЕГО нет, пластик заправлен. Начинаем?"):
        out("Проверка отменена.")
        return
    homed = False
    try:
        if yes("Шаг 1: хоуминг всех осей (G28)?"):
            p.g("G28")
            p.watch(40, 4)
            homed = yes("Принтер сделал хоуминг и остановился?")
            out(f"   Пользователь: хоуминг прошёл = {'да' if homed else 'нет'}")
        if not homed:
            out("   Без хоуминга голову не двигаю: принтер не знает, где она. Шаг 2 пропущен.")
        elif yes("Шаг 2: сдвинуть голову: стол и сопло разойдутся на 10 мм, затем X и Y на 20 мм?"):
            before = p.state.get("curPosition")
            p.g("G91", "G1 Z10 F600", "G1 X20 Y20 F3000", "G90")
            p.watch(8, 2)
            out(f"   позиция была {before} → стала {p.state.get('curPosition')}")
            out(f"   Пользователь: двигался = {input('Голова сдвинулась? (да/нет): ').strip()}")
        if yes("Шаг 3: нагреть сопло до 230° (стол не греется)?"):
            p.set(nozzleTempControl=230)                       # «родная» команда Creality
            time.sleep(3)
            native = p.num("targetNozzleTemp") >= 229
            out(f"   родная команда nozzleTempControl: {'✓ работает' if native else '✗ не сработала, пробую G-code'}")
            if not native:
                p.g("M104 S230")
                time.sleep(3)
                out(f"   G-code M104: {'✓ работает' if p.num('targetNozzleTemp') >= 229 else '✗ не сработал'}")
            t0 = time.time()
            while p.alive and p.num("targetNozzleTemp") >= 229 and time.time() - t0 < 240 and p.num("nozzleTemp") < 225:
                out(f"   {datetime.datetime.now():%H:%M:%S}  {p.line()}")
                time.sleep(5)
            out(f"   сопло {p.num('nozzleTemp'):.0f}°")
            if p.num("nozzleTemp") >= 220 and yes("Шаг 4: выдавить 5 мм пластика, затем втянуть 5 мм?"):
                p.g("M83", "G1 E5 F300")
                time.sleep(3)
                out(f"   Пользователь: выдавил = {input('Из сопла вышел пластик? (да/нет): ').strip()}")
                p.g("G1 E-5 F1800")
                time.sleep(2)
                out(f"   Пользователь: втянул = {input('Пруток втянулся (перестал течь)? (да/нет): ').strip()}")
    except KeyboardInterrupt:
        out("\nCtrl+C — останавливаюсь")
    finally:
        out("Остужаю сопло")
        try:
            p.set(nozzleTempControl=0)
            p.g("M104 S0", "G90")
            time.sleep(2)
            out(f"   цель сопла теперь {p.num('targetNozzleTemp'):.0f}°")
        except Exception as e:
            out(f"   ✗ не удалось отправить: {e}. Выключите нагрев на экране принтера!")
        p.alive = False


def main():
    last = "last_ip.txt"
    default = open(last).read().strip() if os.path.exists(last) else ""
    ip = input(f"IP принтера{f' [{default}]' if default else ''}: ").strip() or default
    open(last, "w").write(ip)
    tag = ip.replace(".", "_")
    out(f"{datetime.datetime.now():%Y-%m-%d %H:%M}  Принтер: {ip}")
    try:
        manual_part(ip)
    except Exception as e:
        out(f"✗ Ошибка: {type(e).__name__}: {e}")
    finally:
        open(f"manual_result_{tag}.txt", "w", encoding="utf-8").write("\n".join(log))
        open(f"manual_raw_{tag}.txt", "w", encoding="utf-8").write("\n".join(raw))
        print(f"\nГотово. Пришлите manual_result_{tag}.txt.")


if __name__ == "__main__":
    main()
