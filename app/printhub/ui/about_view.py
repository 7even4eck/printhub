"""«О приложении»: всё, что нужно знать о PrintHub, в одном окне. Слева разделы, справа содержимое.

Новый раздел: строка в SECTIONS и метод с тем же именем, который возвращает список элементов.
"""
import asyncio
import json
import logging
import os
import urllib.request
import webbrowser
from datetime import datetime

import flet as ft

from .. import REPO, REPO_URL, VERSION, archive, looks, manual
from ..logs import export_logs
from ..paths import data_dir, is_portable, real
from . import theme as T
from .logo import logo
from .ember_vault import Vault
from .ember_words import INSIDE
from .helper import Helper
from .look_view import LookView
from .mascot import MOODS

log = logging.getLogger("printhub.ui")
STAGE = "#3D403F"          # тёмная плашка в любой теме: светлые слова читаются и поверх рисунка
SECTIONS = {"main": ("О программе", ft.Icons.INFO_OUTLINE), "use": ("Как пользоваться", ft.Icons.TOUCH_APP_OUTLINED),
            "look": ("Своё оформление", ft.Icons.PALETTE_OUTLINED), "net": ("Принтеры и сеть", ft.Icons.WIFI_ROUNDED), "help": ("Если что-то не так", ft.Icons.HEALING_OUTLINED)}


