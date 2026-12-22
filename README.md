<p align="center"><img src="assets/logo/logo.svg" alt="PrintHub" width="420"></p>

# PrintHub

**Одно окно для всех 3D-принтеров в локальной сети.** Статус, температуры, загрузка файлов, запуск, пауза и стоп — без облака, без рута и без замены прошивки.

*English below.*

> ⚠️ Проект в разработке. Сейчас готов и проверен **этап 0** — подключение и управление принтерами по сети (скрипты в [`tools/`](tools)). Само приложение — в работе.

## Поддерживаемые принтеры

| Принтер | Связь | Статус |
|---|---|---|
| Creality Ender-3 V3 KE | WebSocket, стоковая прошивка | ✅ проверено: статус, файлы, загрузка, запуск, пауза, стоп |
| Creality K1C | WebSocket, стоковая прошивка | ✅ проверено |
| Creality K1 Max | WebSocket, стоковая прошивка | ✅ проверено |
| Anycubic Kobra 3 Max | LAN-режим (MQTT) | 🔧 скрипт готов, ещё не проверен на железе |
| Anycubic Kobra 2 Max | облако Anycubic | ⏳ запланировано |

Другие принтеры на Creality OS (K1, K1 SE, Ender-3 V3, Hi и т. п.), скорее всего, тоже заработают — протокол у них общий. Проверили на своём? Напишите в Issues!

## Что будет в первой версии

- Все принтеры на одном экране: состояние, файл, прогресс, оставшееся время, температуры
- Пауза / продолжить / стоп
- Загрузка G-code с компьютера и запуск печати
- Список файлов на принтере
- Автопоиск принтеров, если роутер выдал им новые IP-адреса (принтер узнаётся по имени в сети)
- Уведомления Windows: печать завершена, ошибка
- Своё имя и место для каждого принтера («Большой K1 Max · Мастерская, стол у окна»)
- Тема как в Windows (светлая / тёмная), стиль «матовое стекло», анимации: нагрев, печать (хотенд едет по линии вокруг карточки), пауза, готово, остывание, «Можно снимать»
- Раздел «О приложении»: версия, проверка обновлений, выгрузка логов одной кнопкой для отчёта об ошибке
- Портативная версия: папка на флешке, настройки хранятся рядом с программой
- **Работа с VPN «от дураков»:** приложение видит, что включён VPN, и отличает полезный (Tailscale, домашний — значок «Подключено через VPN») от мешающего. Вместо «нет связи» — понятная подсказка, что делать. На Windows — кнопка «Обойти VPN для принтеров» (маршрут к сети принтеров мимо VPN, временно, с кнопкой «Вернуть»); на Android — инструкция и кнопка «Открыть настройки VPN» для исключений / «Разрешить локальную сеть». Для рабочих (корпоративных) VPN — предупреждение вместо обхода
- **Диагностика сети:** если принтер не отвечает, приложение само проверит причину — VPN, другая сеть, принтер выключен, сменился IP — и скажет простыми словами
- **Помощник удалённого доступа:** пошагово настроить управление вне дома через Tailscale
- **Android и синхронизация с ПК без аккаунтов:** связка устройств по QR-коду, настройки (принтеры, имена, места) синхронизируются по локальной сети; запасной вариант — экспорт/импорт файла настроек

Дальше: камера, история печати, учёт пластика, ACE Pro (Anycubic), уведомления в Telegram, очередь печати, версия для Android.

## Технологии

Python + [Flet](https://flet.dev) (интерфейс на Flutter). Работает на Windows, позже — Android.
Готовые сборки (установщик, портативный ZIP и APK для Android) будут собираться автоматически через GitHub Actions и выкладываться в Releases.

## Этап 0: проверочные скрипты

В папке [`tools/`](tools) — консольные скрипты, которыми проверялось подключение к каждому принтеру. Их можно запустить и на своём принтере — см. [tools/README.md](tools/README.md).

## Документация

- [Протокол Creality (K1 / K1C / K1 Max / Ender-3 V3 KE)](docs/creality-protocol.md) — всё, что выяснили на практике: команды, коды состояний, различия моделей.

## Авторы

- **[7even4eck](https://github.com/7even4eck)** — идея, проверка на реальных принтерах, решения по функциям и оформлению
- **Claude (Anthropic)** — код, разбор протоколов, документация, логотип

Проект делается в паре человек + ИИ: человек задаёт направление и тестирует на железе, Claude пишет код.

## Благодарности

Протоколы разбирались с опорой на открытые проекты:
[ha_creality_ws](https://github.com/3dg1luk43/ha_creality_ws),
[kobra-connect](https://github.com/rvanderp3/kobra-connect) (Apache-2.0),
[anycubic-lan](https://github.com/Nino6689/anycubic-lan) (MIT),
[Rinkhals](https://github.com/jbatonnet/Rinkhals).

## Лицензия

[MIT](LICENSE) — используйте и дорабатывайте свободно.

---

## English

**One window for all your 3D printers on the local network.** Status, temperatures, file upload, start, pause and stop — no cloud, no root, no custom firmware.

> ⚠️ Work in progress. **Stage 0** (verified LAN control of Creality K1C, K1 Max and Ender-3 V3 KE on stock firmware) is done — see [`tools/`](tools). The desktop app (Python + Flet) is being built.

- [Creality protocol notes](docs/creality-protocol.md) — WebSocket on port 9999, HTTP upload, state codes, per-model quirks, all verified on real hardware.

Built by [7even4eck](https://github.com/7even4eck) together with Claude (Anthropic): the human drives and tests on real hardware, Claude writes the code.

Contributions and test reports for other printers are welcome — open an Issue or a Pull Request.
