# Сборка Dare для Windows x64

В чистую папку распакуйте Dare-Portable-x64.zip из релиза v0.6.0 после сверки SHA256SUMS.txt. В PowerShell из корня репозитория выполните команду ниже. Путь build/base/Dare должен содержать Dare.exe. Для установщика укажите каталог NSIS с Bin/makensis.exe или опустите параметр --nsis, если нужен только Portable.

    .\build\base\Dare\runtime\bin\python.exe -I -B -X utf8 build.py build/base/Dare build/out --nsis build/nsis

Каталог build/out должен быть новым. Результаты лежат в build/out/Release. Сборка берёт только файлы по списку native/distribution.sha256, проверяет хеши, добавляет код из src по native/app-files.txt и документацию. Модуль проверки YouTube остаётся отдельным пакетом в modules-windows. Исходники загрузчика, супервизора и службы TUN находятся в native. История получения базовой среды из 0.5.0 и пересборки нативных программ сохранена в [инструкции 7eae2dc](https://github.com/Balsammist/dare-windows/blob/7eae2dc/BUILD.md).

Для проверки запускайте tests/windows/check_cycle.py с упакованным Python из отдельной тестовой копии внутри TEMP и с отдельным LOCALAPPDATA под TEMP. Этот сценарий имитирует сетевые ответы. Никогда не используйте для тестов рабочий профиль.

## Выпуск обновлений

Клиент обращается к GitHub по ID репозитория 1517067364. Укажите одинаковую версию в src/update_client.py, src/quick/Main.qml, QUICK.md и setup.nsi. Допустимы 0.6.1 и 0.6.1-beta.1. Поставляйте полный Portable ZIP с корнем Dare для обоих вариантов установки. Помощник заменяет runtime, Dare.exe и документацию. Он оставляет Data, portable.flag и Uninstall.exe на месте.

Перед публикацией подпишите ZIP. На машине издателя выполните команду со своим путём к уже созданному DPAPI-контейнеру вне репозитория и каталога Release. Нужны Git for Windows с OpenSSL 3 и встроенный Python из доверенной сборки.

    & $python -I -B -X utf8 sign_update.py $keyPath build/out/Release 0.6.1-beta.1

Выпустите Dare-Windows-x64.json вместе с Dare-Portable-x64.zip, Dare-Setup-x64.exe и SHA256SUMS.txt. Проверьте SHA-256 в API GitHub и тег v с нужным номером. Ключ src/update.pub — открытая часть подписи Ed25519. Закрытая часть защищена Windows DPAPI, зависит от компьютера и учётной записи издателя. Сохраните возможность восстановления до переустановки Windows. Не создавайте новый ключ для очередного выпуска. Параметр --init нужен лишь при первичной настройке независимого проекта без существующего ключа доверия.

Версия каталога плеера задаётся в src/module_transfer.py. При смене плеера подготовьте соответствующие modules.json и player.json, опубликуйте проверенные части в modules-windows перед выпуском. Если плеер установлен, клиент обновит его вместе с приложением.
