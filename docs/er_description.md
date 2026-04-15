# ER-структура и описание сущностей

## ER-диаграмма (текстовая)
```mermaid
erDiagram
    USERS ||--o{ ORDERS : "creates"
    USERS ||--o{ ORDERS : "assigned"
    PORTS ||--o{ ORDERS : "serves"
    ORDERS ||--o{ ORDER_ITEMS : "contains"
    SERVICES ||--o{ ORDER_ITEMS : "included"
```

## Описание связей
- `users (1) -> (N) orders.client_id`: пользователь-клиент создает заказы.
- `users (1) -> (N) orders.assigned_employee_id`: сотрудник может быть назначен на заказ.
- `ports (1) -> (N) orders`: заказ может быть привязан к порту.
- `orders (1) -> (N) order_items`: состав заказа.
- `services (1) -> (N) order_items`: услуги в составе заказа.

## MongoDB модель логов
- `logs`:
  - `event_type`: `AUTH_EVENT`, `USER_ACTION`, `DB_QUERY`, `APP_ERROR`, `SYSTEM_EVENT`
  - `action`: тип операции (`LOGIN_SUCCESS`, `CREATE_ORDER`, ...)
  - `user_id`, `username`, `created_at`, `details`
- `user_profiles`:
  - `user_id`, `username`, `full_name`, `role`
  - используется в отчетах через `$lookup`.
