# Сборка и проверки 0.5.0

Используйте Windows x64 и PowerShell. В этом репозитории находятся исходники Dare, включая `native/launcher.c` и `native/supervise.c`. Сторонняя среда исполнения в Git не хранится. Для повторной упаковки возьмите [готовый архив 0.5.0](https://github.com/Balsammist/dare-windows/releases/tag/v0.5.0), проверьте SHA-256 и распакуйте в `build/base`. Не используйте каталог с личными настройками как источник файлов сборки.

```powershell
$base = (Resolve-Path .\build\base\Dare).Path
$python = Join-Path $base 'runtime\bin\python.exe'
& $python -I -B -X utf8 .\build.py $base .\build\out
& $python -I -B -X utf8 .\tests\windows\audit_preview.py .\build\out
& .\tests\windows\check_preview.ps1 -Preview .\build\out\Dare -Portable
```

Выходной каталог должен быть новым. Упаковщик проверит закреплённые файлы по `native/runtime.sha256`, скопирует код из `src`, добавит документацию и лицензии, создаст `Dare.zip` и `manifest.sha256`. В Releases архив называется `Dare-0.5.0-windows-x64.zip`. Для пересборки двух нативных компонентов передайте в build.py дополнительный параметр `--clang C:\llvm-mingw\bin\clang.exe`. Используйте компилятор с поддержкой целевой платформы x86_64-w64-windows-gnu. Без этого параметра упаковщик берёт два проверенных EXE из базового архива.

Для разработки Python и QML можно запускать результат прямо из `build/out/Dare`. Обычный запуск использует общий профиль Dare текущего пользователя. Для отдельных тестов задавайте временный LOCALAPPDATA и свободные порты. Не открывайте рабочий профиль в двух разных сборках одновременно.

Проверки запускаются в интерактивном сеансе без повышения прав. Режим `-Portable` использует пустой PATH и одноразовые профили. Для теста управления QML вместо `-Portable` передайте `-QtTestDir` с парой QtTest.pyd и Qt6Test.dll из PySide6 Essentials 6.12.1. Результаты будут в `evidence/`. Скрипт discord_live.py выполняет отдельные сетевые проверки через три явно указанных локальных выхода.

Версии, исходные коды и уведомления сторонних компонентов перечислены в [THIRD_PARTY.md](THIRD_PARTY.md).
