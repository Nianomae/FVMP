# FVMP

FVMP 1.0 — офлайн-плеер для Windows x64. Воспроизводит MP3, FLAC, WAV и OGG, поддерживает плейлисты, избранное, темы и собственные фоновые изображения.

[Скачать готовый EXE](https://github.com/Nianomae/FVMP/releases/tag/v1.0). Установка не нужна. В разделе «Все треки» нажмите «Добавить файлы» или «Добавить папку». Музыка не входит в комплект.

## Исходный код

Вся логика приложения находится в [`music_player.py`](music_player.py): интерфейс на Tkinter, медиатека, настройки и воспроизведение. Настройки хранятся локально, а удаление из медиатеки не удаляет аудиофайл с диска.

## Запуск из исходников

Проверено на Windows x64 и Python 3.15 с Tkinter. Выполните в PowerShell из папки репозитория:

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python music_player.py
```

По умолчанию запускается намеренно неудобный интерфейс. Обычный:

```powershell
python music_player.py --normal
```

## Сборка EXE

В том же окружении:

```powershell
python -m pip install -r requirements-build.txt
.\build.ps1
```

Файл появится в `dist/FVMP 1.0.exe`.

## Тесты

```powershell
python -m unittest discover -v
```

Для тестов интерфейса и воспроизведения нужны рабочий стол Windows и устройство вывода звука. Тестовые сигналы создаются во временной папке; скачивать аудиофайлы не нужно.
