# Opencode Python SDK

<p align="center">
  <a href="https://pypi.org/project/opencode-py/"><img src="https://img.shields.io/pypi/v/opencode-py" alt="PyPI version"></a>
  <a href="https://pypi.org/project/opencode-py/"><img src="https://img.shields.io/pypi/pyversions/opencode-py" alt="Python versions"></a>
  <a href="https://github.com/skislyakow/opencode-py/blob/main/LICENSE"><img src="https://img.shields.io/pypi/l/opencode-py" alt="License"></a>
  <a href="https://pypi.org/project/opencode-py/"><img src="https://img.shields.io/pypi/dm/opencode-py" alt="Downloads"></a>
  <a href="https://github.com/skislyakow/opencode-py/actions/workflows/test.yml"><img src="https://github.com/skislyakow/opencode-py/actions/workflows/test.yml/badge.svg" alt="Tests"></a>
  <img src="https://img.shields.io/badge/build-hatchling-4051b5" alt="Hatchling">
  <img src="https://img.shields.io/badge/http-httpx-blue" alt="httpx">
</p>

Python SDK для [Opencode](https://opencode.ai) — open source AI coding agent.

```bash
pip install opencode-py
```

**Нужен ли предустановленный Opencode?** Нет. SDK автоматически скачивает
бинарник `opencode` под вашу ОС (Windows/macOS/Linux, x64/arm64) при первом
запуске в `~/.opencode/bin/`. Бинарник используется только внутри SDK — он
НЕ добавляется в PATH, НЕ устанавливается системно и НЕ появляется в меню Пуск.

**Что если позже установить официальный Opencode?** Если вы установите opencode
через `npm install -g opencode-ai` или другим способом, SDK будет использовать
версию из PATH — конфликтов нет.

*Подробнее в разделе [Управление бинарником](#управление-бинарником).*

## Только opencode 2.x

Начиная с 1.0.0 SDK работает с **HTTP API opencode 2.x** (`/api/*` + Basic Auth).
Версия 0.9.x — последний релиз с поддержкой 1.x.

```python
from opencode import Opencode

with Opencode() as ai:
    print(ai.server.password)    # генерируется при запуске
    print(ai.client.health())    # GET /api/info
    print(ai.ask("Привет"))
```

Все операции v2 доступны как типизированные низкоуровневые методы
(`session_create`, `session_prompt`, `model_list`, `fs_list`, ...).
`scripts/gen-async-client.py` перегенерирует `_async_client.py` из `_client.py`
после обновления opencode, а `python scripts/check-upstream.py` сверяет методы
SDK со спецификацией сервера `/openapi.json`. `python scripts/bench-poll-vs-sse.py --runs 5`
сравнивает задержку промпта через SSE и polling на живом сервере. Покрыты все
127 стабильных операций v2; `python scripts/check-upstream.py --missing` показывает
непокрытые операции upstream. Готовые примеры лежат в `examples/` — указатель
по возможностям см. в `examples/README.md`.

### Выбор модели и failover

Тело v2-промпта содержит только текст. Модель задаётся при создании сессии
или переключается на существующей без потери истории:

```python
with Opencode() as ai:
    session = ai.create_session(model="ollama/qwen2.5:1.5b")
    print(session.prompt("Привет"))

    # Переключение внутри того же диалога:
    session.use_model("opencode/big-pickle")
```

`Opencode.ask(model=...)`, `ask_stream(model=...)`, `create_session(model=...)`,
`opencode(keep=True, model=...)` и их асинхронные аналоги используют тот же
механизм. Старые имена `v2_api_model_list()`, `v2_api_session_switch_model()`,
`v2_session_prompt()` и `v2_session_context()` оставлены как устаревшие алиасы.

`auto_tools=True` работает как раньше: инструменты выполняет сервер, запросы
разрешений отвечает `ToolExecutor` (`allow` → `once`, `deny` → `reject`,
`ask` → callback подтверждения).

Для проверки: `python examples/live/test_live_v2.py` (нужен установленный opencode 2.x и рабочая модель).

### Hook failover и статус сессии

`Session.prompt()` / `ask()` (и их асинхронные версии) принимают `on_event` —
колбэк, получающий каждое типизированное событие запроса. Это единая точка для
реактивного failover (429/402, `session.execution.failed`) без ручного разбора SSE.
Сессия также накапливает нормализованное состояние:

```python
from opencode import classify_failure

def on_event(event):
    if event.type == "session.execution.failed":
        failure = classify_failure(event.properties.get("error"))
        if failure.kind in ("rate_limit", "quota"):
            failover_requested.set()

session = ai.create_session()
session.prompt("Привет", on_event=on_event)
state = session.status()   # agent, model, cost, tokens, last_failure
```

`ExecutionFailure.kind`: `rate_limit`, `quota`, `auth`, `unavailable`, `unknown`.
OpenCode не сообщает «остаток квоты», поэтому политика остаётся реактивной.

Те же аргументы `on_event` и `tool_executor` доступны в `Opencode.ask()`,
`ask_stream()`, `opencode()` и их асинхронных аналогах; `mcp_servers=` также
работает в convenience-функциях.

### Подтверждения для TUI

`ToolExecutor.confirm` может быть асинхронной функцией. `AsyncSession` ждёт её,
поэтому Textual может показать модальное окно вместо блокирующего `input()`:

```python
from opencode import AsyncOpencode, ToolExecutor

async def confirm(action, request):
    return await app.ask_permission(action, request)  # once/always/reject или bool

async with AsyncOpencode() as ai:
    session = await ai.create_session()
    await session.ask("Запусти тесты", tool_executor=ToolExecutor(confirm=confirm))
```

В синхронной `Session` используется `decide()`; асинхронный колбэк там вызовет
понятную `TypeError`.

### MCP-инструменты в том же процессе

`MCPToolBridge` превращает Python-функции в MCP-инструменты без отдельного
сервиса:

```python
from opencode import MCPToolBridge, Opencode

bridge = MCPToolBridge("tools")

@bridge.tool("notes.search", description="Поиск по заметкам")
def search(query: str) -> str:
    return f"результаты для {query}"

with Opencode(mcp_servers={"tools": bridge}) as ai:
    print(ai.client.mcp_list())
    print(ai.ask("Найди в заметках 'встреча'"))
```

Протокол не привязан к транспорту: `bridge.dispatch(request)` обрабатывает
JSON-RPC-запрос (или батч) без HTTP-сервера, поэтому тот же реестр можно встроить
в FastAPI, aiohttp или любой другой стек. Обработчики инструментов могут быть
асинхронными, а `config_overrides={"protocol": "auto", ...}` позволяет
 настроить объявляемый конфиг. Встроенный loopback-сервер необязателен.
Примеры: `examples/mcp_in_process.py` и `examples/live/mcp_bridge.py`.

### Офлайн-режим

`offline=True` запрещает скачивание бинарника (`BinaryNotFoundError`, если его
нет), принудительно ставит `config["update"] = "disable"` и выставляет
`OPENCODE_DISABLE_MODELS_FETCH=1`, чтобы сервер не обновлял каталог моделей.
Для полностью изолированной среды установите бинарник заранее и передайте
подготовленный JSON каталога models.dev через `models_path` (или укажите
внутреннее зеркало в `models_url`):

```python
with Opencode(
    offline=True,
    opencode_binary="/usr/local/bin/opencode",
    models_path="/opt/opencode/models.json",
) as ai:
    print(ai.ask("Привет"))
```

Параметры `models_path`, `models_url` и `disable_models_fetch` доступны также
в `AsyncOpencode` и `create_opencode_server()`. Явно включить обновление каталога
можно через `disable_models_fetch=False`.

## CLI

После установки команда `opencode-py` доступна **общесистемно** из любой директории:

```bash
opencode-py "What is the capital of France?"   # одноразовый запрос
echo "What is the capital of France?" | opencode-py  # через pipe
opencode-py --help                              # все флаги
```

Флаги CLI:

| Флаг | Описание |
|------|----------|
| `prompt` (позиционный) | Текст запроса или чтение из stdin |
| `--model` / `-m` | Имя модели (например `opencode/big-pickle`) |
| `--keep` / `-k` | Сохранять сессию между вызовами |
| `--auto-tools` | Агентное выполнение инструментов |
| `--directory` / `-d` | Рабочая директория |
| `--port` / `-p` | Порт сервера (по умолчанию авто — первый свободный) |

Также доступен `python -m opencode`:

```bash
python -m opencode "Explain dependency injection"
python -m opencode --model "opencode/big-pickle" "Hello"
```

### `opencode-py review` — ревью кода в CI

Проверяет git-дифф в изолированной сессии `CodeReviewer` из `opencode.workflows`:

```bash
opencode-py review                                 # незакоммиченные (git diff HEAD, затем --cached)
opencode-py review --staged                        # проиндексированные (git diff --cached)
opencode-py review --base origin/main              # дифф PR/MR (git diff origin/main...HEAD)
opencode-py review --diff-file changes.diff        # готовый дифф из файла
cat changes.diff | opencode-py review --diff-file - # готовый дифф из stdin
opencode-py review --mr "https://gitlab.com/org/team/repo/-/merge_requests/42"
GITLAB_TOKEN=glpat-... opencode-py review --mr "https://gitlab.com/org/team/repo/-/merge_requests/42" --post
opencode-py review --fail-on major -f json         # машиночитаемый отчёт для скриптов
```

| Флаг | Описание |
|------|----------|
| `--staged` | Ревью `git diff --cached` |
| `--base <ref>` | Ревью `git diff <ref>...HEAD` |
| `--diff-file <path\|->` | Готовый unified diff из файла или stdin (git не нужен) |
| `--mr <url>` | Ревью GitLab Merge Request через REST API v4 (вложенные группы поддерживаются) |
| `--post` | Опубликовать Markdown-отчёт комментарием в MR (требует `--mr`) |
| `--task` / `-t` | Описание задачи / PR для контекста |
| `--model` / `-m` | Модель ревьюера (`WorkflowConfig(reviewer_model=...)`) |
| `--directory` / `-d` | Директория репозитория (по умолчанию `.`) |
| `--format` / `-f` | `text` (по умолчанию), `json`, `markdown` |
| `--raw` | Выводить сырой markdown даже в терминале |
| `--fail-on` | `none`, `minor`, `major`, `critical` (по умолчанию `critical`) — exit `1` при замечаниях этого уровня и выше или `approved=False` |

`-f text` формирует читаемый отчёт для терминала: цвета по уровню (только при TTY,
уважает `NO_COLOR`), перенос описаний, предложения, сводка по уровням, стоимость и
время выполнения. `-f markdown` остаётся сырым Markdown при перенаправлении в
файл/pipe или с `--post`; в интерактивном терминале форматируется как `text`, если
не задан `--raw`. Строки прогресса идут в `stderr`, поэтому `stdout` остаётся чистым
для `-f json` / `-f markdown`.

Для `--mr` задайте `GITLAB_TOKEN` (или `GL_TOKEN`) с правами `read_api`, либо `api`
для `--post`; если токен не задан, пробуются `glab auth token` и
`glab config get token --host <host>`, затем запрос без токена (для публичных
проектов). Заголовок и описание MR добавляются в контекст ревьюера. По умолчанию
ревьюер использует `opencode/big-pickle` (переопределяется через `--model`).
Пустой дифф завершается с кодом `0` без запуска OpenCode; ошибки `git`/API — с кодом `2`.

Пример интеграции с GitHub Actions:

```yaml
- uses: actions/checkout@v4
  with:
    fetch-depth: 0
- uses: actions/setup-python@v5
  with:
    python-version: "3.12"
- run: pip install opencode-py
- name: AI code review
  env:
    OPENCODE_SERVER_PASSWORD: ${{ secrets.OPENCODE_SERVER_PASSWORD }}
  run: |
    opencode-py review --base origin/${{ github.base_ref }} \
      -t "${{ github.event.pull_request.title }}" \
      -f markdown --fail-on critical >> review.md
- name: Опубликовать комментарий
  if: always()
  run: gh pr comment ${{ github.event.pull_request.number }} --body-file review.md
  env:
    GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}
```

Пример для GitLab CI:

```yaml
ai-review:
  stage: test
  image: python:3.12
  variables:
    GITLAB_TOKEN: $CI_JOB_TOKEN  # или токен с правами api
  script:
    - pip install opencode-py
    - opencode-py review --mr "$CI_MERGE_REQUEST_PROJECT_URL/-/merge_requests/$CI_MERGE_REQUEST_IID" --post --fail-on major
  rules:
    - if: $CI_PIPELINE_SOURCE == "merge_request_event"
```

## Справочник клиентской библиотеки

### One-shot (запускает сервер, спрашивает, закрывает)

```python
from opencode import opencode

answer = opencode("What is the capital of France?")
print(answer)
```

### Context manager (рекомендуется)

```python
from opencode import Opencode

with Opencode() as ai:
    answer = ai.ask("Explain dependency injection")
    print(answer)
```

### Streaming

```python
with Opencode() as ai:
    for chunk in ai.ask_stream("Write a Python function"):
        print(chunk, end="")
```

`ask_stream()` подписывается на SSE эндпоинт сервера (`GET /api/event`),
отправляет запрос и выдаёт каждый фрагмент `session.text.delta` по мере
поступления. Reasoning не выдаётся.

С `collect=True` `ask_stream()` возвращает `StreamResult` (или
`AsyncStreamResult` для async), который сохраняет `.events` и `.text`:

```python
with Opencode() as ai:
    stream = ai.ask_stream("Напиши функцию", collect=True)
    for chunk in stream:
        print(chunk, end="")
    # После итерации:
    print(stream.text)     # полный текст ответа
    print(stream.events)   # все сырые SSE события
```

`Session.prompt()` также использует поток событий внутри — отправляет
`POST /api/session/{id}/prompt`, следит за `/api/event` до завершения запуска
(`session.execution.succeeded` / `interrupted`, или выбрасывает исключение при
`failed`), затем читает ответ из `GET /api/session/{id}/context`.

#### Ответ с сырыми событиями (`collect`)

Все высокоуровневые методы принимают `collect=True` и возвращают
датакласс `OpencodeResponse` с текстом ответа и сырыми SSE событиями:

```python
from opencode import opencode, OpencodeResponse

response = opencode("Hello", collect=True)
print(response.text)       # "Hello! How can I help you?"
print(response.events)     # все SSE события из диалога
# response имеет тип OpencodeResponse
```

```python
from opencode import Opencode

with Opencode() as ai:
    session = ai.create_session()
    result = session.prompt("Say hi", collect=True)
    print(result.text)      # "Hi!"
    print(result.events)    # [StreamEvent, ...] — полный лог событий
```

Работает с: `Session.prompt()`, `Session.ask()`, `Opencode.ask()`,
`opencode()`, `async_opencode()`, `ask_stream(collect=True)`.

#### Типизированные события стриминга

Для продвинутого использования SDK предоставляет полный SSE-поток в виде
типизированных Pydantic-моделей через `parse_stream_event()`:

```python
from opencode.events import SessionTextDeltaProps, parse_stream_event

with Opencode() as ai:
    session = ai.create_session()
    stream = ai.client.event_subscribe()        # сырой SSE поток (GET /api/event)
    ai.client.session_prompt(session.id, "Hi")  # неблокирующий

    for line in stream.iter_lines():
        if not line.startswith("data:"):
            continue
        event = parse_stream_event(line[5:].strip())
        if event.session_id != session.id:     # пропускаем другие сессии
            continue
        if event.type == "session.text.delta":
            p = SessionTextDeltaProps.model_construct(**event.properties)
            print(p.delta, end="")              # типизированный доступ к .delta
        elif event.type in ("session.execution.succeeded", "session.execution.failed"):
            break
    stream.close()
```

Модели есть для всех ~100 типов событий v2 (сгенерированы из `/openapi.json`
сервера): `session.text.delta`, `session.tool.called`,
`session.execution.succeeded`, `permission.asked`, `form.created`, ...
`StreamEvent.properties` содержит объект `data` события.

Используйте `parse_typed_event()` для автоматической валидации. Полный пример
в [`examples/live/live_stream_events.py`](#интерактивный-диалог).

### Диалоги

```python
with Opencode() as ai:
    session = ai.create_session()
    msg1 = session.prompt("Suggest a project name")
    print(f"AI: {msg1}")
    msg2 = session.prompt("Now write a tagline for it")
    print(f"AI: {msg2}")
```

Модель сессии фиксируется при её создании (`Opencode(model=...)` или
`create_session(model=...)`); `session.prompt(text, model=...)` сначала
переключает её. `wait=False` только ставит промпт в очередь и возвращает
сообщение пользователя.

### Методы Session

Каждый объект `Session` предоставляет дополнительные методы:

```python
with Opencode() as ai:
    session = ai.create_session()
    session.prompt("Hello")

    # История диалога
    ctx = session.context()        # список всех сообщений
    msgs = session.messages()      # пагинированный список

    # Управление
    session.abort()                # прервать текущее выполнение
    session.compact()              # сжать историю
    session.fork()                 # форкнуть в новую сессию
    session.delete()               # удалить сессию

    # Инспекция
    session.info()                 # SessionResponse (модель, стоимость, токены, ...)
    session.diff()                 # файловые изменения от AI
```

Откат доступен через клиент: `session_revert_stage()`,
`session_revert_commit()`, `session_revert_clear()`.

### Multi-turn (keep mode)

Переиспользует сервер и сессию между вызовами:

```python
from opencode import opencode

r1 = opencode("Меня зовут Вася", keep=True)
r2 = opencode("Какое имя я назвал?", keep=True)  # помнит диалог
r3 = opencode("Хватит", keep=False)               # закрывает сервер

# Также принимает: model, port, directory, config, agent
```

### Возобновление сессии

`keep=True` живёт только внутри одного процесса Python. Но ID сессий сохраняются
на сервере opencode, поэтому диалог можно продолжить в другом запуске — даже
после перезапуска сервера:

```python
from pathlib import Path
from opencode import Opencode

with Opencode() as ai:
    session = ai.create_session()
    session.prompt("Меня зовут Вася")
    Path("session.id").write_text(session.id)

# позже, в другом процессе:
with Opencode() as ai:
    session = ai.resume(Path("session.id").read_text())
    print(session.prompt("Как меня зовут?"))
```

`AsyncOpencode.resume()` — асинхронный аналог; параметр `model=` позволяет
переключить модель при возобновлении. Неизвестный ID вызывает `OpencodeError`.
Полный пример — `examples/resume.py`.

Для переноса истории между машинами используйте `session.export()` и
`ai.import_session(transcript, session_id=...)` (или низкоуровневые
`session_export()` / `session_import()`). `session.usage()` возвращает типизированный
`SessionUsage`: заполнение контекста, лимиты аккаунта и состояние сессии.

### Управление очередью и проактивный failover

```python
with Opencode() as ai:
    session = ai.resume(saved_id)

    # Посмотреть / перенаправить / отменить ожидающие промпты
    for item in session.inbox_items():
        ...
    session.steer_inbox(item["id"])
    session.cancel_inbox(other_id)

    # Переключить модель до промпта, если лимиты почти исчерпаны
    usage = session.usage()
    reply = session.prompt(
        "Продолжим",
        delivery="steer",
        failover_model="opencode/big-pickle",
        failover_threshold=90.0,
    )
```

`failover_model=` и `delivery=` доступны также в `Session.ask()`, `Opencode.ask()`,
`ask_stream()` и их асинхронных версиях. Если какой-либо Go-счётчик лимита
помечен `limited` или достиг `failover_threshold` процентов, сессия переключается
на `failover_model` перед отправкой промпта; иначе текущая модель сохраняется.
Реактивный failover через `on_event` продолжает работать как раньше.

### Workflows (Planner → Coder → Reviewer)

`DevWorkflow` / `AsyncDevWorkflow` оркестрируют детерминированный цикл разработки
со структурированными контрактами и раздельными правами по ролям:

```python
import tempfile
from opencode import DevWorkflow, Opencode, WorkflowConfig

with tempfile.TemporaryDirectory() as root, Opencode() as ai:
    workflow = DevWorkflow(
        ai,
        directory=root,
        config=WorkflowConfig(planner_model="opencode/big-pickle", max_iterations=2),
        on_stage=lambda stage, iteration: print(stage, iteration),
    )
    result = workflow.run("Добавить функцию subtract(a, b) в calc.py")
    print(result.approved, result.iterations, result.total_cost, result.diff)
```

- **Planner** (`CodePlanner` / `AsyncCodePlanner`) работает с
  `ToolExecutor.read_only(directory)` и возвращает `ImplementationPlan` через
  `prompt_structured()`.
- **Coder** использует `ToolExecutor.safe_dev(directory)`: на первой итерации
  получает задачу и JSON-план, на следующих — список замечаний ревьюера.
- **Reviewer** (`CodeReviewer` / `AsyncCodeReviewer`) проверяет дифф в отдельной
  чистой read-only сессии и возвращает `ReviewVerdict`; пустой дифф завершается
  сразу, без вызова LLM.
- `WorkflowConfig` задаёт модели для ролей, `failover_model`, `max_iterations`
  (количество кругов доработки после ревью) и `require_non_empty_diff`.
  `WorkflowResult` содержит `approved`, `plan`, `diff`, `review`, `iterations` и
  суммарную стоимость `total_cost`.

Полный изолированный пример — `examples/workflow_demo.py`.

### Инструменты и разрешения

Инструменты (`shell`, `write`, `edit`, `read`, ...) выполняются **на сервере
opencode**. Когда правила разрешений сервера говорят `ask`, он отправляет
`permission.asked`; `Session.prompt()` отвечает на него с помощью переданного
`tool_executor`, а если его нет — отклоняет. Отклонённое разрешение завершает
запуск.

```python
r = opencode("Создай файл hello.txt", auto_tools=True)
```

`auto_tools=True` (и `Session.ask()`) используют `ToolExecutor` по умолчанию,
который спрашивает в консоли перед `shell`/`bash` и разрешает всё остальное.

```python
from opencode import Opencode, ToolExecutor

with Opencode() as ai:
    session = ai.create_session(
        # опционально: сервер спрашивает перед каждой shell-командой
        permissions=[{"action": "shell", "resource": "*", "effect": "ask"}],
    )
    msg = session.ask(
        "Напиши test.py с кодом print('hello') и запусти его",
        tool_executor=ToolExecutor(permissions={"shell": "allow"}),
        quiet=True,                             # скрыть логи инструментов
    )
```

### Низкоуровневый клиент (любой endpoint)

```python
with Opencode() as ai:
    content = ai.client.fs_read("src/main.py")
    diff = ai.client.vcs_diff()
    models = ai.client.model_list()
    session = ai.client.session_create(model="opencode/big-pickle")
    ai.client.session_prompt(session.id, "Hello")   # неблокирующий
    ai.client.session_wait(session.id)              # ждать до простоя
    messages = ai.client.session_context(session.id)
```

Все методы клиента работают с v2 API opencode (`/api/*`) и возвращают
типизированные Pydantic модели — IDE автодополнение, `.model_dump()`,
`.model_dump_json()`. Обёртка `{"data": ...}` разворачивается; пагинированные
списки (`session_list()`, `session_messages()`) возвращают `PageResponse` с
`.data` и `.cursor`. `directory` клиента передаётся как `location[directory]`.

#### Подключение к существующему серверу

Без запуска подпроцесса — напрямую к работающему `opencode serve`. Сервер v2
требует HTTP Basic auth (пользователь `opencode`); передайте пароль сервера или
задайте `OPENCODE_SERVER_PASSWORD`:

```python
from opencode import OpencodeClient

client = OpencodeClient(base_url="http://127.0.0.1:4096", password="...", directory=".")
info = client.health()   # GET /api/info -> ServerInfoResponse
```

```python
from opencode import AsyncOpencodeClient

async with AsyncOpencodeClient(base_url="http://127.0.0.1:4096", password="...") as client:
    info = await client.health()
```

`create_opencode_server()` генерирует случайный пароль и предоставляет его как
`server.password`:

```python
from opencode import OpencodeClient, create_opencode_server

server = create_opencode_server()
client = OpencodeClient(base_url=server.url, password=server.password)
```

#### Клонирование клиента

```python
client2 = client.copy(base_url="http://other:4096", timeout=60.0)

# Через with_options:
faster = client.with_options(timeout=10.0, max_retries=0)
```

#### Сырой HTTP ответ

Оборачивает любой метод клиента, чтобы также вернуть сырой `httpx.Response`:

```python
from opencode import RawResponse

with client.with_raw_response:
    raw: RawResponse = client.health()

raw.status_code              # 200
raw.headers                  # httpx.Headers
raw.content                  # bytes
raw.parsed                   # ServerInfoResponse (типизированная модель)
raw.response                 # httpx.Response (полный)
```

Контекстный менеджер сбрасывается автоматически после одного вызова. Работает
с любым методом клиента (sync и async). См. `examples/live/live_raw.py` для полного примера.

### Retry & обработка ошибок

Типизированная иерархия исключений. Все ошибки импортируются из `opencode`:

```python
from opencode import OpencodeClient, RateLimitError, InternalServerError

client = OpencodeClient(max_retries=3)  # exponential backoff + jitter

try:
    health = client.health()
    print(health.version)
except RateLimitError:
    print("too many requests — retried but failed")
except InternalServerError:
    print("server error")
```

Полная иерархия ошибок:

| Класс | HTTP статус | Когда возникает |
|-------|-------------|----------------|
| `OpencodeError` | — | Базовый класс для всех SDK ошибок |
| `APIConnectionError` | — | Ошибка сети / соединения |
| `APITimeoutError` | — | Таймаут запроса |
| `APIResponseValidationError` | — | Ответ не соответствует схеме |
| `APIStatusError` | 4xx/5xx | Базовый для HTTP ошибок |
| `BadRequestError` | 400 | Некорректный запрос |
| `AuthenticationError` | 401 | Отсутствующий или неверный пароль сервера |
| `PermissionDeniedError` | 403 | Доступ запрещён |
| `NotFoundError` | 404 | Ресурс не найден |
| `ConflictError` | 409 | Конфликт ресурсов |
| `UnprocessableEntityError` | 422 | Ошибка валидации тела запроса |
| `RateLimitError` | 429 | Превышен лимит запросов |
| `InternalServerError` | 500+ | Ошибка сервера |
| `BinaryNotFoundError` | — | Бинарник opencode не найден в PATH |
| `ServerStartupTimeoutError` | — | Сервер не запустился вовремя |

Политика retry: 408, 409, 429, 5xx и таймауты повторяются с экспоненциальной
задержкой + jitter. Заголовки `Retry-After` и `retry-after-ms` учитываются.

### Structured output (типизированный ответ)

v2 API opencode не поддерживает нативный параметр `format=` (его передача
выбрасывает `OpencodeError`), но SDK реализует **клиентский structured output**
на базе Pydantic:

```python
from pydantic import BaseModel, Field
from opencode import Opencode, StructuredOutputError

class TaskSummary(BaseModel):
    title: str
    priority: int = Field(ge=1, le=5)
    tags: list[str] = Field(default_factory=list)

with Opencode() as ai:
    summary = ai.ask_structured(
        "Кратко опиши задачу: исправить падающий тест логина перед релизом",
        TaskSummary,
        max_retries=2,
    )
    print(summary.priority, summary.title)
```

`Session.prompt_structured()` / `AsyncSession.prompt_structured()` (и обёртки
`Opencode.ask_structured()` / `AsyncOpencode.ask_structured()`) добавляют к
промпту JSON Schema модели, очищают ответ от markdown-блоков, валидируют его
через `model_validate_json()` и повторяют запрос в той же сессии до
`max_retries` раз, передавая текст ошибки валидации. Если все попытки
неудачны, выбрасывается `StructuredOutputError` с полями `.raw_response` и
`.validation_error`. Пример — `examples/structured.py`.

### Отладка

```bash
# Linux / macOS (bash/zsh)
OPENCODE_LOG=debug python my_script.py

# Windows (PowerShell)
$env:OPENCODE_LOG="debug"; python my_script.py

# Windows (cmd)
set OPENCODE_LOG=debug && python my_script.py
```

Включает подробное логирование HTTP-запросов (метод, URL, заголовки, время выполнения).

### Web UI (без зависимостей)

```bash
python web/server.py
# → открыть http://127.0.0.1:3000
```

Встроенный HTTP-сервер + прокси к `opencode serve` — никаких зависимостей кроме Python. UI работает на v2 `/api/*`: прокси сам добавляет Basic Auth и потоково передаёт `/api/event` (SSE), поэтому ответ появляется по мере генерации. Серверные инструменты автоматически подтверждаются; модель можно задать в поле в шапке или через `?model=provider/model` (по умолчанию `opencode/big-pickle`).

### Интерактивный диалог

```bash
python examples/live/live.py            # синхронный многошаговый диалог
python examples/live/live_async.py      # асинхронный многошаговый диалог
python examples/live/live_streaming.py  # стриминг диалог (переиспользование сессии)
python examples/live/live_raw.py        # демо with_raw_response (7 сценариев)
python examples/live/live_stream_events.py "Ваш запрос"  # инспекция SSE событий
python examples/demo.py            # краткий обзор v2 API
python examples/live/test_live.py       # живая проверка 36 эндпоинтов без LLM
```

Все скрипты чистят сервер при выходе через `atexit`.

### ToolExecutor (справочник)

```python
from opencode import ToolExecutor

# Ключи — действия разрешений, о которых спрашивает сервер.
# По умолчанию: shell/bash -> "ask" (вопрос в консоли), всё остальное -> "allow".
executor = ToolExecutor(
    permissions={
        "shell": "allow",     # всегда разрешать
        "edit": "deny",       # всегда отклонять
        "read": "ask",        # вызвать confirm()
    },
    confirm=lambda action, request: "rm" not in " ".join(request["resources"]),
)

session.ask("Create a project", tool_executor=executor)
executor.decide({"action": "edit"})   # -> "reject"
```

#### Готовые пресеты безопасности

Для запуска без интерактивных вопросов используйте пресеты с политикой «запрещено всё,
что явно не разрешено»:

```python
from opencode import Opencode, ToolExecutor

# Только чтение: локальные read/list/glob/grep/search; при указании directory
# блокируются выход за её пределы и файлы .env / *.pem / *.key / ~/.ssh/*.
with Opencode() as ai:
    ai.ask("Проверь README.md", tool_executor=ToolExecutor.read_only("/workspace/project"))

# Разработка внутри /workspace/project: чтение и правки только в директории;
# shell разрешает pytest / ruff / mypy / python -m pytest / git status|diff|log
# / ls / dir и отклоняет цепочки операторов и опасные команды.
with Opencode() as ai:
    ai.ask("Исправь падающие тесты", tool_executor=ToolExecutor.safe_dev("/workspace/project"))
```

### Управление бинарником

Если `opencode` не найден в PATH, SDK автоматически скачивает его в
`~/.opencode/bin/opencode`.

Порядок разрешения:
1. `PATH` — `shutil.which("opencode")`
2. `~/.opencode/bin/opencode` — ранее скачанная копия
3. GitHub releases — скачивание под текущую платформу

Поддерживаемые платформы: `win32-x64`, `win32-arm64`, `darwin-x64`,
`darwin-arm64`, `linux-x64`, `linux-arm64`.

Явное указание пути:

```python
with Opencode(opencode_binary="/custom/path/opencode") as ai:
    ...
```

### OpencodeServer (низкоуровневое управление сервером)

```python
from opencode import OpencodeServer, create_opencode_server

server = create_opencode_server(
    port=4096,
    hostname="127.0.0.1",
    timeout=30.0,
    config={"model": "opencode/big-pickle"},
    opencode_binary="/path/to/opencode",
)
print(server.url)  # "http://127.0.0.1:4096"

# Позже:
server.close()  # убивает подпроцесс
```

## Справочник конфигурации

Все параметры `Opencode()` / `AsyncOpencode()`:

| Параметр | По умолчанию | Описание |
|----------|-------------|----------|
| `model` | `None` | Имя модели, например `"opencode/big-pickle"` или `"provider/model"` |
| `hostname` | `"127.0.0.1"` | Адрес для привязки сервера |
| `port` | `None` (авто) | Порт сервера; `None` выбирает первый свободный |
| `directory` | `None` | Рабочая директория (`location` сессии и `location[directory]` во всех API вызовах) |
| `server_timeout` | `30.0` | Секунд ожидания запуска сервера |
| `client_timeout` | `300.0` | Секунд до таймаута HTTP запроса |
| `config` | `None` | Словарь конфигурации сервера |
| `opencode_binary` | `None` | Путь к бинарнику opencode (авто-скачивание если не указан) |

Все параметры keyword-only.

## Async API

### Базовое использование

```python
import asyncio
from opencode import AsyncOpencode

async def main():
    async with AsyncOpencode() as ai:
        answer = await ai.ask("Explain async/await in Python")
        print(answer)

asyncio.run(main())
```

### Async streaming

```python
async with AsyncOpencode() as ai:
    session = await ai.create_session()   # async ask_stream требует сессию
    async for chunk in ai.ask_stream("Write a poem", session=session):
        print(chunk, end="")
```

Асинхронный стриминг тоже поддерживает `collect`:

```python
async with AsyncOpencode() as ai:
    session = await ai.create_session()
    stream = ai.ask_stream("Write a poem", session=session, collect=True)
    async for chunk in stream:
        print(chunk, end="")
    print(stream.events)  # сырые SSE события
    print(stream.text)    # полный текст ответа
```

### Async диалоги

```python
async with AsyncOpencode() as ai:
    session = await ai.create_session()
    msg1 = await session.prompt("Suggest a project name")
    msg2 = await session.prompt("Now write a tagline for it")
```

### Async низкоуровневый клиент

```python
from opencode import AsyncOpencodeClient

async with AsyncOpencodeClient() as client:
    health = await client.health()
    print(health.version)  # типизированная Pydantic модель
```

### Async функция-утилита

```python
from opencode import async_opencode

result = await async_opencode("Hello", keep=True)
result2 = await async_opencode("Still there?", keep=True)
result3 = await async_opencode("Bye")

# Также принимает: model, port, directory, config, agent, auto_tools
```

## Ключевые типы

### OpencodeResponse

```python
from opencode import OpencodeResponse

response = session.prompt("Hello", collect=True)
# response.text    -> str                 (извлечённый текст ответа)
# response.events  -> list[StreamEvent]   (сырые SSE события)
```

Возвращается `Session.prompt()`, `Session.ask()`, `Opencode.ask()`,
`opencode()`, `async_opencode()` и их async-версиями при `collect=True`.

### StreamResult / AsyncStreamResult

```python
from opencode import StreamResult, AsyncStreamResult

stream = ai.ask_stream("Hello", collect=True)
# for chunk in stream:     — итерация по фрагментам текста
# stream.events            -> list[StreamEvent]  (после итерации)
# stream.text              -> str                (полный текст ответа)
```

`StreamResult` (sync) и `AsyncStreamResult` (async) оборачивают
`ask_stream(collect=True)`, собирая все SSE события для последующего
просмотра.

### Pydantic response модели

```python
from opencode.models import ServerInfoResponse, SessionResponse, PageResponse

# Сгенерированы из /openapi.json сервера; все поля опциональны, лишние сохраняются.
# Это классы BaseModel с методами:
#   .model_dump() -> dict
#   .model_dump_json() -> str
#   .model_validate(dict) -> classmethod
```

## Разработка

```bash
# Установка в editable mode
pip install -e ".[dev]"

# Запуск тестов
pytest

# Линтинг и проверка типов
ruff check src/
mypy src/

# Сборка
python -m build --wheel
```
