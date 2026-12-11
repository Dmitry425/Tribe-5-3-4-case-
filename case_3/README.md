# ZUNAMI Backend

## Установка

Требуется Python 3.13 или новее.

Создать виртуальное окружение:

\\\powershell
python -m venv venv
.\venv\Scripts\activate
\\\

Установить зависимости:

\\\powershell
pip install -r requirements.txt
\\\

## Запуск API

Из папки case_3:

\\\powershell
python -m uvicorn api:app --reload
\\\

API будет доступен по адресу http://127.0.0.1:8000

Документация Swagger: http://127.0.0.1:8000/docs

## Endpoint

POST /generate

Поддерживаемые форматы:
- JSON
- YAML
- CSV (три файла: hosts.csv, services.csv, links.csv)

Профили генерации:
- hosts
- services
- criticality

Для JSON/YAML используется параметр file.
Для CSV используется параметр file_list.
Параметр profile задаёт профиль генерации.

Успешный ответ содержит статус success, выбранный профиль и текст PlantUML в поле puml.

Максимальный размер одного загружаемого файла — 5 МБ.
