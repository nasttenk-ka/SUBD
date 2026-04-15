-- Список пользователей и ролей (кешируется в Redis)
SELECT id, username, full_name, role, created_at
FROM users
ORDER BY id;

-- Частый SELECT каталога услуг (кешируется в Redis)
SELECT id, name, price
FROM services
ORDER BY name;

-- Список заказов пользователя
SELECT o.id, o.status, o.amount, o.created_at, p.name AS port_name
FROM orders o
LEFT JOIN ports p ON p.id = o.port_id
WHERE o.client_id = :client_id
ORDER BY o.created_at DESC;

-- Список заказов для администратора
SELECT o.id, u.username AS client_username, o.status, o.amount, o.created_at
FROM orders o
JOIN users u ON u.id = o.client_id
ORDER BY o.created_at DESC;

-- Аналитический запрос: ТОП пользователей по числу заказов
SELECT u.username, COUNT(o.id) AS orders_count
FROM users u
LEFT JOIN orders o ON o.client_id = u.id
GROUP BY u.username
ORDER BY orders_count DESC
LIMIT 10;
