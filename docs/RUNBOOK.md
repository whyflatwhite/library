# Диагностика и восстановление

Инструкция для дежурного (как увидеть проблему, найти неисправный компонент, подтвердить причину по журналам и метрикам и восстановить работу). Команды даны для узла `library-dev` (контейнеры `library-dev-api-1` и `library-dev-db-1`), для `library-prod` надо заменить `dev` на `prod`.

## Где смотреть

| Что                     | Где                                                                            |
| ----------------------- | ------------------------------------------------------------------------------ |
| Дашборд                 | Grafana: `http://192.168.56.12:3000`, вход `admin`, пароль в vault              |
| Правила и тревоги       | Prometheus: `http://192.168.56.12:9090/alerts`                                 |
| Метрики приложения      | `http://192.168.56.12:8082/metrics`                                            |
| Журнал приложения       | `sudo docker logs --tail 50 library-dev-api-1`                                 |
| Состояние контейнеров   | `sudo docker ps --format "table {{.Names}}\t{{.Status}}"`                      |
| Снимок состояния        | `python3 scripts/release_state.py --app ... --prometheus ...` (см. ниже)        |

Порядок диагностики: дашборд (что именно красное) - тревога (какой компонент) - журнал (почему) - действие - повторная проверка на дашборде.

## Как читать журнал

Каждая запись - одна строка JSON. Поля: `time` (UTC), `level`, `event` (тип события), `request_id`, `message`, `method`, `path` (адрес операции), `route`, `status`, `result` (`success`, `client_error`, `server_error`), `duration_ms`.

Найти все записи одного запроса: идентификатор возвращается в заголовке ответа `X-Request-ID`.

```bash
sudo docker logs library-dev-api-1 2>&1 | grep 3f2a9c1e5b7d4a60
```

Только ошибки сервера:

```bash
sudo docker logs library-dev-api-1 2>&1 | grep '"result": "server_error"'
```

Пароли, токены и заголовки авторизации в журнал не попадают (значения таких полей заменяются на `***`).

## Тревоги

Каждая тревога описана в `observability/prometheus/alerts.yml` и проверяется модульными тестами `alerts_test.yml` (`make observability-check`).

## ApiDown

Prometheus не может собрать метрики приложения дольше минуты. Проверьте `sudo docker ps -a`: контейнер `library-dev-api-1` должен быть `Up`. Если он остановлен или перезапускается, прочитайте журнал (`docker logs`). Восстановление: `sudo docker start library-dev-api-1`; если причина в версии - верните прежний тег (см. раздел «Возврат версии» ниже).

## DatabaseDown

Приложение работает, но проверка `SELECT 1` не проходит (`library_database_up` равна 0, `/health` отвечает 503). В журнале событие `database_unavailable`. Проверьте контейнер `library-dev-db-1` и его журнал. Восстановление: `sudo docker start library-dev-db-1`, затем проверьте `/health`.

## HighErrorRate

Более 5% запросов завершаются кодом 5xx. На дашборде смотрите панель «Ошибки», в журнале - записи `"result": "server_error"` и событие `unhandled_error` с идентификатором запроса. Если ошибки начались сразу после выпуска, верните прежнюю версию (раздел «Возврат версии» ниже).

## SlowResponses

95% запросов обрабатываются дольше секунды. Сверьте с панелями «Запросы в обработке», процессора и памяти узла: узел перегружен или база отвечает медленно.

## AppContainerMissing

Контейнер `api` или `db` отсутствует в метриках контейнеров. Проверьте `sudo docker ps -a`: если контейнера нет, запустите развертывание заново (workflow Deploy или Infrastructure в режиме apply).

## ContainerRestarted

Контейнер приложения или базы перезапускался за последние 10 минут. Причину ищите в конце журнала предыдущего запуска и в `sudo docker inspect -f '{{.State.OOMKilled}}' library-dev-api-1` (`true` - не хватило памяти). Если перезапуски повторяются, это цикл аварий: не перезапускайте вслепую, сначала прочитайте журнал.

## ContainerMemoryHigh

Контейнер использует более 90% своего лимита памяти (api - 256 МБ, db - 512 МБ). Лимиты заданы в `deploy/compose.staging.yml`. Если рост постоянный, ищите утечку по журналам и панели памяти; лимит меняется только через pull request.

## DiskAlmostFull

Занято более 85% корневого раздела. Найдите причину: `df -h /`, `sudo du -xh --max-depth=1 / | sort -h | tail`, `sudo docker system df`. Безопасная очистка: `sudo -u deploy docker builder prune -f`, `sudo apt clean`. Тома с данными базы удалять нельзя.

## HostMemoryHigh

На узле занято более 90% оперативной памяти. Посмотрите `free -h` и потребление контейнеров на дашборде.

## MonitoringTargetDown

Не отвечает сборщик метрик узла или контейнеров. Проверьте `sudo docker ps` в проекте `monitoring-dev` и перезапустите стек запуском Infrastructure в режиме apply.

## Сценарии проверки

Для каждого сценария указано, как его воспроизвести, где он виден и как восстановить работу. После каждого сценария убедитесь, что все панели дашборда снова зеленые.

Команды Compose для сценариев, которым нужно пересоздать контейнеры:

```bash
export IMAGE_REPO=ghcr.io/whyflatwhite/library-api
export IMAGE_TAG=$(sudo tail -n 1 /opt/library-dev/state/history)
DC="sudo -E -u deploy docker compose -p library-dev --env-file /opt/library-dev/app.env -f /opt/library-dev/release/deploy/compose.staging.yml"
```

### Остановка БД

