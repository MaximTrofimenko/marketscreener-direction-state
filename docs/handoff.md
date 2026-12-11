# Передача результатов

Форматы находятся в docs/contracts.md. pipeline.json задаёт согласуемые точки
подключения. Если команда меняет имена модулей, конфигурацию обновляют до интеграции.

## Участник 2

Реализовать marketscreener.data.prepare с параметром `--config configs/data.json`.
Проверить исходные файлы, построить непрерывные участки и разметку без signal_barrier
и triple barrier. Выходы: data/derived/labels.csv, manifests/label-definition.json,
отчёт о правилах и исключениях. Проверить CSV через project.py validate labels.

Определение меток `direction-labels-v1` зафиксировано участником 2 по
train/validation. Параметры, файлы передачи и порядок запуска описаны в
`docs/participant-2-handoff.md` и `reports/data-labels.md`. Полнота окна 64,
будущее и причины исключения проверяются для каждого исходного ключа.

## Участник 3

Реализовать features.py с общей функцией признаков, train.py и predict.py.
Обучение принимает `--config configs/training.json`. Генератор прогнозов принимает
`--split validation` или `--split test` и использует тот же feature builder.

Передать artifacts/model.joblib, manifests/feature-schema.json,
manifests/model-card.json и три файла в data/predictions/:
validation-model.csv, validation-majority.csv, validation-rules.csv. Для финального
прогона нужны test-model.csv, test-majority.csv, test-rules.csv.

Majority определяет класс только на train. Rules использует прошлое окно.
Варианты получают один ожидаемый индекс. Закрепить точные версии библиотек и
передать обучаемые преобразования вместе с моделью. Установленные зависимости
проверить в общем чистом CPU-окружении.

## Участник 4

Реализовать service.py и tests/test_service_integration.py. Подключить переданную
модель и общий feature builder. Предусмотреть readiness, отказы, ограниченные
retry, идемпотентность и восстановление после перезапуска.

Сквозной тест проходит от реальных свечей и загруженной модели до получателя.
Сохранить reports/service-integration.json с passed=true только после выполненных
проверок, хешем модели, версиями схем и перечнем сценариев. Полный запуск требует
существующий непустой отчёт с положительным результатом.

## Участник 1 после передачи

Запустить reproduce --mode full в чистом окружении. Зафиксировать релиз, провести
независимый test, обновить отчёт и слайды. Уточнить имена и фактический вклад.
Для права записи в GitHub получить логины трёх участников.
