-- INSERT
INSERT INTO users (username, full_name, password_hash, role)
VALUES ('new_user', 'Новый Пользователь', 'hash_here', 'USER');

INSERT INTO services (name, price)
VALUES ('Складское хранение', 950.00);

INSERT INTO orders (client_id, assigned_employee_id, port_id, status, amount)
VALUES (2, 1, 1, 'CREATED', 2800.00);

INSERT INTO order_items (order_id, service_id, quantity, unit_price)
VALUES (1, 2, 1, 2800.00);

-- UPDATE
UPDATE users
SET role = 'ADMIN'
WHERE id = 2;

UPDATE orders
SET status = 'IN_PROGRESS', updated_at = CURRENT_TIMESTAMP
WHERE id = 1;

UPDATE services
SET price = 3000.00
WHERE id = 2;

-- DELETE
DELETE FROM order_items
WHERE order_id = 1;

DELETE FROM orders
WHERE id = 1;

DELETE FROM users
WHERE id = 5;
