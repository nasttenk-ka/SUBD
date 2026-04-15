# OrderFlow — лабораторный проект SUBD

Веб-приложение на Flask c реляционной БД (SQLite), Redis и MongoDB.

Проект доведен под требования двух семестров:
- авторизация в парадигме JWT;
- Redis blacklist при 3 неверных попытках входа (TTL 10 минут);
- Redis-кеширование (пользователи/роли, каталоги, частые SELECT, аналитика, сессии);
- инвалидация кеша при INSERT/UPDATE/DELETE;
- журналирование операций и ошибок в MongoDB;
- MongoDB-агрегации + экспорт отчетов JSON/CSV;
- Redis pub/sub для уведомлений об изменениях.

## Быстрый запуск

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
docker run -d --name subd-redis -p 6379:6379 redis:7
docker run -d --name subd-mongo -p 27017:27017 mongo:7
python app.py
```

Открыть: `http://127.0.0.1:5000`

Тестовые пользователи:
- `admin / admin123`
- `user1 / user123`

## Структура артефактов 
- ТЗ: `docs/technical_spec.md`
- ER и сущности: `docs/er_description.md`
- SQL-схема: `sql/01_schema.sql`
- DML: `sql/02_dml.sql`
- SELECT: `sql/03_selects.sql`
- Логирование SQL (1 семестр): `sql/04_logging_queries.sql`
- Обоснование индексов: `docs/index_justification.md`
- Руководство пользователя: `docs/user_guide.md`
- Руководство по установке: `docs/install_guide.md`
- Чеклист соответствия ТЗ: `docs/tz_checklist.md`


# Что покзазывать на защите лр
-Flask + SQLite + Redis + MongoDB.,Авторизация JWT + blacklist

-Открыть /login.(3 раза неверный пароль для пользователя.,Показать сообщение блокировки на 10 минут.,Затем успешный вход под admin / admin123.,Управление пользователями)

/users: создать пользователя USER, потом удалить.
Пояснить роли ADMIN и USER.
CRUD заказов + международные порты

/orders: создать заказ, выбрать услуги и порт (Rotterdam/Singapore/Los Angeles).
Изменить статус заказа, затем удалить заказ.
Кэш Redis + инвалидация

Объяснить ключи cache:*, session:*.
После CRUD действий показать, что данные на UI актуальные (кэш инвалидируется).
Журналирование MongoDB

/logs: показать события AUTH_EVENT, USER_ACTION, DB_QUERY, APP_ERROR.
Применить фильтр по пользователю/типу.
Агрегационные отчеты + экспорт

/reports: показать activity, top10, CRUD, trends, anomalies.
Нажать экспорт JSON/CSV для одного-двух отчётов.
Консистентность и pub/sub

/pubsub/events: показать последние события изменений.
Кратко: подходит для нескольких инстансов.