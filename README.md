# MarketScreener — направление рынка на 1m

Учебный проект, часть 1. Вход — 64 закрытые минутные свечи с RD и OHLCV.
Выход — SELL_HOLD (-1), NEUTRAL (0) или BUY_HOLD (1), вероятности и версии.
Команда включает роли тимлида, подготовки данных, разработки признаков,
моделирования, сервиса и основного докладчика.

> В ветке `AV_market_screener` исходники изменены после выпуска `direction-v1`, поэтому
> `verify-release` здесь не проходит. Релиз проверять в `main`. Что изменилось:
> [исправления по ревью](reports/review-fixes.md). Изменения этой ветки созданы by AVCyber.

## Быстрый запуск

Python 3.12, проверенная версия 3.12.16. CPU, без GPU.

```sh
python3.12 scripts/bootstrap.py
.venv/bin/python -m ensurepip
.venv/bin/python -m pip install -r requirements.txt -r requirements-test.txt
.venv/bin/python -m pip check
.venv/bin/python scripts/project.py reproduce --mode smoke
```

В Windows использовать `.venv\Scripts\python.exe` вместо `.venv/bin/python`.
Далее `python` — интерпретатор подготовленного окружения. Если команда запускается
через `-m marketscreener...`, задать `PYTHONPATH=src` (PowerShell: `$env:PYTHONPATH="src"`).
Без приватной модели и данных сквозные тесты пропускаются. Полная локальная
проверка требует файлы, перечисленные ниже. Искусственные fixtures проверяют код.

## Приватные файлы

В Git хранятся исходники, конфигурации, схемы, агрегированные отчёты и инструкции.
Исходный датасет, модель, реальные окна и CSV прогнозов передаются отдельно.

| Файл или каталог | Назначение |
| --- | --- |
| `marketscreener-2026-10-v1/` | Неизменённый исходный пакет с контрольными суммами |
| `data/derived/history.csv`, `labels.csv` | История и метки, результат подготовки данных |
| `artifacts/model.joblib` | Доверенный обученный артефакт direction-v1 |
| `artifacts/validation-replay.json` | Реальные validation-окна и эталонные ответы |
| `data/predictions/validation-*.csv`, `test-*.csv` | Прогнозы модели и двух baseline |

SHA-256 выбранной модели:
`8ec512305094150a31c0535acb4be8751ac76194c40abb3610f1089645e98881`.
Для загрузки использовать только переданный командой артефакт.

## Сервис и демонстрация

```sh
PYTHONPATH=src python -m marketscreener.service --config configs/service.json
# Для исторической демонстрации:
PYTHONPATH=src python -m marketscreener.service --now 2026-10-17T12:01:00Z
curl http://127.0.0.1:8080/health
curl http://127.0.0.1:8080/ready
curl -X POST http://127.0.0.1:8080/predict --data-binary @fixtures/contracts/ready-request.json
# То же окно в формате заказчика model-window-64x6-v1:
curl -X POST http://127.0.0.1:8080/predict --data-binary @fixtures/contracts/market-request.json
```

Публичный запрос — искусственное окно TEST_A. Для реальных окон используйте
приватный replay и [сценарий демонстрации](docs/demo.md).
Ошибочное окно даёт отказ без класса. Плохой заголовок или дубль пакета — HTTP 400
до обработки. Неподтверждённая доставка — HTTP 503, повтор безопасен по ключу.
Пустой WARMUP содержит null timestamps, OK требует корректные целые метки времени.
Внешний API пока не предоставлен: проверена работа с локальным SQLite-получателем.
[Подробная инструкция сервиса](docs/service.md).

## Полное воспроизведение

В отдельной копии до фиксации релиза, с исходным пакетом:

```sh
python scripts/project.py reproduce --mode full
```

Команда выполняет тесты, аудит и разметку, обучение четырёх кандидатов,
validation-прогнозы, реальную интеграцию и независимую validation-оценку.
Она создаёт новый артефакт обучения. Для выбранного релиза использовать
переданную модель и её манифест. В копии с релизом повторное обучение блокируется;
создайте новую development-копию. Test автоматически в full не запускается.

Для воспроизведения финальной оценки уже выбранного решения:

```sh
python scripts/project.py verify-release manifests/releases/direction-v1.json
PYTHONPATH=src python -m marketscreener.predict --split test --release manifests/releases/direction-v1.json
python scripts/project.py evaluate --labels data/derived/labels.csv --predictions data/predictions/test-model.csv --majority data/predictions/test-majority.csv --rules data/predictions/test-rules.csv --split test --run-kind final_holdout --release manifests/releases/direction-v1.json --output reports/final/direction-v1
```

Используйте новый каталог результата. Изменение замороженного кода или входов
потребует нового релиза. После просмотра test параметры не подбираются.
[Протокол финальной оценки](docs/final-evaluation.md).

## Материалы

- [Итоговый отчёт](docs/project-report.md), Word/PDF в `deliverables/`. Презентация там же готовым файлом:
  `scripts/build_presentation.mjs` требует среду автора и на другом компьютере не запускается.
- [Результаты модели на validation](reports/model-card.md).
- [Сводка финальной оценки](reports/final-evaluation.md).
- [Состояние задач всей команды](docs/team-status.md).
- [Текст доклада](docs/defense-script.md), [вопросы и ответы](docs/defense-qa.md).
- [Исправления по ревью и сглаживание](reports/review-fixes.md).
- [Сравнение моделей по типам ошибок](reports/model-comparison.md).
- [Передача и комплект сдачи](docs/handoff.md).
- [Контракты](docs/contracts.md), [метрики](docs/metrics.md), [временная валидация](docs/temporal-validation.md).
- [Задачи участников 1–6](docs/tasks/participant-1.md).

Части 2–5, другие таймфреймы и реальные торговые заявки в текущий объём не входят.
Один месяц данных и исторический RD ограничивают переносимость результатов.
Вероятности модели не калиброваны. Отчёты по состояниям отдельно показывают
ложные переключения и задержку: одного Macro F1 недостаточно.
