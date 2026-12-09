# Финальная независимая оценка

Реальная оценка ожидает разметку, модель и оба baseline. Команда evaluate
блокирует test без зафиксированного релиза.

## Перед фиксацией

Участники 2 и 3 завершают выбор решения на train/validation. Участник 4 подтверждает
сквозной сценарий с этой моделью. Все зависимости точно фиксируются, определения
признаков и разметки имеют status=frozen и версии. Артефакт включает преобразования.
labels.csv содержит все исходные ключи и документированные исключения.

## Зафиксировать релиз

После получения реальных файлов выполнить:

```sh
python scripts/project.py freeze --labels data/derived/labels.csv --model-artifact artifacts/model.joblib --feature-schema manifests/feature-schema.json --label-definition manifests/label-definition.json --model-version direction-v1 --majority-version majority-v1 --rules-version rules-v1 --output manifests/releases/direction-v1.json
python scripts/project.py verify-release manifests/releases/direction-v1.json
```

Версии в примере заменить реальными. Фиксируются SHA-256 меток, модели,
определений, исходников, схем и конфигураций, а также Git commit. Добавление нового
исходника тоже считается изменением. Manifest не перезаписывается.

## Получить test-прогнозы и оценить

Участник 3 запускает генератор на test без подбора параметров и передаёт три CSV.
Оценщик проверяет версии, хеши, ожидаемый индекс и полноту сравнения.

```sh
python scripts/project.py evaluate --labels data/derived/labels.csv --predictions data/predictions/test-model.csv --majority data/predictions/test-majority.csv --rules data/predictions/test-rules.csv --split test --run-kind final_holdout --release manifests/releases/direction-v1.json --output reports/final/direction-v1
```

Выходы: evaluation.json и evaluation.md. Receipt содержит хеши релиза и прогнозов.
История хранится в reports/holdout-ledger.jsonl и передаётся с итоговыми материалами.
Это протокол воспроизводимости, а не технический запрет читать данные вне инструмента.

## Повторная оценка

Повтор с теми же хешами разрешён как воспроизведение. Изменённый повтор требует
нового каталога и `--rerun-reason` с конкретной причиной. Причина и число предыдущих
запусков остаются в ledger. Настройка по просмотренному test нарушает независимость
даже при наличии записи. Такой результат обозначается как исследовательский,
после чего согласуется новый нетронутый период.

Если baseline лучше, отчёт сохраняет сравнение и объясняет ограничения.
