# Финальная независимая оценка

Первый test direction-v1 выполнен после фиксации релиза. Результаты находятся
в `reports/final-evaluation.md`, машиночитаемая сводка — `reports/final-summary.json`.
Параметры после test не менялись. Определения меток и признаков имеют status=frozen.

## Воспроизведение

Получить точные приватные файлы модели, истории, меток и прогнозов, установить
окружение по README. В неизменённой копии сначала выполнить:

```sh
python scripts/project.py verify-release manifests/releases/direction-v1.json
```

Релиз проверяет SHA-256 модели, меток, определений, исходников, конфигураций и
схем. Манифест модели дополнительно проверяет SHA-256 истории. Сохранённые файлы
нельзя пересохранять с другими окончаниями строк. Затем воспроизвести прогнозы:

```sh
PYTHONPATH=src python -m marketscreener.predict --split test --release manifests/releases/direction-v1.json
python scripts/project.py evaluate --labels data/derived/labels.csv --predictions data/predictions/test-model.csv --majority data/predictions/test-majority.csv --rules data/predictions/test-rules.csv --split test --run-kind final_holdout --release manifests/releases/direction-v1.json --output reports/final/reproduction
```

Выходной каталог должен быть новым. Для точного воспроизведения сохранить журнал
`reports/holdout-ledger.jsonl`. Он хранится в Git и содержит только хеши, время и
причины повторов. Идентичный повтор разрешён; изменённые входы требуют
нового релиза, причины повтора и честного раскрытия предыдущих запусков.
Подбор по уже просмотренному test нарушает независимость даже при наличии журнала.

Обучение и исследования проводить в отдельной development-копии без релиза.
Для следующих улучшений нужен новый отложенный период.
