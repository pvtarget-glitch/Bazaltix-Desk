<img src="assets/logo.svg" alt="Bazaltix Desk" width="72" height="72">

# Bazaltix Desk

**0.1.0** · [English](#english) · [Roadmap](ROADMAP.md) · [MIT](LICENSE) · `#06B6D4`

Служба поддержки для небольшой команды. Клиенты пишут через форму на сайте и следят за обращением по личной ссылке. Операторы работают в общей очереди. Один контейнер, SQLite, без обязательных внешних сервисов.

![Очередь и переписка на тестовых данных](assets/preview.png)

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

### Время ответа

Очередь и открытая карточка обновляются каждые 20 секунд, клиентская страница каждые 15 секунд. При наличии черновика Desk предложит загрузить изменения вручную. Одновременная правка устаревшей версии отклоняется.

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

Почтовый и Telegram-каналы, готовые подключения Forms и CRM запланированы. В 0.1.0 уведомления о новых ответах доступны на странице обращения.

## English

Bazaltix Desk is a standalone help desk with a Russian interface. Run `./setup.sh` with Docker Compose v2 and OpenSSL. Sign in as `admin` at [localhost:8110](http://127.0.0.1:8110) using the generated password. Keep the .env file private. The [customer form](http://127.0.0.1:8110/widget) issues a private bearer link. Anyone with that link can read and reply to that conversation. Save the link before closing the form.

All agents share one queue. Only administrators manage users and saved replies. Notes and their attachments are staff-only. Published articles appear in the widget. Back up the entire /app/data volume while the service is stopped. Set WIDGET_ORIGIN to the embedding site's origin, use HTTPS and configure rate limits before exposing the service. CRM, Forms, email and Telegram connectors are on the [roadmap](ROADMAP.md#english).

## Bazaltix

[Каталог приложений · Application catalog](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

[Foundation](https://github.com/pvtarget-glitch/Bazaltix-Foundation) · [CMS](https://github.com/pvtarget-glitch/Bazaltix-CMS) · [CRM](https://github.com/pvtarget-glitch/Bazaltix-CRM) · [Forms](https://github.com/pvtarget-glitch/Bazaltix-Forms) · [Docs](https://github.com/pvtarget-glitch/Bazaltix-Docs) · [Portal](https://github.com/pvtarget-glitch/Bazaltix-Portal) · [Analytics](https://github.com/pvtarget-glitch/Bazaltix-Analytics) · [Monitor](https://github.com/pvtarget-glitch/Bazaltix-Monitor) · [Hub](https://github.com/pvtarget-glitch/Bazaltix-Hub) · [Flow](https://github.com/pvtarget-glitch/Bazaltix-Flow)
