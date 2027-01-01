# Сторонние компоненты Dare 0.5.0

Исходный код Dare распространяется по GPL-3.0-only. В переносимой сборке есть отдельные программы, динамические библиотеки и ресурсы со своими условиями. Они сохраняют авторские права и лицензии своих разработчиков. Пути ниже даны относительно каталога Dare.

* [CPython 3.14.10](https://www.python.org/ftp/python/3.14.10/) — PSF и уведомления в `runtime/bin/LICENSE.txt`.
* Qt 6.12.1, PySide6 Essentials и Shiboken 6.12.1 загружаются динамически. Используются открытые лицензии Qt, включая LGPLv3 и GPLv3. Тексты в `runtime/licenses/`. Исходники соответствующих версий можно получить бесплатно в [архиве Qt 6.12.1](https://download.qt.io/archive/qt/6.12/6.12.1/submodules/) (qtbase, qtdeclarative, qtsvg) и [архиве Qt for Python 6.12.1](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.1-src/). Поставляемые библиотеки не изменялись. Для замены совместимой сборкой закройте Dare и замените соответствующие файлы в `runtime/bin/PySide6` и `runtime/bin/shiboken6`. Разрешены модификация и обратная разработка для отладки изменений библиотек на условиях применимых лицензий.
* [Tor Expert Bundle 16.0.4](https://archive.torproject.org/tor-package-archive/torbrowser/16.0.4/) включает Tor, Lyrebird, Conjure, OpenSSL, libevent, zlib и данные GeoIP. Условия и уведомления поставщика в `runtime/bundle/docs/`. [Сборочные сценарии Tor Project](https://gitlab.torproject.org/tpo/applications/tor-browser-build).
* [Mihomo v1.19.35, исходники и сборочные файлы](https://github.com/MetaCubeX/mihomo/tree/v1.19.35) — отдельное приложение, GPLv3. [Скачать исходный код соответствующей версии](https://github.com/MetaCubeX/mihomo/archive/refs/tags/v1.19.35.tar.gz). Используется штатный Windows amd64 v1.
* [zxing-cpp 3.2.3](https://pypi.org/project/zxing-cpp/3.2.3/) — чтение QR, Apache-2.0. Лицензия в runtime/bin/zxing_cpp-3.2.3.dist-info/licenses. Для камеры включены Qt Multimedia и модуль Windows из PySide6 Addons 6.12.1.
* [Node.js 24.24.0](https://nodejs.org/dist/v24.24.0/) и Chromium Headless Shell 159.0.8154.112 из [Chrome for Testing](https://github.com/GoogleChromeLabs/chrome-for-testing) — воспроизведение тестового видео. Лицензии и уведомления в `runtime/player/LICENSE`, `LICENSE.headless_shell` и `ABOUT` в том же каталоге. [Исходный код Chromium](https://chromium.googlesource.com/chromium/src/+/refs/tags/159.0.8154.112).
* [Roboto](https://github.com/google/fonts/tree/main/ofl/roboto) — SIL OFL. [Material Symbols Rounded](https://github.com/google/material-design-icons) — Apache 2.0, подмножество значков с фиксированными параметрами. Тексты в `runtime/quick/fonts/`.
* Библиотеки среды выполнения Microsoft Visual C++ поступают вместе с дистрибутивами CPython и Qt. На них распространяются условия Microsoft.

Внешние сервисы и торговые марки принадлежат их владельцам. Dare — независимый проект. Discord, Drover, Tor Portable, пользовательские профили и ключи WARP в комплект не входят.

## QR scanner

Camera interaction and tracking in Main.qml and win_task.py adapted for Qt from
[exteraGram CameraScanActivity](https://github.com/exteraSquad/exteraGram/blob/main/TMessagesProj/src/main/java/org/telegram/ui/CameraScanActivity.java)
and [Telegram for Android](https://github.com/DrKLO/Telegram/blob/master/TMessagesProj/src/main/java/org/telegram/ui/CameraScanActivity.java).
Credit to Telegram and exteraGram contributors, GNU GPL. Android code and assets are not bundled.
