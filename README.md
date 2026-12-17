# Library API - учет книг, авторов, филиалов, экземпляров и их использования

Работоспособное приложение с HTTP API, реляционной базой данных и веб-интерфейсом.

## Предметная область

**Назначение**: учет книжного фонда университета - какие книги есть, у каких
авторов, в каких филиалах библиотеки, сколько экземпляров, кто и когда их брал.

**Категории пользователей**:
- Библиотекарь - регистрируется и входит в систему (логин/пароль), заводит книги, авторов, филиалы, экземпляры; выдает и принимает возврат.
- Читатель - фигурирует как имя в записи о выдаче, отдельного аккаунта не имеет.
- Администратор/деканат - смотрит отчеты (популярные книги, загрузка филиалов).

**Основные сценарии**:
1. Библиотекарь заводит автора, книгу, привязывает к факультету.
2. Библиотекарь регистрирует экземпляр книги в конкретном филиале.
3. Библиотекарь выдает экземпляр читателю (`POST /loans`).
4. Библиотекарь принимает возврат (`POST /loans/{id}/return`).
5. Администратор смотрит отчеты (`/reports/*`).

**Обязательное правило предметной области**: экземпляр нельзя выдать повторно,
пока не оформлен возврат предыдущей выдачи (см. `docs/DATA_MODEL.md`).

Сущности и связи - подробно в [`docs/DATA_MODEL.md`](docs/DATA_MODEL.md).
Описание API - в [`docs/API.md`](docs/API.md).
Правила внесения изменений - в [`docs/CONTRIBUTING.md`](docs/CONTRIBUTING.md).

## Технологический стек

- Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic (миграции), PostgreSQL 18
- pytest (тесты на изолированной SQLite in-memory БД)
- black/isort/flake8/mypy (качество кода)
- Docker + docker-compose (контейнерное окружение)
- GitHub Actions (CI: линт, тесты, сборка образа, проверка миграций)

Дополнено Ирой: используется PostgreSQL как основная база данных.
Дополнено Юлей:
проект использует FastAPI как основной веб-фреймворк


## Быстрый старт (без Docker)

Требуется установленный локально PostgreSQL.

```bash
cp .env.example .env
make setup
source .venv/bin/activate
make migrate
make run
curl http://localhost:8000/health
```

Swagger UI: http://localhost:8000/docs
Клиент: http://localhost:8000/static/index.html

## Запуск через Docker

```bash
make up
make migrate
curl http://localhost:8000/health
make down
```

## Команды

