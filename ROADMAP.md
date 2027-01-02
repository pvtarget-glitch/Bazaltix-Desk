# Bazaltix Desk · Roadmap

0.12.0 · Карточка клиента в Hub. Показываются обращения, привязанные к заказу текущей CRM. Сотрудник видит назначенные ему и свободные обращения, администратор — все.

0.11.0 · Поиск в Hub 0.22.0. Обращения по теме, имени, контакту или номеру с #. Сотрудник видит свои и неназначенные обращения, администратор — все.

0.10.0 · Назначенные обращения в персональном рабочем столе Hub.

0.9.0 · Центр уведомлений Hub. Desk показывает в Hub сообщения клиентов. Сотруднику видны назначенные ему обращения и общая очередь без исполнителя, администратору доступны все обращения. Тексты и вложения остаются в Desk.

0.8.0 · Очередь уведомлений ticket.created в Notify без передачи текста и контактов.

0.7.0 · Создание обращений из Flow.

0.6.0 · Автоматическое назначение и закрытие обращений от Monitor.

[README](README.md) · [English](#english) · [Bazaltix](https://github.com/pvtarget-glitch/Bazaltix-Foundation/blob/main/CATALOG.md)

В 0.5.0 добавлены ручная привязка заказа и чтение публичной переписки в CRM.

В 0.3.0 добавлены живая переписка, отметки прочтения и переподключение.

В 0.2.0 добавлены интеграции Forms и CRM, уведомления команды, личные чаты Telegram, журнал и статистика.

- [x] **1.** Создать очередь тикетов с категориями, приоритетами и исполнителями.
- [x] **2.** Разделить публичные ответы и внутренние заметки. Добавить вложения и шаблоны ответов.
- [x] **3.** Виджет, почтовые уведомления команды и личные текстовые чаты Telegram.
- [ ] Приём входящей почты и передача вложений через Telegram.
- [x] **4.** Добавить базу знаний, контроль времени ответа и страницу статуса обращения.
- [x] **5.** Проверить, что клиент видит только своё обращение и не получает внутренних комментариев.

### Сценарий приёмки

Клиент пишет через виджет на сайте. Оператор назначает исполнителя, оставляет внутренний комментарий и отправляет ответ. Клиент открывает его по ссылке, полученной при подаче обращения.

Сначала проверить этот сценарий без дополнительных интеграций. После отключения связанного сервиса локальные данные должны оставаться доступными.

## English

Desk 0.6.0 accepts optional Monitor incidents, assigns high-priority tickets to MONITOR_AGENT (default admin) and closes them with a downtime note on recovery. Configure MONITOR_KEY via Hub or follow the Monitor README.

Version 0.5.0 adds manual order linking and scoped conversation history in CRM.

Version 0.3.0 adds live chat, read receipts and reconnection.

Version 0.2.0 adds Forms and CRM connections, staff notifications, Telegram chats, audit history and reporting.

- [x] **1.** Build a ticket queue with categories, priorities and assignees.
- [x] **2.** Separate public replies from internal notes. Add attachments and saved replies.
- [x] **3.** Widget, email alerts and private Telegram text chats.
- [ ] Inbound email and Telegram attachments.
- [x] **4.** Add a knowledge base, response time tracking and a ticket status page.
- [x] **5.** Verify that customers see only their own tickets and never receive internal notes.

### Acceptance scenario

A customer writes through a website widget. An agent assigns the ticket, leaves an internal note and sends a reply. The customer uses the private link issued on submission.

Verify the standalone scenario before enabling any optional integration. After disconnecting a partner, local data must remain accessible.