Воспроизведение: `sudo docker stop library-dev-db-1`. Обнаружение: панель «База данных» красная, `library_database_up` равна 0, тревога `DatabaseDown` через минуту, `curl -i http://192.168.56.12:8082/health` отвечает 503, в журнале приложения событие `database_unavailable`. Восстановление: `sudo docker start library-dev-db-1`, затем `/health` снова отвечает 200.

### Неверная конфигурация

Воспроизведение: `sudo sed -i 's/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=wrong/' /opt/library-dev/app.env`, затем `$DC up -d api`. Обнаружение: приложение не может подключиться к базе, `/health` отвечает 503, `library_database_up` равна 0, в журнале `database_unavailable`. Восстановление: запустить Infrastructure в режиме apply, Ansible вернет файл настроек из репозитория и выполнит развертывание (в итоге `changed=1`). Править файл вручную не нужно.

### Диск заполнен

Воспроизведение: посмотрите свободное место `df -h /` и создайте файл так, чтобы заняты были около 90%, но не весь диск: `sudo fallocate -l 8G /var/fill.img` (размер подберите по `df`). Обнаружение: панель «Диск» краснеет сразу, тревога `DiskAlmostFull` через 5 минут. Восстановление: `sudo rm /var/fill.img`. Не заполняйте диск до 100%: база данных может остановиться.

### Перезапуск контейнера

Воспроизведение: `sudo docker restart library-dev-api-1`. Обнаружение: на панели «Перезапуски контейнеров» значение 1, время работы контейнера сброшено, тревога `ContainerRestarted`, в журнале событие `startup`. Восстановление не требуется, достаточно убедиться, что `/health` отвечает 200.

### Превышение лимита памяти

Воспроизведение: `sudo docker update --memory 40m --memory-swap 40m library-dev-api-1`. Обнаружение: панель «Память контейнеров» у api приближается к 100%, контейнер убивается ядром и перезапускается (`sudo docker inspect -f '{{.State.OOMKilled}}' library-dev-api-1` показывает `true`), тревоги `ContainerMemoryHigh` и `ContainerRestarted`. Восстановление: `$DC up -d --force-recreate api` возвращает лимит из `deploy/compose.staging.yml` (256 МБ).

### Ошибка новой версии

Воспроизведение: выпуск с ошибкой не должен дойти до узла. Показать защиту: в ветке намеренно сломать тест, pull request краснеет и не сливается; версия, которая прошла тесты, но не проходит проверку после развертывания (`/health`, `/version`, основной сценарий), не принимается: `scripts/deploy.sh` завершается ошибкой, тег не попадает в историю принятых версий (`sudo cat /opt/library-dev/state/history`), pipeline красный. Обнаружение у работающей версии: рост доли 5xx, тревога `HighErrorRate`, записи `server_error` в журнале с идентификатором запроса. Восстановление: возврат прежней версии (раздел «Возврат версии» ниже).

### Нарушение прав доступа

Воспроизведение: `sudo chmod 0600 /opt/library-dev/app.env`, затем `$DC config -q` от имени deploy. Обнаружение: ошибка `permission denied`, развертывание не пройдет; действующие контейнеры продолжают работать. Для самого приложения нарушение доступа - запросы без токена или с чужим паролем: в журнале `login_failed` и ответы 401, на дашборде растет доля 4xx. Восстановление: Infrastructure в режиме apply вернет права `0640` и владельца (`changed=1`).

### Недоступный порт

Воспроизведение: `sudo docker stop library-dev-api-1`. Обнаружение: `curl http://192.168.56.12:8082/health` с library-app отвечает `Connection refused` (порт есть, но никто не слушает; если бы ответа не было совсем - порт фильтруется firewall), тревога `ApiDown`. Проверка на узле: `sudo ss -ltnp | grep 8082`. Восстановление: `sudo docker start library-dev-api-1`.

### Ошибка проверки сервиса

Воспроизведение: остановить базу (`sudo docker stop library-dev-db-1`) и подождать около минуты. Обнаружение: `curl -i http://192.168.56.12:8082/health` отвечает 503, контейнер api получает статус `unhealthy` (`sudo docker ps`, `sudo docker inspect -f '{{json .State.Health}}' library-dev-api-1`), проверка `check` в Ansible и `smoke_test.py` завершились бы ошибкой, поэтому выпуск не принимается. Восстановление: `sudo docker start library-dev-db-1`.

### Утечка секрета в журнал

Проверка: `curl -s -X POST http://192.168.56.12:8082/auth/login -H "Content-Type: application/json" -d '{"username":"demo","password":"Secret-for-demo-123"}'`, затем `sudo docker logs library-dev-api-1 2>&1 | grep -c Secret-for-demo-123` должно вывести `0`, а `grep login_failed` покажет событие без пароля. Защита: маскирование по именам полей и по тексту (`app/logging_config.py`), тест `test_login_password_and_token_never_reach_the_log`, сканер секретов gitleaks в CI. Если секрет все же попал в журнал: считать его скомпрометированным, заменить (vault, `ansible-vault edit`), удалить журнал контейнера пересозданием, добавить тест на этот случай.

## Возврат версии

Версия узла `dev` или `prod` задается параметром `app_image_tag` в `ansible/inventories/<окружение>/group_vars/<окружение>/main.yml`. Возврат - обычный pull request с прежним тегом (последний принятый тег виден в `sudo cat /opt/library-dev/state/history`) и запуск Infrastructure в режиме apply. Для staging на library-app работает Deploy -> Run workflow -> `rollback`.

## Состояние до и после выпуска

Снимок записывается до выпуска и после него (так видно, что изменилось).

```bash
python3 scripts/release_state.py --app http://192.168.56.12:8082 --prometheus http://192.168.56.12:9090 --label before > state-before.txt
```

После выпуска та же команда с `--label after > state-after.txt`; сравнение: `diff state-before.txt state-after.txt`.
