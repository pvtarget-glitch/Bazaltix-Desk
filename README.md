<img src="assets/logo.svg" alt="Bazaltix Desk" width="72" height="72">

# Bazaltix Desk

**0.10.0** · [English](#english) · [Roadmap](ROADMAP.md) · [MIT](LICENSE) · `#06B6D4`

Служба поддержки для небольшой команды. Клиенты пишут через форму на сайте и следят за обращением по личной ссылке. Операторы работают в общей очереди. Один контейнер, SQLite, без обязательных внешних сервисов.

![Очередь и переписка на тестовых данных](assets/preview.png)

## Мои задачи в Hub 0.21.0

После настройки [единого входа](https://github.com/pvtarget-glitch/Bazaltix-Hub/blob/main/SSO.md) сотрудник видит до 30 собственных незакрытых обращений. Для общей очереди используйте Desk. Hub получает номер, статус, приоритет и время обновления. Открытие задачи ведёт в переписку. Действие «Оставить обращение» открывает публичную клиентскую форму. Для автономной работы ничего менять не нужно.

## Личная лента [Hub 0.19.0](https://github.com/pvtarget-glitch/Bazaltix-Hub/blob/main/SSO.md)

Desk показывает в Hub сообщения клиентов. Сотруднику видны назначенные ему обращения и общая очередь без исполнителя, администратору доступны все обращения. Тексты и вложения остаются в Desk.

Подключение по желанию. Настройте единый вход и назначьте пользователю локальную учётную запись. Hub запрашивает до 30 событий за последние 30 дней. Для самостоятельной работы ничего менять не нужно.

## Создание обращений из Flow

На карте Hub 0.14.0 выберите Flow → Desk и разрешите создание обращений. При ручной установке задайте отдельный FLOW_WRITE_KEY из `openssl rand -hex 32` в .env обоих приложений. В Flow укажите DESK_URL. Перезапустите изменённые приложения. Ключ FLOW_KEY сохраняет только право чтения событий.

POST /api/v1/flow/tickets принимает заголовки X-Flow-Write-Key и Idempotency-Key (32 строчные шестнадцатеричные цифры) и поля name, contact, subject, text. Повтор с тем же ID возвращает прежний номер. Flow запрещает создание обращения по событию Desk для предотвращения цикла.

## Установка на Linux

Нужны Docker с Compose v2 и OpenSSL.

```bash
git clone https://github.com/pvtarget-glitch/Bazaltix-Desk.git
cd Bazaltix-Desk
./setup.sh
```

- [Панель оператора](http://127.0.0.1:8110/) · логин `admin`. Скрипт один раз выводит случайный пароль и сохраняет его в `.env`. Не публикуйте файл.
- [Форма клиента](http://127.0.0.1:8110/widget) · вход не требуется.
- [Состояние сервиса](http://127.0.0.1:8110/api/health) · версия и проверка доступа к БД.

Если репозиторий уже клонирован, перейдите в его папку и выполните `git pull --ff-only && ./setup.sh`. Перед обновлением сделайте резервную копию.

## Первое обращение

1. Откройте виджет, отправьте вопрос и сохраните личную ссылку. Клиенту не нужна учётная запись. Имя и тема обязательны, контакт можно оставить пустым.
2. В панели откройте «Команда и ответы». Добавьте оператора с уникальным логином и паролем от 12 символов. Все операторы видят всю очередь. Только администратор управляет командой и шаблонами.
3. Назначьте исполнителя, выберите категорию и приоритет. Сохраните изменения. Для коллег добавьте внутреннюю заметку. Затем напишите публичный ответ.
4. Вернитесь к клиентской ссылке. Проверьте ответ. Если клиент напишет после закрытия, обращение снова попадёт в работу.

Доступ к личной ссылке даёт возможность читать переписку и отвечать. В базе хранится хеш ключа. Восстановление потерянной ссылки пока не предусмотрено. Вложения внутренних заметок доступны только сотрудникам. Разрешён один файл PNG, JPEG, TXT или PDF до 2 МиБ на сообщение. Проверяется расширение и размер. Антивирусной проверки нет.

Шаблон можно вставить в ответ и отредактировать до отправки. Отметка «Опубликовать в виджете для всех» делает текст общедоступной статьёй. Публикуйте только материалы без данных клиентов.

## Переписка в реальном времени

Откройте диалог в двух окнах под разными ролями. «На связи» означает, что подключён WebSocket. При наборе ответа собеседник видит «Печатает…». Для отправки нажмите Ctrl+Enter или ⌘+Enter. Обычный Enter вставляет новую строку.

«Отправлено» означает, что сервер сохранил сообщение. «Прочитано» появляется, когда последнее входящее сообщение видно в открытом диалоге на активной вкладке. Операторы делят отметку прочтения. Клиент не видит внутренние заметки и индикатор их набора. Для Telegram подтверждения прочтения не предусмотрены. Входящие сообщения не стирают набираемый ответ. При одновременной правке свойств сервер отклоняет устаревшую версию.

Звук и системные уведомления включаются по отдельности. Браузер должен разрешить уведомления. Они приходят по WebSocket при открытой фоновой вкладке без текста сообщения. При разрыве соединения включается «Автообновление» раз в 5 секунд на видимой вкладке. После переподключения история загружается с сервера. Для отправки нужен доступ к HTTP API.

Используйте один процесс Uvicorn на установку. Для Nginx добавьте в соответствующий блок server правило для WebSocket, сохранив существующие настройки доступа и HTTPS.

```nginx
location ^~ /api/live {
    proxy_pass http://127.0.0.1:8110;
    proxy_http_version 1.1;
    proxy_set_header Host $http_host;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_read_timeout 75s;
}
```

### Время ответа

Таймер идёт от первого сообщения без ответа. Заметки его не останавливают. Публичный ответ переводит обращение в «Ждём клиента». В этом состоянии и после закрытия таймер отключён. Рабочие часы и выходные пока не учитываются.

## Виджет для сайта

Для локальной проверки достаточно открыть `/widget`. Для внешнего сайта разместите Desk за HTTPS-прокси на отдельном домене. В существующем `.env` укажите адрес сайта, который будет встраивать виджет, затем повторите `./setup.sh`.

```dotenv
DESK_PORT=8110
RESPONSE_HOURS=4
WIDGET_ORIGIN=https://www.example.org
```

Пример для сайта www.example.org с Desk на support.example.org

```html
<iframe src="https://support.example.org/widget" title="Поддержка"
        width="100%" height="790" loading="lazy"
        allow="clipboard-write" referrerpolicy="no-referrer"></iframe>
```

По умолчанию встраивание разрешено только на своём домене. Адрес WIDGET_ORIGIN задаёт один дополнительный источник без пути. Панель оператора запрещает встраивание.

В Compose опубликован только порт на 127.0.0.1. При внешнем доступе настройте лимиты запросов по IP и размер тела 3 МиБ на прокси. Приложение использует адрес непосредственного соединения, поэтому за прокси встроенные лимиты могут быть общими. Создание обращений публичное. Для открытого интернета предусмотрите защиту от спама, мониторинг диска и политику хранения данных. Не записывайте заголовки Authorization и X-Ticket в журналы.

## Данные и резервная копия

База с сообщениями, файлами, шаблонами и сотрудниками находится в томе `tickets` в /app/data. Встроенного шифрования диска нет. Не удаляйте том при обновлении. Сессии операторов хранятся в памяти до 12 часов и сбрасываются после перезапуска. Клиентские ссылки остаются действительными.

```bash
backup="$HOME/desk-backup-$(date +%Y%m%d-%H%M%S)"
mkdir -m 700 "$backup" && docker compose stop desk && docker compose cp desk:/app/data/. "$backup/"
docker compose start desk
```

## Разработка

```bash
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
python -m unittest -v
export ADMIN_PASSWORD="$(openssl rand -hex 16)"
printf '%s\n' "$ADMIN_PASSWORD"
uvicorn main:app --host 127.0.0.1 --port 8110
```

Используйте один процесс. Манифест доступен на `/.well-known/bazaltix.json`. Для создания обращения через API отправьте JSON с полями `name`, `subject`, `text` на `POST /api/v1/tickets`. Ответ содержит `id` и секрет `key`. Передайте клиенту ссылку вида `https://support.example.org/widget#KEY`, заменив KEY полученным ключом. Для чтения доступен `GET /api/v1/customer` с заголовком `X-Ticket: KEY`. Не публикуйте ключи в общих каналах.

## Обзор и история

![Показатели команды, каналы и журнал действий](assets/report.png)

Администратору доступен «Обзор» за последние 7, 30 или 90 суток. Верхние карточки относятся к обращениям, созданным за выбранный период. Среднее время первого ответа считается по заявкам, уже получившим публичный ответ. Для импортированных заявок отсчёт начинается с появления в Desk.

Таблица команды считает действия за период, включая ответы на старые обращения. Число обращений с ответом считается отдельно для каждого сотрудника. Два закрытия одного обращения после повторного открытия дают два события. В журнале фиксируются авторы и время действий без текста сообщений. В карточке доступны последние 100 событий по заявке.

При обновлении с 0.1.0 Desk создаёт дополнительные таблицы. Старые заявки и ссылки сохраняются. Журнал и статистика действий команды начинают накапливаться после обновления.

## Подключения по желанию

Сначала запустите Desk. Добавьте нужные строки из [.env.example](.env.example) в уже созданный `.env`, сохранив ADMIN_PASSWORD. Примените изменения командой `./setup.sh`. Для установки на одном Docker-хосте проверьте названия сетей через `docker network ls`. Подключённые приложения должны быть запущены. Для разных серверов вместо переменной NETWORK укажите соответствующий FORMS_URL или CRM_URL вида `https://forms.example.org`, без пути и /api. Используйте только доверенные адреса.

### Forms

```dotenv
FORMS_NETWORK=bazaltix-forms_default
FORMS_ID=
FORMS_PASSWORD=
```

Укажите ID одной формы из её публичной ссылки и пароль администратора Forms. Это доступ к учётной записи Forms, поэтому ограничьте доступ к файлу настроек. Синхронизация начинается при старте и повторяется через 90 секунд. При первом запуске импортируются до 50 последних ответов, далее только новые ответы и обновления ожидаемых заказов. Для ручной проверки откройте «Обзор» → «Получить ответы Forms».

Повторный импорт того же ID ответа не создаёт дубликат. Файл остаётся в Forms. В карточке обращения можно выпустить личную ссылку и передать её клиенту вручную. Предыдущая ссылка сразу перестаёт действовать. Перед передачей проверьте содержимое обращения и адрес Desk в браузере.

### CRM

```dotenv
CRM_NETWORK=bazaltix-crm_default
CRM_KEY=
```

Создайте отдельный ключ с правами `orders:create` и `orders:status`. Применяйте один и тот же источник при повторной отправке. Оператор выбирает «Создать заказ CRM» и проверяет телефон. Передаются только имя, тема и номер телефона. При отсутствии подтверждения Desk сохраняет исходный запрос и повторяет его с тем же идентификатором. После создания нажмите «Обновить этап».

Если заказ уже отправляется из Forms, создание вручную блокируется. Desk получает ID при синхронизации. В случае ошибки повторите отправку в Forms. Оба приложения должны использовать одну организацию CRM.

### Просмотр обращений в CRM

Desk 0.5.0 и CRM 1.1.0-beta.5 поддерживают отдельное подключение для чтения переписки. Пользователи могут работать с обоими продуктами без Hub. По умолчанию просмотр из CRM выключен.

1. Создайте резервные копии обоих приложений. Владелец CRM в разделе «Интеграции → API» создаёт отдельный ключ с правом `orders:status`. Для создания новых заказов из Desk дополнительно нужно `orders:create`. Если рабочий CRM_KEY с нужными правами уже сохранён в Desk, он будет использован повторно.
2. Обновите две запущенные стандартные установки Docker Compose в соседних каталогах.

```bash
cd ~/Projects/Bazaltix-Desk &&
git pull --ff-only &&
git -C ../Bazaltix-CRM pull --ff-only &&
python3 link_crm.py enable
```

3. При запросе вставьте ключ CRM в терминале. Скрипт проверит его по хешу в локальной базе CRM, определит организацию, создаст отдельный ключ чтения, обновит оба файла .env и пересоберёт сервисы. После ошибки сборки устраните причину и повторите команду.
4. В CRM скопируйте **ID заказа** из сохранённой карточки. В Desk под администратором откройте нужное обращение, нажмите **Привязать существующий заказ**, вставьте ID и проверьте клиента перед подтверждением. Ручную связь можно удалить кнопкой **Отвязать заказ**. Привязка не создаёт дубликаты клиентов и заказов. Уже связанные заказы из Desk и Forms появляются автоматически, если адрес CRM совпадает с сохранённым.
5. В CRM владелец выбранной организации открывает **Bazaltix Desk** в карточке клиента или заказа. Доступны статус обращения, переход к заказу и публичные сообщения. Вложения обозначаются без имени и содержимого. Заметки, личные ссылки, контакты из заявки и журнал действий остаются в Desk. Просмотр не меняет отметки прочтения. Обновление выполняется по кнопке. После удаления привязки обновите список.

Чтобы отключить чтение в CRM, выполните `python3 link_crm.py disable`. Это сохраняет связи, переписку и исходящий CRM_KEY. Отзыв исходящего ключа сам по себе не отключает чтение. Чтобы полностью разъединить продукты, отключите чтение, отзовите ключ в CRM, уберите CRM_KEY и CRM_NETWORK из .env Desk и перезапустите Desk командой `./setup.sh`.

Для раздельных хостов задайте CRM_URL и CRM_KEY в Desk. Сгенерируйте отдельное значение командой `openssl rand -hex 32` и укажите одинаковый CRM_DESK_KEY в обоих .env. В CRM укажите CRM_DESK_ORG с UUID организации и CRM_DESK_URL с HTTPS-адресом Desk без пути и завершающего слеша. Пересоздайте контейнеры. Храните ключи и резервные копии в закрытом месте. Используйте один экземпляр Desk для одной доверенной организации.

### Telegram

Задайте `TELEGRAM_TOKEN` выделенного бота из @BotFather. Для него нужен исходящий доступ к Telegram, без конкурирующего обработчика или активного webhook. Используется long polling. Клиент пишет боту в личном чате, проверяет состояние через `/status`. Новое сообщение после закрытия заводит следующее обращение. Публичный ответ уходит в тот же чат. Группы и вложения Telegram пока не поддерживаются. Заметки остаются в Desk.

### Почта для команды

```dotenv
SMTP_HOST=smtp.example.org
SMTP_PORT=465
SMTP_USER=
SMTP_PASSWORD=
SMTP_FROM=desk@example.org
SMTP_TO=support@example.org
PUBLIC_URL=https://support.example.org
```

Используйте SMTP с TLS с начала соединения. Укажите служебного получателя. В уведомлении о новом обращении или сообщении есть номер и, если указан PUBLIC_URL, ссылка в панель с обязательным входом. Текст переписки не пересылается. Входящая почта не обрабатывается.

Telegram и почта используют локальную очередь. После шести неудачных попыток задание останавливается. Устраните причину и нажмите «Повторить отправку» в обзоре. Смена бота или почтового адресата не перенаправляет старые сообщения новому получателю. После сетевого сбоя возможна повторная доставка. Отметка «Настроено» означает наличие конфигурации, успешная доставка проверяется отдельно.

## События для Flow

В 0.6.1 добавлен необязательный источник для [Flow](https://github.com/pvtarget-glitch/Bazaltix-Flow). Задайте одинаковый отдельный FLOW_KEY в обоих .env через `openssl rand -hex 32` и запустите ./setup.sh в обоих каталогах. GET /api/v1/flow/tickets с X-Flow-Key возвращает текущий номер, а с ?after=N до 100 следующих номеров с категорией и приоритетом на момент чтения. Текст и контакты не передаются. Без ключа доступ закрыт.

## Инциденты Monitor

Подключите [Monitor 0.2.0](https://github.com/pvtarget-glitch/Bazaltix-Monitor) на карте Hub 0.12.1 или задайте общий ключ по инструкции Monitor. Без MONITOR_KEY приём отключён. Ключ в заголовке X-Monitor-Key разрешает проверку связи через GET /api/v1/monitor/check и передачу событий через POST /api/v1/monitor/incidents.

Для новых обращений задайте логин действующего сотрудника в настройках Desk в Hub или через MONITOR_AGENT в .env. По умолчанию и при недоступном исполнителе используется администратор. При сбое в очереди появится техническое обращение высокого приоритета. Почтовое уведомление идёт на общий SMTP_TO, если оно настроено. Восстановление добавляет внутреннюю заметку о длительности и закрывает обращение. Повторная доставка того же события не дублирует запись.

## Прямые уведомления через [Notify](https://github.com/pvtarget-glitch/Bazaltix-Notify)

Для локального подключения доступен [мастер Hub 0.19.0](https://github.com/pvtarget-glitch/Bazaltix-Hub#notify). Обновите Notify до 0.4.0, добавьте получателя, откройте на карте Desk → Notify и нажмите «Подключение». Агент настроит ключ и перезапустит Desk после подтверждения. При первой автоматической настройке не создавайте одноимённый источник вручную.

**Ручная настройка**

Создайте источник Desk в Notify 0.2.0 и правило ticket.created. При локальной установке рядом с Notify добавьте в .env Desk две строки, подставив выданный ключ.

```dotenv
NOTIFY_NETWORK=bazaltix-notify_default
NOTIFY_KEY=ключ_источника_Desk
```

Имя сети соответствует стандартному имени проекта Compose для каталога Bazaltix-Notify. Для удалённой установки вместо NOTIFY_NETWORK задайте NOTIFY_URL с HTTPS-адресом сервера. Выполните `./setup.sh`. Создайте новое обращение и откройте историю Notify. Передаётся только номер обращения. Событие создаётся для всех каналов, в том числе для входящих из Flow и Monitor. Учитывайте это при настройке параллельных маршрутов. Действует ограничение в пять попыток.

## English

Optional Hub 0.19.0 inbox integration uses existing SSO mappings. Local operation is unchanged.

Desk 0.9.0 optionally sends new ticket numbers to Notify. Set NOTIFY_NETWORK and NOTIFY_KEY as above and run ./setup.sh.

Use a separate FLOW_WRITE_KEY for creating tickets. FLOW_KEY remains read-only.

Desk 0.6.0 accepts optional Monitor incidents, assigns high-priority tickets to MONITOR_AGENT (default admin) and closes them with a downtime note on recovery. Configure MONITOR_KEY via Hub or follow the Monitor README.

Bazaltix Desk is a standalone help desk with a Russian interface. Run `./setup.sh` with Docker Compose v2 and OpenSSL. Sign in as `admin` at [localhost:8110](http://127.0.0.1:8110) using the generated password. Keep the .env file private. The [customer form](http://127.0.0.1:8110/widget) issues a private bearer link. Anyone with that link can read and reply to that conversation. Save the link before closing the form.

All agents share one queue. Only administrators manage users and saved replies. Notes and their attachments are staff-only. Published articles appear in the widget. Back up the entire /app/data volume while the service is stopped. Set WIDGET_ORIGIN to the embedding site's origin, use HTTPS and configure rate limits before exposing the service. Version 0.2.0 adds team metrics, an activity log, optional CRM order creation and status, automatic import from one Forms form (up to 50 recent replies on first sync), private Telegram text chats and SMTP alerts for staff. Configure only the required channels in .env and run ./setup.sh again.

Version 0.5.0 adds manual order linking and optional read-only ticket history in CRM client and order cards. Run `python3 link_crm.py enable` for standard sibling installations. Use `disable` to revoke read access without removing outgoing order integration.

Version 0.3.0 adds WebSocket updates, typing indicators, read receipts and optional alerts. Use one worker and forward WebSocket upgrades for /api/live. Visible tabs poll every five seconds when disconnected.

## Bazaltix

[Каталог приложений · Application catalog](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

[Foundation](https://github.com/pvtarget-glitch/Bazaltix-Foundation) · [CMS](https://github.com/pvtarget-glitch/Bazaltix-CMS) · [CRM](https://github.com/pvtarget-glitch/Bazaltix-CRM) · [Forms](https://github.com/pvtarget-glitch/Bazaltix-Forms) · [Docs](https://github.com/pvtarget-glitch/Bazaltix-Docs) · [Portal](https://github.com/pvtarget-glitch/Bazaltix-Portal) · [Analytics](https://github.com/pvtarget-glitch/Bazaltix-Analytics) · [Monitor](https://github.com/pvtarget-glitch/Bazaltix-Monitor) · [Hub](https://github.com/pvtarget-glitch/Bazaltix-Hub) · [Flow](https://github.com/pvtarget-glitch/Bazaltix-Flow)


## Единый вход через Bazaltix Hub

По умолчанию выключен. Для подключения используйте [инструкцию Hub](https://github.com/pvtarget-glitch/Bazaltix-Hub/blob/main/SSO.md) и команду `python3 pair.py enable desk` в каталоге Hub. Укажите логин действующего сотрудника. Права остаются такими же, как при локальном входе. Билет действует 30 секунд и используется один раз. Сеанс продукта действует до 15 минут. Локальный вход продолжает работать при остановке Hub. Не публикуйте .env и резервные копии.

Optional [Hub sign-in](https://github.com/pvtarget-glitch/Bazaltix-Hub/blob/main/SSO.md) is disabled by default. Local authentication remains independent. Hub grants an existing local identity for up to 15 minutes.
