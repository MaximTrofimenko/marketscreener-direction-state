# MarketScreener

Часть 1: определение состояния рынка на минутных данных с классами
`SELL_HOLD = -1`, `NEUTRAL = 0`, `BUY_HOLD = 1`.

Готова инфраструктура участника 1: контракты, временное разбиение, независимая
оценка, фиксация релиза, проверки и материалы сдачи. Добавлены признаки и baseline
участника 3, загрузчик и инференс модели участника 4. Участник 5 готовит сервис.
Модель direction-v1 проверена на validation; исходники полного обучения ещё
ожидаются. Финальная test-оценка не проводилась. Искусственные примеры в
`fixtures/` проверяют код.

## Быстрый запуск

Поддерживается Python 3.12. Проверенная версия в `.python-version`: 3.12.16.
Инструменты проверки, разбиения и оценки используют стандартную библиотеку.

```sh
python3 scripts/bootstrap.py
.venv/bin/python scripts/project.py reproduce --mode smoke
```

Bootstrap использует доступный Python 3.12, включая штатный runtime Codex.
Если его нет, сообщает, какую версию установить. Существующее окружение другой
версии не перезаписывается. Обычная альтернатива: `python3.12 -m venv .venv --without-pip`.

В Windows используется `.venv\Scripts\python.exe`. Установка пакетов для
проверок участника 1 не требуется. Зависимости инференса закреплены в
`requirements.txt`; дополнительные зависимости сервиса добавляет его владелец.
Для запуска сохранённой модели установите закреплённые ML-зависимости по
[инструкции инференса](docs/model-inference.md). Код оценщика остаётся доступен
без этих библиотек; модельные тесты требуют их установки. CI устанавливает
зависимости и выполняет также модельные проверки.

## Структура проекта

| Папка | Назначение |
| --- | --- |
| `src/` | Загрузка данных, разметка, признаки, обучение, оценка и сервис |
| `configs/` | Настройки данных, разметки, разбиения и моделей |
| `tests/` | Автоматические проверки |
| `fixtures/` | Небольшие тестовые входы и ожидаемые результаты |
| `manifests/` | Версии, схемы и контрольные суммы |
| `reports/` | Отчёты об аудите, экспериментах, оценке и интеграции |
| `artifacts/` | Локальные артефакты обученных моделей |

## Основные команды

Команды выполняются из корня проекта. Далее `python` означает интерпретатор
подготовленного окружения.

```sh
python scripts/project.py validate split configs/split.json
python scripts/project.py validate labels fixtures/contracts/labels.csv
python scripts/project.py validate predictions fixtures/contracts/model.csv
python scripts/project.py validate request fixtures/contracts/ready-request.json --now 2026-10-17T12:01:00Z
python scripts/project.py status
```

`status` возвращает код 2, пока отсутствуют результаты остальных участников.
Это диагностика незавершённой интеграции. Проверка готовности не выдаёт прогноз.

Проверка оценщика на искусственных примерах:

```sh
python scripts/project.py evaluate --labels fixtures/contracts/labels.csv --predictions fixtures/contracts/model.csv --majority fixtures/contracts/majority.csv --rules fixtures/contracts/rules.csv --run-kind fixture_smoke --output reports/smoke/example
```

Выходы: `evaluation.json` и `evaluation.md`. Повторная запись в тот же каталог
запрещена по умолчанию. Для повторной development-проверки явно указать `--overwrite`.
Отчёт помечается как проверка на искусственных данных.

## Данные и разбиение

Исходный пакет хранится отдельно от Git в `marketscreener-2026-10-v1/`.
CSV не изменяются. Повторная проверка SHA-256 и переносимый манифест:

```sh
python scripts/prepare_dataset_manifest.py
```

Количество строк берётся из поставленного манифеста, связанного с CSV контрольными
суммами. Независимый построчный аудит выполнен ранее. Его общая сводка:
[reports/dataset-summary.json](reports/dataset-summary.json). Полный повторный
построчный аудит оформляет участник 2.

Подготовка участника 2 читает исходный пакет в каталоге репозитория:

```sh
PYTHONPATH=src python -m marketscreener.data.prepare --config configs/data.json
python scripts/project.py validate labels data/derived/labels.csv
PYTHONPATH=src python -m unittest tests.test_data_prepare -v
```

Выходы: `data/derived/history.csv` (реальные свечи и `segment_id`),
`data/derived/labels.csv` (все исходные ключи и причины исключения),
`manifests/label-definition.json` и `reports/data-audit.json`.
Параметры меток и отчёт о train/validation приведены в `reports/data-labels.md`.
Исходные CSV не меняются. Производные таблицы передаются отдельно от Git.

В [configs/split.json](configs/split.json) заданы единые UTC-границы. Используется
момент готовности закрытой свечи `timestamp + 60000` при рабочей трактовке
timestamp как начала бара. Начало интервала включается, конец исключается.

| Выборка | Начало UTC | Конец UTC, не включается |
| --- | --- | --- |
| Train | 2026-10-01 00:00 | 2026-10-16 00:00 |
| Validation | 2026-10-17 00:00 | 2026-10-22 00:00 |
| Test | 2026-10-22 00:00 | 2026-10-28 00:00 |

Первые 10 минут validation/test составляют embargo. Примеры, у которых
label_available_timestamp достигает конца интервала или выходит за него,
исключаются. Подробности: [временная валидация](docs/temporal-validation.md).

## Подключение команды

Будущие модули, команды и выходы описаны в [configs/pipeline.json](configs/pipeline.json).
Порядок передачи: [docs/handoff.md](docs/handoff.md).

```sh
python scripts/project.py reproduce --mode full
```

Полный запуск проверяет наличие модулей, затем выполняет подготовку данных,
обучение, validation-прогнозы, интеграционный тест и независимую оценку.
Сейчас возвращает код 2 с перечнем недостающих модулей. Финальный test
автоматически не запускается. Реальная модель не заменяется заглушкой.

## Независимая оценка

Оценщик читает отсортированные CSV потоково. Проверяет дубли, порядок, версии,
классы и вероятности. Ожидаемый индекс задают метки и конфигурация. Пропущенные
ответы и отказы учитываются в покрытии и сквозной оценке. Лишние прогнозы дают ошибку.

Форматы: [docs/contracts.md](docs/contracts.md). Формулы:
[docs/metrics.md](docs/metrics.md). Фиксация модели и финальный test:
[docs/final-evaluation.md](docs/final-evaluation.md).

Внешний API пока не подтверждён. `schemas/` описывает внутренний тестовый контракт.
`NEUTRAL` и низкая уверенность модели отличаются от ошибки обработки.

## Материалы для команды

- [Правила работы](CONTRIBUTING.md)
- [Статус задач участника 1](docs/participant-1-status.md)
- [Рабочий отчёт](docs/project-report.md)
- [Сценарий защиты](docs/defense-notes.md)
- [Отчёт Word](deliverables/project-report-draft.docx)
- [Презентация PowerPoint](deliverables/defense-draft.pptx)
- [Презентация PDF](deliverables/defense-draft.pdf)

Отчёт и презентация остаются черновиками до получения реальных метрик,
результата сквозного теста, имён и фактического вклада участников.

Пересборка Word использует отдельный `requirements-authoring.txt` и команду
`scripts/build_report.py`. Пересборка презентации использует штатный runtime
Codex Artifact Tool и `scripts/build_presentation.mjs`. Это необязательные
зависимости авторинга, они не нужны для запуска оценщика или чтения готовых файлов.
