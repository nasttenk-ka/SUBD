# Чеклист соответствия ТЗ

## Первый семестр
1. Предметная область и ТЗ: `docs/technical_spec.md`  
2. ER и описание сущностей: `docs/er_description.md`  
3. Физическая структура БД: `sql/01_schema.sql`  
4. Манипуляции данными: `sql/02_dml.sql`  
5. Запросы выборки: `sql/03_selects.sql`  
6. Журналирование и интерфейсы: MongoDB-логирование в `app.py`, wireframes в `docs/wireframes.md`, SQL-логирование в `sql/04_logging_queries.sql`  
7. Приложение + тестовые данные + индексы: `app.py`, автосидинг, `docs/index_justification.md`  
8. Руководство пользователя: `docs/user_guide.md`

## Второй семестр
1. JWT + Redis blacklist (3 ошибки, TTL 10 минут): `app.py`, route `/login`  
2-3. Redis cache layer + TTL + invalidation: `cache:*`, `invalidate_by_prefix` в `app.py`  
4. MongoDB-хранилище логов + TTL + фильтрация: route `/logs`, `setup_mongo_indexes`  
5. MongoDB Aggregation reports + export JSON/CSV: route `/reports`  
6. Консистентность: Redis-сессии (`session:*`), pub/sub (`data_changes`, `/pubsub/events`)  
7. Руководства: `docs/user_guide.md`, `docs/install_guide.md`