class AboutView:
    def __init__(self, app, section="main"):
        self.app, self.page, self.p, self.now = app, app.page, app.pal, section

    def open(self):
        p, (w, h) = self.p, self.app.win
        self.narrow = w < 820
        self.width = min(900, w - 90)
        self.room = self.width - 10 - (0 if self.narrow else 251)            # ширина содержимого
        height = max(300, min(660, h - 170))
        self.nav = ft.Row(wrap=True, spacing=4, run_spacing=4) if self.narrow else ft.Column(spacing=4, width=210)
        self.body = ft.Column(spacing=14, scroll=ft.ScrollMode.AUTO, expand=True)
        inside = ft.Container(self.body, expand=True, padding=ft.Padding(0, 0, 10, 0))
        content = ft.Column([self.nav, ft.Divider(height=1), inside], width=self.width, height=height, spacing=12) if self.narrow else \
            ft.Row([self.nav, ft.Container(width=1, bgcolor=p["edge"], height=height), inside], width=self.width, height=height, spacing=20, vertical_alignment=ft.CrossAxisAlignment.START)
        dlg = self.app._dialog("О приложении", content, [])
        dlg.title.expand = True
        dlg.title = ft.Row([dlg.title, ft.IconButton(ft.Icons.CLOSE_ROUNDED, icon_color=p["muted"], tooltip="Закрыть", on_click=lambda e: self.app.close())], width=self.width)
        # помощник живёт под разделами, если окну хватает высоты
        self.helper = None
        self.app.guest = None
        if not self.narrow and height >= 460 and self.app._mascot(10, p["pill"]):
            self.helper = Helper(self.app, 200, p["glass_solid"])
            self.app.guest = self.helper.pet
            self.nav.height = height
            content.controls[0] = self.nav
            dlg.content = ft.GestureDetector(content, hover_interval=60, on_hover=lambda e: self._look(e.local_position.x, e.local_position.y, height))
        self.taps = 0
        self.fill()
        if self.helper:
            self.app.guest = self.helper.pet
        self.page.show_dialog(dlg)
        if self.helper:
            self.helper.start(self.now)

    def poke(self, _=None):
        """Нажали на маскота."""
        self.taps += 1
        if self.app.door.here and self.taps == 18:
            self.page.run_task(self.app.door.confess)
            if self.helper:
                self.helper.say(text=INSIDE)
            return
        if self.helper:
            self.helper.poke()
        elif self.app.guest:
            pet = self.app.guest
            pet.mood = list(MOODS)[(list(MOODS).index(pet.mood) + 1) % len(MOODS)]

    def secret(self, _=None):
        if self.app.door.here:
            Vault(self.app).open()

    def go(self, section):
        self.now = section
        self.body.controls = []                    # новый раздел открывается с начала, а не с места прокрутки старого
        if self.helper:
            self.helper.moving = True              # пока переходит на другое место, старый рисунок уже снят, а новый ещё не стоит
        self.page.update()
        self.fill()
        self.page.update()
        if self.helper:
            self.app.guest, self.helper.moving = self.helper.pet, False
            self.helper.say(section)

    def _look(self, x, y, height):
        """Мышка в окне → куда смотреть. Глаза там, где сейчас помощник."""
        self.helper.look(x - (self.width - 160), y - 74) if self.helper.stage else self.helper.look(x - 92, y - (height - 95))

    @property
    def wide(self):
        """Плашка с логотипом просторная: есть где раскинуться."""
        return self.app.door.here and self.room >= 500

    def fill(self):
        p = self.p
        if not self.helper:
            self.app.guest = None
        self.nav.controls = [ft.Container(
            ft.Row([ft.Icon(icon, size=20, color="#FFFFFF" if k == self.now else p["muted"]),
                    ft.Text(name, size=14, color="#FFFFFF" if k == self.now else p["text"], font_family=p["font_b"] if k == self.now else p["font"], no_wrap=True)], spacing=10, tight=self.narrow),
            padding=ft.Padding(12, 10, 12, 10), border_radius=min(10, p["radius"]), bgcolor=T.GREEN if k == self.now else None, ink=True, on_click=lambda e, k=k: self.go(k))
            for k, (name, icon) in SECTIONS.items()]
        stage = self.now == "main" and self.wide
        if self.helper:
            if stage:
                self.helper.settle((self.app._mascot(640, STAGE, "work", True), 178))
            elif self.helper.stage:
                self.helper.settle(None)
            self.helper.face.on_click, self.helper.face.on_long_press = self.poke, self.secret
            if not stage:
                self.nav.controls += [ft.Container(expand=True), self.helper.root]
        self.body.controls = getattr(self, self.now)()

    # ---------- кирпичики ----------
    def h(self, text):
        return ft.Text(text, size=18, font_family=self.p["font_b"], color=self.p["text"])

    def t(self, text, size=14, soft=True):
        return ft.Text(text, size=size, color=self.p["muted"] if soft else self.p["text"], selectable=True)

    def card(self, controls, **k):
        return ft.Container(ft.Column(controls, spacing=8, tight=True), padding=16, bgcolor=self.p["pill"], border_radius=min(14, self.p["radius"] + 4), **k)

    def step(self, n, title, text):
        p = self.p
        return ft.Row([ft.Container(ft.Text(str(n), size=15, color="#FFFFFF", font_family=p["font_b"]), width=30, height=30, border_radius=15, bgcolor=T.GREEN, alignment=ft.Alignment.CENTER),
                       ft.Column([ft.Text(title, size=15, color=p["text"], font_family=p["font_b"]), self.t(text)], spacing=2, expand=True)],
                      spacing=12, vertical_alignment=ft.CrossAxisAlignment.START)

    def line(self, icon, title, text, color=None):
        p = self.p
        return ft.Row([ft.Container(ft.Icon(icon, size=22, color=color or p["text"]), width=30, alignment=ft.Alignment.TOP_CENTER),
                       ft.Column([ft.Text(title, size=15, color=p["text"], font_family=p["font_b"]), self.t(text)], spacing=1, expand=True)],
                      spacing=12, vertical_alignment=ft.CrossAxisAlignment.START)

    def pairs(self, rows, wide=130):
        """Таблица «что — за что отвечает». Первым может стоять образец цвета."""
        p, out = self.p, []
        for color, name, text in rows:
            dot = [ft.Container(width=22, height=22, border_radius=6, bgcolor=color, border=ft.Border.all(1, p["muted"]))] if color else []
            out.append(ft.Row([*dot, ft.Text(name, size=14, color=p["text"], font_family=p["font_b"], width=wide), ft.Container(self.t(text), expand=True)], spacing=10,
                              vertical_alignment=ft.CrossAxisAlignment.START))
        return ft.Column(out, spacing=7, tight=True)

    # ---------- О программе ----------
    def main(self):
        p, app = self.p, self.app
        state = ft.Text("", size=13, color=p["muted"], visible=False)

        async def check(_):
            state.value, state.visible = "Проверяю…", True
            self.page.update()

            def get():
                req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest", headers={"Accept": "application/vnd.github+json", "User-Agent": "PrintHub"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    return json.loads(r.read())
            try:
                tag = str((await asyncio.to_thread(get)).get("tag_name", "")).lstrip("v")
                state.value = f"Есть новая версия {tag}! Откройте страницу проекта → Releases." if tag and tag != VERSION else "У вас последняя версия."
            except Exception as ex:
                state.value = "Готовых сборок на GitHub пока нет. Обновляйтесь файлом update_printhub.bat." if "404" in str(ex) else f"Не удалось проверить: {ex}"
            self.page.update()

        if self.wide:
            return [self._stage(), *self._main_rest(check, state)]
        pet = None
        if not self.helper:                                    # окно маленькое: маскот по-старому, рядом с логотипом
            pet = app.guest = app._mascot(210, p["pill"], "happy")
        words = ft.Column([logo(p, p["pill"], 64), ft.Text(f"Версия {VERSION}" + (" · портативная" if is_portable() else ""), size=20, color=p["text"], font_family=p["font_b"]),
                           self.t("Одно окно для всех 3D-принтеров в локальной сети. Без облака и без замены прошивки.")], spacing=12, expand=True, alignment=ft.MainAxisAlignment.CENTER)
        hero = ft.Container(ft.Row([words] + ([ft.Container(pet.root, on_click=self.poke, on_long_press=self.secret, tooltip=pet.name)] if pet else []), spacing=16), padding=20, bgcolor=p["pill"],
                            border_radius=min(18, p["radius"] + 6))
        return [hero, *self._main_rest(check, state)]

    def _stage(self):
        """Плашка с логотипом, на которой она полулежит во всю ширину. Низ рисунка уходит за край, слова поверх."""
        p, helper = self.p, self.helper
        pet = helper.pet if helper else self.app._mascot(640, STAGE, "work", True)
        if not helper:
            self.app.guest = pet
        touch = helper.face if helper else ft.Container(on_click=self.poke, on_long_press=self.secret)
        touch.width, touch.top, touch.bottom, touch.right = 290, 0, 0, 0
        words = ft.Column([logo(p, STAGE, 64), ft.Text(f"Версия {VERSION}" + (" · портативная" if is_portable() else ""), size=20, color="#F2F1EB", font_family=p["font_b"]),
                           ft.Text("Одно окно для всех 3D-принтеров в локальной сети. Без облака и без замены прошивки.", size=14, color="#DDE0E6", width=300)], spacing=12, tight=True)
        veil = ft.LinearGradient([ft.Colors.with_opacity(0.4, STAGE), ft.Colors.with_opacity(0.22, STAGE), ft.Colors.with_opacity(0, STAGE)], stops=[0, 0.4, 0.62])
        layers = [ft.Container(pet.root, right=0, top=0), ft.Container(gradient=veil, left=0, top=0, bottom=0, width=self.room), ft.Container(words, left=20, top=20), touch]
        if helper:
            layers.append(ft.Container(helper.root, right=250, top=14))
        return ft.Container(ft.Stack(layers, clip_behavior=ft.ClipBehavior.HARD_EDGE), height=pet.high, bgcolor=STAGE, border_radius=min(18, p["radius"] + 6), clip_behavior=ft.ClipBehavior.ANTI_ALIAS)

    def _main_rest(self, check, state):
        return [ft.Row([ft.FilledButton("Проверить обновления", icon=ft.Icons.SYSTEM_UPDATE, on_click=check),
                        ft.OutlinedButton("Страница на GitHub", icon=ft.Icons.OPEN_IN_NEW, on_click=lambda _: webbrowser.open(REPO_URL))], wrap=True, spacing=10), state,
                self.h("Как обновиться"),
                self.t("Закройте PrintHub, запустите update_printhub.bat, потом start_printhub.bat. Принтеры и настройки останутся."),
                self.h("Кто сделал"),
                self.pairs([(None, "7even4eck", "идея, решения, проверка на настоящих принтерах"), (None, "Claude (Anthropic)", "код, рисунки, разбор протоколов")], 150),
                self.t("Проект открытый, лицензия MIT: пользуйтесь и дорабатывайте свободно. Протоколы разобраны с опорой на ha_creality_ws, kobra-connect, anycubic-lan и Rinkhals. Спасибо их авторам!"),
                self.h("Где лежат ваши данные"), self.t(str(real(data_dir()))),
                self.t("Настройки, свои оформления и логи хранятся только на этом компьютере. Чтобы носить программу на флешке, создайте рядом со start_printhub.bat пустой файл portable.txt.")]

    # ---------- Как пользоваться ----------
    def use(self):
        s, p = self.app.cfg.settings, self.p
        I = ft.Icons
        return [self.h("Первые шаги"),
                self.step(1, "Добавьте принтер", "Плюсик вверху. PrintHub сам обойдёт сеть. Не нашёлся? Введите IP: он есть на экране принтера, Настройки → Сеть."),
                self.step(2, "Дайте имя и место", "Наведите мышку на карточку и нажмите карандаш. Там же выбирается цвет пластика, им красится деталь на карточке."),
                self.step(3, "Напечатайте", "Нажмите на карточку, потом зелёный значок со стрелкой вверх: он загрузит файл с компьютера и спросит, начинать ли печать."),
                self.h("Что значат цвета"),
                self.pairs([("#17703A", "Зелёная карточка", f"стол остыл до {s.ready_temp}°, деталь можно снимать"), (p["warm"], "Оранжевый", "нагрев, остывание или пауза"),
                            (p["bad"], "Красный", "ошибка или нет связи")], 150),
                self.h("Полезно знать"),
                self.line(I.MOUSE_OUTLINED, "Задержите мышку", "На карточке появятся файл, слой и температуры, на имени файла картинка модели, на любом значке подсказка."),
                self.line(I.FOLDER_OUTLINED, "Файлы на принтере", "В окне принтера: стрелка вниз копирует файл на компьютер, треугольник запускает печать. Anycubic свои файлы по сети не отдаёт."),
                self.line(I.VIEW_IN_AR_OUTLINED, "«Размотка»", "Модель из G-code. Нажмите на помощника вверху главного экрана, выберите файл, и он соберёт деталь обратно: STEP для CAD, STL или 3MF для слайсера."),
                self.line(I.SAVE_OUTLINED, "Копии файлов", f"Пока принтер свободен, PrintHub сам копирует его файлы в папку «{archive.NAME}» рядом с программой. Выключить можно в настройках."),
                self.line(I.CHECK_ROUNDED, "«Деталь снята»", "Нажмите, когда забрали деталь: принтер снова станет свободным."),
                self.line(I.SORT_ROUNDED, "Порядок", "Слева главное, справа что внутри. Второе нажатие переворачивает. «Свой порядок» включает перетаскивание карточек."),
                self.line(I.OPEN_WITH_ROUNDED, "Управление", f"Оси, нагрев, обдув, замена пластика. Двигаться можно только на свободном принтере. Забытый нагрев выключится сам через {manual.AUTO_OFF // 60} минут."),
                self.line(I.EXTENSION_OUTLINED, "Модули", "Камера и лампа обычно находятся сами. Свою можно добавить по адресу в окне принтера."),
                self.line(I.WATCH_LATER_OUTLINED, "Работа в фоне", "Крестик может прятать окно к часам, PrintHub продолжит следить. Правая кнопка по значку: пауза, свет, камера и «Не беспокоить»."),
                self.line(I.NOTIFICATIONS_OUTLINED, "Уведомления", "Каждое включается отдельно в настройках. Нажатие на уведомление открывает нужный принтер.")]

    # ---------- Своё оформление ----------
    def look(self):
        p, app = self.p, self.app

        def edit(name):
            def go(_):
                app.close()
                view = LookView(app)
                view.section()
                getattr(view, name)()
            return go

        async def load():
            view = LookView(app)
            view.section()
            await view.load()

        def copy(text):
            async def go():
                try:
                    await app.clipboard.set(text)
                    app.toast("Образец скопирован. Вставьте его в файл с окончанием .json")
                except Exception as e:
                    log.warning("Буфер обмена: %s", e)
                    app.toast("Не получилось скопировать")
            app._bg(go())

        def sample(title, item):
            text = json.dumps(looks.to_file(item), ensure_ascii=False, indent=2)
            code = ft.Container(ft.Text(text, size=12, font_family="Consolas", color=p["on_ground"], selectable=True), padding=12, bgcolor=p["ground"], border_radius=6, visible=False)
            btn = ft.TextButton("Показать", on_click=lambda e: flip())

            def flip():
                code.visible = not code.visible
                btn.content = "Скрыть" if code.visible else "Показать"
                self.page.update()
            return self.card([ft.Row([ft.Text(title, size=15, color=p["text"], font_family=p["font_b"], expand=True), btn,
                                      ft.TextButton("Скопировать", icon=ft.Icons.CONTENT_COPY_ROUNDED, on_click=lambda e: copy(text))]), code])
        own = [ft.OutlinedButton("Открыть папку", icon=ft.Icons.FOLDER_OPEN, on_click=lambda e: (looks.folder("looks"), looks.folder("palettes"), os.startfile(real(data_dir()))))] if os.name == "nt" else []
        colors = looks.get(looks.BASE[looks.get_look(app.cfg.settings.look)["layout"]], app.cfg.settings.palettes.get(app.cfg.settings.look, "main"))["colors"]["dark" if app.is_dark else "light"]
        ranges = {k: f"от {a} до {b}" for k, (a, b, _) in looks.NUMBERS.items()}
        return [self.h("Из чего складывается вид"),
                self.pairs([(None, "Тема", "светлая, тёмная или как в системе. Остальное подстраивается под неё"), (None, "Оформление", "весь экран: расстановка, фон, шрифт, скругления"),
                            (None, "Палитра", "цвета внутри оформления")]),
                self.t("Всё это выбирается в настройках и видно сразу."),
                self.h("Сделать своё"),
                self.step(1, "Откройте редактор", "Кнопками ниже или плюсиком в настройках. Рядом живой пример: видно, что меняет каждая строка."),
                self.step(2, "Назовите и сохраните", "Новое появится в настройках рядом с остальными. Там же, под тремя точками, его можно изменить или удалить."),
                self.step(3, "Поделитесь", "Три точки → «Поделиться файлом». Другу достаточно нажать «Добавить из файла». Удачные присылайте в проект на GitHub."),
                ft.Row([ft.FilledButton("Новое оформление", icon=ft.Icons.TUNE, on_click=edit("edit_look")), ft.FilledButton("Новая палитра", icon=ft.Icons.PALETTE_OUTLINED, on_click=edit("edit")),
                        ft.OutlinedButton("Добавить из файла", icon=ft.Icons.FILE_OPEN_OUTLINED, on_click=lambda e: app._bg(load())), *own], wrap=True, spacing=10, run_spacing=8),
                self.h("Что за что отвечает в палитре"), self.t("Квадратики показывают цвета, которые стоят у вас сейчас."),
                self.pairs([(colors[k], name, text) for k, name, text in looks.COLORS], 150),
                self.t("Для каждой темы свой набор. Можно сделать только один, он подойдёт к обеим. Красный, оранжевый и зелёная карточка «Можно снимать» не меняются нигде: по ним видно, что с принтером."),
                self.h("Что за что отвечает в оформлении"),
                self.pairs([(None, "Расстановка", "; ".join(f"«{a}» — {b[0].lower() + b[1:]}" for a, b in looks.LAYOUTS.values())), (None, "Фон", ", ".join(v.lower() for v in looks.BACKGROUNDS.values())),
                            (None, "Шрифт", ", ".join(v.lower() for v in looks.FONT_SETS.values())), (None, "Скругление", ranges["radius"]),
                            (None, "Прозрачность", ranges["glass"] + " процентов"), (None, "Рамка", ranges["border"])]),
                self.h("Для тех, кто любит файлами"),
                self.t("Оформления лежат в папке looks, палитры в папке palettes, по одному файлу .json. Скопируйте образец, поменяйте значения и положите файл туда. Цвет пишется так: # и шесть знаков, например #2FC46B."),
                sample("Образец палитры", dict(looks.BUILTIN["workshop"]["blueprint"], name="Моя палитра", author="Ваше имя")),
                sample("Образец оформления", dict(looks.LOOKS["glass"], name="Моё оформление", author="Ваше имя")),
                self.pairs([(None, "look", "для какого оформления палитра: workshop — Мастерская, console — Пульт, glass — Спокойное стекло"), (None, "layout", ", ".join(f"{k} — {v[0].lower()}" for k, v in looks.LAYOUTS.items())),
                            (None, "background", ", ".join(f"{k} — {v.lower()}" for k, v in looks.BACKGROUNDS.items())), (None, "font", ", ".join(f"{k} — {v.lower()}" for k, v in looks.FONT_SETS.items()))]),
                self.pairs([(colors[k], k, name) for k, name, _ in looks.COLORS], 80)]

    # ---------- Принтеры и сеть ----------
    def net(self):
        ok, part = self.p["ok"], self.p["warm"]
        I = ft.Icons
        return [self.h("С чем работает"),
                self.line(I.CHECK_CIRCLE_OUTLINE, "Creality K1 Max, K1C, Ender-3 V3 KE", "Проверены на настоящих принтерах, прошивка заводская. Другие модели на Creality OS, скорее всего, тоже подойдут.", ok),
                self.line(I.BUILD_OUTLINED, "Anycubic Kobra 3 Max", "Состояние и файлы проверены, печать и камера ещё проверяются. На принтере нужно включить LAN-режим.", part),
                self.h("Принтер не находится"),
                self.step(1, "Одна сеть", "Принтер и компьютер должны быть в одной сети Wi-Fi. Гостевая сеть не подойдёт."),
                self.step(2, "Адрес с экрана", "Посмотрите IP на принтере и введите его в окне «Добавить принтер»."),
                self.step(3, "Выключите VPN", "Он часто уводит связь мимо домашней сети. Помогло? Разрешите в нём доступ к локальной сети."),
                self.step(4, "Своя сеть с компьютера", "Некоторые роутеры не дают устройствам видеть друг друга. Включите в Windows «Мобильный хот-спот» на 2,4 ГГц и подключите принтеры к нему."),
                self.h("Если адрес сменился"), self.t("Ничего делать не нужно: PrintHub узнаёт принтер по имени в сети и сам найдёт его заново. Быстрее — круглая стрелка вверху.")]

    # ---------- Если что-то не так ----------
    def help(self):
        app = self.app
        anon = ft.Checkbox(label="Скрыть личные данные", value=True, tooltip="IP, MAC, имена принтеров и файлов")

        async def save(_):
            path = await app.file_picker.save_file(dialog_title="Сохранить логи", file_name=f"PrintHub_logs_{datetime.now():%Y%m%d_%H%M}.zip", allowed_extensions=["zip"])
            if not path:
                return
            path += "" if path.lower().endswith(".zip") else ".zip"
            try:
                export_logs(path, app.cfg, anon.value)
                app.toast(f"Логи сохранены: {path}")
            except Exception as ex:
                log.exception("Не удалось сохранить логи")
                app.toast(f"Не удалось сохранить логи: {ex}")
        I = ft.Icons
        return [self.h("Отчёт об ошибке"),
                self.card([self.t("Сохраните логи в ZIP и пришлите разработчику или приложите к Issue на GitHub. Напишите, что делали и что случилось.", soft=False), anon,
                           ft.Row([ft.FilledButton("Сохранить логи", icon=I.SAVE_ALT, on_click=save),
                                   ft.OutlinedButton("Написать на GitHub", icon=I.OPEN_IN_NEW, on_click=lambda _: webbrowser.open(REPO_URL + "/issues"))], wrap=True, spacing=10)]),
                self.h("Частые вопросы"),
                self.line(I.IMAGE_NOT_SUPPORTED_OUTLINED, "Нет картинки у файла", "Слайсер её не вложил. Включите в настройках принтера в слайсере миниатюры G-code: PNG, 96x96 и 300x300."),
                self.line(I.VIDEOCAM_OFF_OUTLINED, "Камера открывается не сразу", "Первый раз докачивается модуль видео, около 7 МБ. Нужен интернет."),
                self.line(I.LOCK_CLOCK, "Принтер занят", "Новую печать и движение осей PrintHub не начнёт, пока идёт старая. Это защита."),
                self.line(I.SPEED, "Компьютеру тяжело", "Выключите «Анимации» в настройках."),
                self.line(I.RESTART_ALT, "Программа ведёт себя странно", "Закройте её через значок у часов и запустите снова. Не помогло — пришлите логи.")]
