-- Базовые SQL-запросы журнала в реляционной БД для 1 семестра (пример)
-- Во 2 семестре журнал перенесен в MongoDB.

CREATE TABLE IF NOT EXISTS audit_log_rel (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    action_type TEXT NOT NULL,
    entity_name TEXT,
    record_id INTEGER,
    details TEXT,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO audit_log_rel (user_id, action_type, entity_name, record_id, details)
VALUES (1, 'LOGIN', 'users', 1, 'Успешный вход');

INSERT INTO audit_log_rel (user_id, action_type, entity_name, record_id, details)
VALUES (1, 'CREATE_ORDER', 'orders', 11, 'Создан заказ');

SELECT id, user_id, action_type, entity_name, record_id, details, created_at
FROM audit_log_rel
ORDER BY created_at DESC;
