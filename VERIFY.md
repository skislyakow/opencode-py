# Verification Checklist — 1.3.0

Перед публикацией нужно проверить:

## 1. Unit-тесты (без сервера)

```bash
pytest tests/ -v
```

Ожидается: **106 passed**.

## 2. Линтер и типы

```bash
ruff check src/ tests/ web/
mypy src/
```

Ожидается: `ruff` — All checks passed, `mypy` — Success.

## 3. Демо

```bash
python examples/demo.py
```

Должен пройти все 12 шагов без ошибок, завершиться "SDK is working correctly!".

## 4. Живой тест

```bash
python examples/live/test_live.py
```

Запускает `opencode serve` (v2 API), проходит 38 endpoint-чеков.

## 5. Интерактивный режим

```bash
python examples/live/live.py
```

Проверить multi-turn (Ctrl+C для выхода).

## 6. Streaming

```bash
python examples/live/live_streaming.py
```

## 7. Web UI (v2)

```bash
python web/server.py
# или: python web/server.py <web_port> <opencode_port>
```

Открыть `http://127.0.0.1:3000`. Прокси добавляет Basic Auth и потоково передаёт
`/api/event`; проверить, что ответ появляется по мере генерации и что серверные
инструменты выполняются. Модель задаётся полем в шапке или `?model=provider/model`.

## 8. Async

```bash
python examples/live/live_async.py
```

## 9. Проверка upstream

```bash
python scripts/check-upstream.py
```

Ожидается: "No SDK changes needed" (если upstream не менялся).

## 10. Проверка релиза

```bash
python scripts/check-release.py -v
```

Версия в `pyproject.toml` (1.3.0) отличается от последнего тега (`v1.2.1`) —
релиз готов к публикации.

---

После успешной проверки:

```bash
git tag v1.3.0
git push origin master --tags
python -m build
twine check dist/*
twine upload dist/*
```
