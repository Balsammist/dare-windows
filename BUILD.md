# Сборка 0.6.1 для Windows x64

В чистую папку распакуйте Dare-Portable-x64.zip из релиза v0.6.0 после сверки SHA256SUMS.txt. В PowerShell из корня репозитория выполните команду ниже. Путь build/base/Dare должен содержать Dare.exe. Для установщика укажите каталог NSIS с Bin/makensis.exe или опустите параметр --nsis, если нужен только Portable.

    .\build\base\Dare\runtime\bin\python.exe -I -B -X utf8 build.py build/base/Dare build/out --nsis build/nsis

Каталог build/out должен быть новым. Результаты лежат в build/out/Release. Сборка берёт только файлы по списку native/distribution.sha256, проверяет хеши, добавляет код из src по native/app-files.txt и документацию. Модуль проверки YouTube остаётся отдельным пакетом в modules-windows. Исходники загрузчика, супервизора и службы TUN находятся в native. История получения базовой среды из 0.5.0 и пересборки нативных программ сохранена в [инструкции 7eae2dc](https://github.com/Balsammist/dare-windows/blob/7eae2dc/BUILD.md).

Для проверки запускайте tests/windows/check_cycle.py с упакованным Python из отдельной тестовой копии внутри TEMP и с отдельным LOCALAPPDATA под TEMP. Этот сценарий имитирует сетевые ответы. Никогда не используйте для тестов рабочий профиль.