См. полный список и назначение каждой команды в [`docs/CONTRIBUTING.md`](docs/CONTRIBUTING.md#обязательные-команды-см-также-makefile).

Перед любым pull request обязательно: `make verify`.

## Структура репозитория

```
.github/
  actions/ci-tools/
    action.yml             - установка Docker CLI и Compose в заданиях CI
  workflows/
    ci.yml                 - автоматическая проверка проекта при изменениях
    infra.yml              - проверка инфраструктурного кода и ручное применение к узлам
    deploy.yml             - развертывание на staging после CI, ручной деплой тега и откат
  CODEOWNERS               - владельцы критических файлов, у которых запрашивается ревью

ansible/                   - инфраструктура как код: подготовка узлов и запуск приложения (ЛР7)
  ansible.cfg              - настройки Ansible (передача модулей по ssh, запоминание ключей узлов)
  site.yml                 - playbook: порядок применения ролей к узлам окружения
  group_vars/
    all.yml                - общие параметры всех окружений
  files/ssh/               - публичные SSH-ключи администраторов и учетной записи автоматизации
  inventories/
    dev/                   - окружение dev: узлы, окруженческие и узловые параметры, секреты (vault)
    prod/                  - окружение prod: те же файлы со своими значениями
  roles/
    common/                - индекс пакетов, базовые пакеты, имя узла
    docker/                - Docker Engine и плагин Compose из репозитория Docker
    users/                 - администраторы, учетная запись автоматизации, пользователь deploy
    ssh/                   - усиление SSH (шаблон 10-hardening.conf.j2, перечитывание sshd)
    firewall/              - ufw: открыты только SSH и порт приложения
    app/                   - каталоги, настройки окружения (шаблон app.env.j2) и запуск 
    monitoring/              - стек наблюдаемости на узле: Prometheus, Grafana (файлы из observability/)

observability/              - наблюдаемость как код
  compose.yml               - Prometheus, Grafana, node-exporter, cAdvisor
  prometheus/               - prometheus.yml, alerts.yml (правила тревог), alerts_test.yml (тесты правил)
  grafana/                  - источник данных, подключение дашбордов, дашборд library.json

scripts/deploy.sh
    check/                 - проверка /health, /version и закрытых портов после настройки

app/                       
  routers/                 - HTTP-эндпоинты API, разделенные по сущностям
    __init__.py            - обозначает routers как Python-пакет
    auth.py                - эндпоинты аутентификации и авторизации
    authors.py             - эндпоинты для работы с авторами
    books.py               - эндпоинты для работы с книгами
    branches.py            - эндпоинты для работы с филиалами/отделениями
    copies.py              - эндпоинты для работы с экземплярами книг
    faculties.py           - эндпоинты для работы с факультетами
    health.py              - проверка состояния и доступности API
    loans.py               - эндпоинты для выдачи и возврата книг
    prometheus.py           - адрес /metrics
    reports.py             - эндпоинты для формирования отчетов
  __init__.py              - обозначает app как Python-пакет
  auth.py                  - аутентификация и авторизация пользователей
  config.py                - настройки приложения и конфигурация
  crud.py                  - операции с БД и бизнес-логика
  database.py              - подключение и настройка базы данных
  logging_config.py        - журнал JSON и маскирование секретов
  main.py                  - точка входа FastAPI-приложения
  metrics.py               - метрики Prometheus
  middleware.py            - идентификатор запроса, метрики и журнал запросов
  models.py                - ORM-модели базы данных
  schemas.py               - схемы и валидация запросов/ответов

deploy/
  app-setup.sh             - развертывание сервера приложения library-app
  compose.staging.yml      - запуск приложения и БД на staging из образа в registry
  db-setup.sh              - развертывание сервера базы данных library-db
  firewall.sh              - скрипт для брандмауэра
  harden.sh                - скрипт для усиления защиты ssh
  library.env.example      - шаблон настроек приложения
  library.service          - файл службы systemd для приложения
  migrate.env.example      - шаблон настроек для миграций
  staging.env.example      - шаблон настроек staging

docs/                      
  API.md                   - описание API
  CONTRIBUTING.md          - правила по разработке проекта
  DATA_MODEL.md            - описание структуры и связей модели данных
  DEPLOYMENT.md            - развертывание приложения на двух серверах
  RUNBOOK.md               - диагностика и восстановление

migrations/                
  versions/
    0001_initial.py        - начальная схема БД: авторы, факультеты, филиалы, книги, экземпляры, выдачи
    0002_add_users.py      - таблицы пользователей и сессий
    0003_loan_due_date.py  - срок возврата выдачи (поле loans.due_at)            
  env.py                   - конфигурация и запуск миграций Alembic

scripts/
  __init__.py		   - обозначает scripts как Python-пакет
  backup.py		   - резервное копирование и восстановление БД (make backup, make restore)
  ci_db_check.sh           - проверка миграций и резервного копирования на тестовой БД
  container_check.sh       - автоматическая проверка окружения
  container_db.sh          - миграции, резервная копия и восстановление в контейнерах
  deploy.sh                - развертывание выпуска на сервере, проверка после него и откат
  observability_check.sh   - проверка конфигурации наблюдаемости
  release_state.py         - снимок состояния до и после выпуска
  smoke_test.py             - проверка работающего релиза: /health, /version, основной сценарий

static/                    - статические файлы приложения
  index.html               - HTML-страница пользовательского интерфейса

tests/                     
  conftest.py              - общие фикстуры и настройки тестов
  helpers.py               - вспомогательные функции для подготовки тестовых данных
  test_auth.py             - тесты аутентификации
  test_backup.py	   - тесты резервного копирования и восстановления
  test_books.py            - тесты работы с книгами
  test_ci_config.py        - проверка, что обязательные правила CI не ослаблены
  test_container_rules.py  - статические проверки запретов: latest, root, секреты, healthcheck, порты, лимиты
  test_db_integration.py   - интеграционные тесты с БД: ограничения, изоляция данных
  test_deploy_config.py    - проверка правил развертывания: образ без сборки, настройки вне образа, откат
  test_health.py           - тесты health-check эндпоинта
  test_health_degraded.py  - тесты деградировавшего состояния health-check
  test_infra_config.py     - проверка правил инфраструктурного кода: секреты, порты, права, pipeline
  test_loan_renewal.py     - тесты продления выдачи
  test_loans.py            - тесты работы с выдачей/арендой книг
  test_loans_rules.py      - тесты правил выдачи и возврата, срока возврата
  test_logging.py          - тесты журналирования
  test_metrics.py          - тесты метрик
  test_observability_config.py - тесты конфигурации наблюдаемости
  test_release_state.py    - тесты снимка состояния до и после выпуска
  test_migrations.py       - тесты миграций на чистой и заполненной БД
  test_schemas.py          - тесты валидации и граничных значений
  test_smoke_script.py     - тесты скрипта проверки релиза
  test_version.py          - тесты эндпоинта /version

.dockerignore              - список файлов, которые не попадут в сборку
.env.example               - пример переменных окружения и настроек проекта
.gitattributes		   - правила переводов строк (скрипты .sh всегда с LF)
.gitignore                 - список файлов, которые Git не должен отслеживать
Dockerfile                 - инструкция сборки Docker-образа приложения
Makefile                   - единый интерфейс команд проекта
README.md                  - основная документация и инструкция по проекту
alembic.ini                - конфигурация Alembic для миграций БД
docker-compose.yml         - запуск API и PostgreSQL в Docker-контейнерах
pyproject.toml             - основная конфигурация Python-проекта и инструментов
requirements-dev.txt       - зависимости для разработки и тестирования
requirements.txt           - основные зависимости Python-приложения
setup.cfg                  - дополнительная конфигурация Python-инструментов
```
