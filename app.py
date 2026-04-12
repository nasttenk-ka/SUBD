# app.py — полностью рабочая версия, без синтаксических ошибок
from flask import Flask, render_template_string, request, session, redirect, url_for
from werkzeug.security import check_password_hash, generate_password_hash
import oracledb

app = Flask(__name__)
app.secret_key = 'supersecret'

DB_CONFIG = {'user': 'system', 'password': 'system', 'dsn': 'localhost:1521/XE'}

def get_db():
    return oracledb.connect(**DB_CONFIG)

def execute_query(sql, params=None, fetch=True):
    with get_db() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params or [])
            if fetch and sql.strip().upper().startswith('SELECT'):
                cols = [c[0] for c in cur.description]
                result = []
                for row in cur.fetchall():
                    # Преобразуем row (tuple) в dict
                    row_dict = dict(zip(cols, row))
                    # Пройдёмся по значениям и обработаем LOB
                    for key, value in row_dict.items():
                        # Если значение - LOB (CLOB, BLOB), прочитаем его
                        if hasattr(value, 'read'):  # Проверка, является ли объект LOB-ом
                            try:
                                # Прочитаем содержимое LOB
                                row_dict[key] = value.read()
                            except Exception:
                                # Если не удалось прочитать (например, соединение потеряно)
                                # или LOB пустой, установим None или 'N/A'
                                row_dict[key] = None
                    result.append(row_dict)
                return result
            else:
                conn.commit()
                return {'rows': cur.rowcount}


def log_action(user_type, user_id, action_type, table_name=None, record_id=None, details=None):
    """
    Записывает действие в таблицу "AuditLog".
    :param user_type: 'client', 'employee', 'admin' или 'unknown'
    :param user_id: ID пользователя (clientid/employeeid), может быть None
    :param action_type: 'LOGIN', 'FAILED_LOGIN', 'REGISTER', 'ADD_USER', 'DELETE_USER', 'CREATE_ORDER', 'UPDATE_ORDER', 'DELETE_ORDER' и т.д.
    :param table_name: имя таблицы, если применимо (например, 'clients', 'employees', 'orders')
    :param record_id: ID записи, если применимо
    :param details: дополнительные детали (строка, CLOB)
    """
    try:
        sql = """
            INSERT INTO "AuditLog" (LOG_ID, USER_ID, USER_TYPE, ACTION_TYPE, TABLE_NAME, RECORD_ID, DETAILS, CREATED_AT)
            VALUES (auditlog_seq.NEXTVAL, :1, :2, :3, :4, :5, :6, SYSDATE)
        """
        params = [
            user_id,
            user_type.upper(),
            action_type.upper(),
            table_name or None,
            record_id or None,
            details or None
        ]
        execute_query(sql, params, fetch=False)  # fetch=False, так как это INSERT
    except Exception as e:
        # Логирование ошибки в консоль (можно заменить на logging)
        print(f"⚠️ Ошибка при записи в AuditLog: {e}")


# ========== ВСПОМОГАТЕЛЬНЫЙ ЭНДПОИНТ (1 раз!) ==========
@app.route('/init-db')
def init_db():
    pwd_hash = generate_password_hash("password")
    execute_query("UPDATE clients SET login = 'client' || clientid, password_hash = :1, role = 'USER'", [pwd_hash])
    execute_query("""
        UPDATE employees 
        SET login = 'employee' || employeeid, 
            password_hash = :1, 
            role = CASE WHEN employeeid = 1 THEN 'ADMIN' ELSE 'USER' END
    """, [pwd_hash])
    return "✅ Готово! client1 / password, employee1 / password (админ)"


# ========== ОСНОВНЫЕ СТРАНИЦЫ ==========
@app.route('/')
def index():
    return '''
    <h1>🏦 Система управления заказами</h1>
    <p><a href="/login">Войти</a> | <a href="/register">Регистрация (клиент)</a></p>
    '''


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'GET':
        return '''
        <h2>🔐 Вход</h2>
        <form method="POST">
          Логин: <input name="identifier" value="client1" required><br><br>
          Пароль: <input name="password" type="password" value="password" required><br><br>
          <button>Войти</button>
        </form>
        <p><a href="/register">Нет аккаунта?</a> | <a href="/init-db">🛠 Сбросить тестовые данные</a></p>
        '''
    
    ident = request.form['identifier']
    pwd = request.form['password']

    user = None
    res = execute_query("SELECT 'client' AS type, clientid AS id, fullname AS name, password_hash, role FROM clients WHERE login = :1", [ident])
    if res:
        user = res[0]
    else:
        res = execute_query("SELECT 'employee' AS type, employeeid AS id, fullname AS name, password_hash, role FROM employees WHERE login = :1", [ident])
        if res:
            user = res[0]

    if not user or not check_password_hash(user['PASSWORD_HASH'], pwd):
        # 👇 Логируем неудачную попытку входа
        log_action(
            user_type='unknown',
            user_id=None,
            action_type='FAILED_LOGIN',
            details=f"Неудачная попытка входа для логина: {ident}"
        )
        return "❌ Неверный логин или пароль", 401

    session.update({
        'user_id': user['ID'],
        'type': user['TYPE'],
        'role': user['ROLE'],
        'name': user['NAME'],
        'logged_in': True
    })
    # 👇 Логируем успешный вход
    log_action(
        user_type=user['TYPE'],
        user_id=user['ID'],
        action_type='LOGIN',
        details=f"Успешный вход под логином {ident}"
    )
    return redirect('/dashboard')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'GET':
        return '''
        <h2>📝 Регистрация клиента</h2>
        <form method="POST">
          ФИО: <input name="fullname" required><br><br>
          Фирма: <input name="company"><br><br>
          Город: <input name="city"><br><br>
          Адрес: <input name="address"><br><br>
          Телефон: <input name="phone"><br><br>
          Логин: <input name="login" required><br><br>
          Пароль: <input name="password" type="password" required><br><br>
          <button>Зарегистрироваться</button>
        </form>
        <a href="/">← Назад</a>
        '''

    try:
        pwd_hash = generate_password_hash(request.form['password'])
        execute_query("""
            INSERT INTO clients (clientid, fullname, company, city, address, phone_fax, login, password_hash, role)
            VALUES (client_seq.NEXTVAL, :1, :2, :3, :4, :5, :6, :7, 'USER')
        """, [
            request.form['fullname'],
            request.form['company'],
            request.form['city'],
            request.form['address'],
            request.form['phone'],
            request.form['login'],
            pwd_hash
        ])

        # 👇 Логируем регистрацию
        log_action(
            user_type='client',
            user_id=None,  # ID неизвестен на момент вставки
            action_type='REGISTER',
            table_name='clients',
            details=f"Зарегистрирован клиент: {request.form['fullname']}, логин: {request.form['login']}"
        )

        return "✅ Регистрация успешна! <a href='/login'>→ Войти</a>"
    except Exception as e:
        return f"❌ Ошибка: {str(e)}", 500


@app.route('/dashboard')
def dashboard():
    if not session.get('logged_in'):
        return redirect('/login')
    
    user_info = f"""
    <h1>🏠 Панель: {session['name']}</h1>
    <p>Тип: <b>{session['type']}</b>, Роль: <b>{session['role']}</b></p>
    <hr>
    <a href="/logout">🚪 Выйти</a><br><br>
    """
    
    if session['type'] == 'client':
        user_info += '<a href="/order/create">➕ Создать заказ</a><br>'
        user_info += '<a href="/order/list">📋 Мои заказы</a><br>'
    elif session['role'] == 'ADMIN':
        user_info += '<a href="/admin/users">⚙️ Управление пользователями</a><br>'
        user_info += '<a href="/admin/audit">⚙️ Логи</a><br>'
        user_info += '<a href="/admin/orders">📋 Все заказы</a><br>'  # Добавлено для админа
    
    return user_info


@app.route('/logout')
def logout():
    # Логируем выход (опционально)
    # if session.get('logged_in'):
    #     log_action(
    #         user_type=session.get('type'),
    #         user_id=session.get('user_id'),
    #         action_type='LOGOUT',
    #         details=f"Выход пользователя {session.get('name')}"
    #     )
    session.clear()
    return redirect('/')


# ========== АДМИНКА ==========
@app.route('/admin/users')
def admin_users():
    if not session.get('logged_in') or session.get('role') != 'ADMIN':
        return "🔒 Доступ только для администраторов", 403

    clients = execute_query("SELECT clientid, fullname, login, role FROM clients ORDER BY clientid")
    employees = execute_query("SELECT employeeid, fullname, login, role FROM employees ORDER BY employeeid")

    cli_rows = ''.join(
        f"<tr><td>C{c['CLIENTID']}</td><td>{c['FULLNAME']}</td><td>{c['LOGIN']}</td>"
        f"<td>{c['ROLE']}</td><td><a href='/admin/users/delete/client/{c['CLIENTID']}'>Удалить</a></td></tr>"
        for c in clients
    )
    emp_rows = ''.join(
        f"<tr><td>E{e['EMPLOYEEID']}</td><td>{e['FULLNAME']}</td><td>{e['LOGIN']}</td>"
        f"<td>{e['ROLE']}</td><td><a href='/admin/users/delete/employee/{e['EMPLOYEEID']}'>Удалить</a></td></tr>"
        for e in employees
    )

    return f'''
    <h1>⚙️ Управление пользователями</h1>
    <h3>Клиенты</h3>
    <table border="1" cellpadding="5">
      <tr><th>ID</th><th>ФИО</th><th>Логин</th><th>Роль</th><th>Действие</th></tr>
      {cli_rows}
    </table>
    <h3>Сотрудники</h3>
    <table border="1" cellpadding="5">
      <tr><th>ID</th><th>ФИО</th><th>Логин</th><th>Роль</th><th>Действие</th></tr>
      {emp_rows}
    </table>
    <br>
    <a href="/admin/users/add">➕ Добавить пользователя</a> |
    <a href="/dashboard">← Панель</a>
    '''

@app.route('/admin/audit')
def admin_audit():
    # Получаем логи из базы. Теперь DETAILS будет строкой или None.
    logs = execute_query('SELECT * FROM "AuditLog" ORDER BY LOG_ID DESC')

    # Формируем HTML таблицу
    html = '''
    <h1>📋 Журнал аудита</h1>
    <table border="1" cellpadding="5">
        <tr>
            <th>LOG_ID</th>
            <th>USER_ID</th>
            <th>USER_TYPE</th>
            <th>ACTION_TYPE</th>
            <th>TABLE_NAME</th>
            <th>RECORD_ID</th>
            <th>DETAILS</th>
            <th>CREATED_AT</th>
        </tr>
    '''

    for log_entry in logs:
        # DETAILS теперь строка или None, обрабатываем None
        details_str = log_entry['DETAILS'] if log_entry['DETAILS'] is not None else 'N/A'
        # CREATED_AT обычно datetime, str() сработает
        created_at_str = str(log_entry['CREATED_AT']) if log_entry['CREATED_AT'] is not None else 'N/A'

        html += f'''
        <tr>
            <td>{log_entry['LOG_ID']}</td>
            <td>{log_entry['USER_ID']}</td>
            <td>{log_entry['USER_TYPE']}</td>
            <td>{log_entry['ACTION_TYPE']}</td>
            <td>{log_entry['TABLE_NAME']}</td>
            <td>{log_entry['RECORD_ID']}</td>
            <td>{details_str}</td>
            <td>{created_at_str}</td>
        </tr>
        '''

    html += '''
    </table>
    <br>
    <a href="/dashboard">← Назад</a>
    '''

    return html

# ========== АДМИНКА: ДОБАВЛЕНИЕ ПОЛЬЗОВАТЕЛЕЙ ==========
@app.route('/admin/users/add', methods=['GET', 'POST'])
def admin_add_user():
    if not session.get('logged_in') or session.get('role') != 'ADMIN':
        return "🔒 Доступ только для администраторов", 403

    if request.method == 'GET':
        return '''
        <h2>➕ Добавить пользователя</h2>
        <form method="POST">
          <label><input type="radio" name="type" value="client" checked> Клиент</label><br>
          <label><input type="radio" name="type" value="employee"> Сотрудник</label><br><br>
          
          ФИО: <input name="fullname" required><br><br>
          Логин: <input name="login" required><br><br>
          Пароль: <input name="password" type="password" value="password" required><br><br>
          
          <!-- Поля только для клиента -->
          <div id="client-fields">
            Фирма: <input name="company"><br><br>
            Город: <input name="city"><br><br>
            Адрес: <input name="address"><br><br>
            Телефон: <input name="phone"><br><br>
          </div>
          
          <!-- Поля только для сотрудника -->
          <div id="employee-fields" style="display:none;">
            Адрес: <input name="emp_address"><br><br>
            Телефон: <input name="emp_phone"><br><br>
            Должность (POSITIONID): <input name="positionid" type="number" value="1"><br><br>
            Роль: 
            <select name="role">
              <option value="USER">Пользователь</option>
              <option value="ADMIN">Администратор</option>
            </select><br><br>
          </div>
          
          <button>Добавить</button>
        </form>
        
        <script>
        document.querySelectorAll('input[name="type"]').forEach(radio => {
            radio.addEventListener('change', () => {
                document.getElementById('client-fields').style.display = 
                    radio.value === 'client' ? 'block' : 'none';
                document.getElementById('employee-fields').style.display = 
                    radio.value === 'employee' ? 'block' : 'none';
            });
        });
        </script>
        <a href="/admin/users">← Назад</a>
        '''

    try:
        user_type = request.form['type']
        pwd_hash = generate_password_hash(request.form['password'])

        if user_type == 'client':
            execute_query("""
                INSERT INTO clients (clientid, fullname, company, city, address, phone_fax, login, password_hash, role)
                VALUES (client_seq.NEXTVAL, :1, :2, :3, :4, :5, :6, :7, 'USER')
            """, [
                request.form['fullname'],
                request.form.get('company', ''),
                request.form.get('city', ''),
                request.form.get('address', ''),
                request.form.get('phone', ''),
                request.form['login'],
                pwd_hash
            ])
            msg = f"✅ Клиент «{request.form['fullname']}» добавлен."

            # 👇 Логируем добавление клиента
            log_action(
                user_type='admin',
                user_id=session.get('user_id'), # ID администратора
                action_type='ADD_USER',
                table_name='clients',
                # record_id=None, # Можно получить ID, но для простоты оставим None
                details=f"Администратор {session.get('name')} добавил клиента: {request.form['fullname']}, логин: {request.form['login']}"
            )

        elif user_type == 'employee':
            execute_query("""
                INSERT INTO employees (employeeid, fullname, address, phone_fax, positionid, login, password_hash, role)
                VALUES (employee_seq.NEXTVAL, :1, :2, :3, :4, :5, :6, :7)
            """, [
                request.form['fullname'],
                request.form.get('emp_address', ''),
                request.form.get('emp_phone', ''),
                int(request.form['positionid']),
                request.form['login'],
                pwd_hash,
                request.form['role']
            ])
            msg = f"✅ Сотрудник «{request.form['fullname']}» добавлен (роль: {request.form['role']})."

            # 👇 Логируем добавление сотрудника
            log_action(
                user_type='admin',
                user_id=session.get('user_id'), # ID администратора
                action_type='ADD_USER',
                table_name='employees',
                # record_id=None,
                details=f"Администратор {session.get('name')} добавил сотрудника: {request.form['fullname']}, логин: {request.form['login']}, роль: {request.form['role']}"
            )

        else:
            return "❌ Неизвестный тип", 400

        return msg + ' <a href="/admin/users">← Назад</a>'

    except Exception as e:
        return f"❌ Ошибка: {str(e)}", 500

@app.route('/admin/users/delete/<string:type_>/<int:id_>')
def admin_delete_user(type_, id_):
    if not session.get('logged_in') or session.get('role') != 'ADMIN':
        return "🔒 Доступ запрещён", 403

    if type_ == 'client':
        execute_query("DELETE FROM clients WHERE clientid = :1", [id_])
        # 👇 Логируем удаление клиента
        log_action(
            user_type='admin',
            user_id=session.get('user_id'), # ID администратора
            action_type='DELETE_USER',
            table_name='clients',
            record_id=id_, # ID удалённого клиента
            details=f"Администратор {session.get('name')} удалил клиента ID={id_}"
        )
    elif type_ == 'employee':
        execute_query("DELETE FROM employees WHERE employeeid = :1", [id_])
        # 👇 Логируем удаление сотрудника
        log_action(
            user_type='admin',
            user_id=session.get('user_id'), # ID администратора
            action_type='DELETE_USER',
            table_name='employees',
            record_id=id_, # ID удалённого сотрудника
            details=f"Администратор {session.get('name')} удалил сотрудника ID={id_}"
        )
    else:
        return "❌ Неизвестный тип", 400

    return f"✅ Пользователь {type_} {id_} удалён. <a href='/admin/users'>← Назад</a>"


# ========== ЗАКАЗЫ ==========
@app.route('/order/create', methods=['GET', 'POST'])
def create_order():
    if not session.get('logged_in') or session['type'] != 'client':
        return "🔒 Доступ только для клиентов", 403

    if request.method == 'GET':
        # Получаем список услуг для выбора
        # Используем правильное имя таблицы SERVICE
        services = execute_query("SELECT serviceid, name, price FROM SERVICE ORDER BY name")
        services_options = ''.join(
            f"<option value='{s['SERVICEID']}'>{s['NAME']} - {s['PRICE']}</option>"
            for s in services
        )
        return f'''
        <h2>➕ Создать заказ</h2>
        <form method="POST">
          <!-- Поле DETAILS убрано, так как его нет в таблице ORDERS -->
          Выберите услуги:<br>
          <select name="service_ids" multiple size="5" required>
            {services_options}
          </select><br><br>
          <button>Создать заказ</button>
        </form>
        <a href="/dashboard">← Назад</a>
        '''

    try:
        # details = request.form['details'] # <-- details убрано
        service_ids = request.form.getlist('service_ids')  # Получаем список выбранных serviceid

        # Вставляем новый заказ
        # Используем правильное имя таблицы ORDERS, УБРАНО details
        execute_query("""
            INSERT INTO ORDERS (orderid, orderdate, amount, clientid, employeeid, portid) -- details убрано
            VALUES (order_seq.NEXTVAL, SYSDATE, 0, :1, NULL, NULL) -- details убрано
        """, [session['user_id']])

        # Получаем ID созданного заказа
        order_id = execute_query("SELECT MAX(orderid) AS orderid FROM ORDERS WHERE clientid = :1", [session['user_id']])[0]['ORDERID']

        # Вставляем связи заказ-услуга
        # Используем правильное имя таблицы ORDERCOMPOSITION
        total_amount = 0
        for service_id in service_ids:
            service = execute_query("SELECT price FROM SERVICE WHERE serviceid = :1", [service_id])[0]
            total_amount += service['PRICE']
            execute_query("INSERT INTO ORDERCOMPOSITION (serviceid, orderid) VALUES (:1, :2)", [service_id, order_id])

        # Обновляем сумму заказа
        execute_query("UPDATE ORDERS SET amount = :1 WHERE orderid = :2", [total_amount, order_id])

        # Логируем создание заказа
        log_action(
            user_type=session['type'],
            user_id=session['user_id'],
            action_type='CREATE_ORDER',
            table_name='ORDERS',
            record_id=order_id,
            details=f"Клиент {session['name']} создал заказ ID={order_id} с услугами: {', '.join(service_ids)}"
        )

        return f"✅ Заказ ID={order_id} успешно создан! <a href='/order/list'>→ Посмотреть заказы</a>"
    except Exception as e:
        return f"❌ Ошибка при создании заказа: {str(e)}", 500


@app.route('/order/list')
def list_orders():
    if not session.get('logged_in'):
        return redirect('/login')

    # --- Параметры сортировки ---
    sort = request.args.get('sort', 'orderdate') # По умолчанию сортируем по дате
    order = request.args.get('order', 'desc').lower() # По умолчанию по убыванию

    # Проверяем, что sort - это допустимое имя столбца
    allowed_sort_columns = {'orderid', 'orderdate', 'amount', 'clientid', 'employeeid', 'portid'}
    if sort not in allowed_sort_columns:
        sort = 'orderdate' # Используем значение по умолчанию, если столбец недопустим

    # Проверяем, что order - это asc или desc
    if order not in {'asc', 'desc'}:
        order = 'desc' # Используем значение по умолчанию, если порядок недопустим

    # --- Формирование SQL с сортировкой ---
    order_clause = f"ORDER BY {sort} {order.upper()}"

    if session['type'] == 'client':
        # Клиент видит только свои заказы
        orders = execute_query(f"SELECT * FROM ORDERS WHERE clientid = :1 {order_clause}", [session['user_id']]) # ORDERS
        title = "📋 Мои заказы"
    elif session['role'] in ['ADMIN', 'USER']:  # Сотрудники и админы видят все заказы
        orders = execute_query(f"SELECT * FROM ORDERS {order_clause}") # ORDERS
        title = "📋 Все заказы"
    else:
        return "🔒 Доступ запрещён", 403

    # --- Формируем HTML таблицу ---
    # --- Форма сортировки ---
    sort_form = f'''
    <form method="GET" style="display:inline;">
        <label>Сортировать по:</label>
        <select name="sort">
            <option value="orderdate" {'selected' if sort == 'orderdate' else ''}>Дата заказа</option>
            <option value="orderid" {'selected' if sort == 'orderid' else ''}>ID заказа</option>
            <option value="amount" {'selected' if sort == 'amount' else ''}>Сумма</option>
            <option value="clientid" {'selected' if sort == 'clientid' else ''}>ID клиента</option>
            <option value="employeeid" {'selected' if sort == 'employeeid' else ''}>ID сотрудника</option>
            <option value="portid" {'selected' if sort == 'portid' else ''}>ID порта</option>
        </select>
        <label>Порядок:</label>
        <select name="order">
            <option value="asc" {'selected' if order == 'asc' else ''}>По возрастанию</option>
            <option value="desc" {'selected' if order == 'desc' else ''}>По убыванию</option>
        </select>
        <button type="submit">Применить</button>
    </form>
    <br><br>
    '''

    html = f'''
    <h1>{title}</h1>
    {sort_form}
    <table border="1" cellpadding="5">
        <tr>
            <th>ORDERID</th>
            <th>ORDERDATE</th>
            <th>AMOUNT</th>
            <th>CLIENTID</th>
            <th>EMPLOYEEID</th>
            <th>PORTID</th>
            <th>Действия</th>
        </tr>
    '''

    for order in orders:
        # Получаем имя клиента
        client_name = execute_query("SELECT fullname FROM clients WHERE clientid = :1", [order['CLIENTID']])[0]['FULLNAME']
        # Получаем имя сотрудника (если есть)
        employee_name = ''
        if order['EMPLOYEEID']:
            emp = execute_query("SELECT fullname FROM employees WHERE employeeid = :1", [order['EMPLOYEEID']])
            if emp:
                employee_name = emp[0]['FULLNAME']

        actions = ""
        if session['type'] == 'client' and order['CLIENTID'] == session['user_id']:
            # Клиент может редактировать и удалять свой заказ
            actions = f'<a href="/order/edit/{order["ORDERID"]}">✏️ Редактировать</a> | <a href="/order/delete/{order["ORDERID"]}">🗑 Удалить</a>'
        elif session['role'] in ['ADMIN', 'USER']:
            # Админ или сотрудник может редактировать и удалять любой заказ
            actions = f'<a href="/admin/order/edit/{order["ORDERID"]}">✏️ Редактировать</a> | <a href="/admin/order/delete/{order["ORDERID"]}">🗑 Удалить</a>'

        html += f'''
        <tr>
            <td>{order['ORDERID']}</td>
            <td>{order['ORDERDATE']}</td>
            <td>{order['AMOUNT']}</td>
            <td>{client_name} (ID: {order['CLIENTID']})</td>
            <td>{employee_name} (ID: {order['EMPLOYEEID'] or 'N/A'})</td>
            <td>{order['PORTID'] or 'N/A'}</td>
            <td>{actions}</td>
        </tr>
        '''

    html += '''
    </table>
    <br>
    '''

    if session['type'] == 'client':
        html += '<a href="/order/create">➕ Создать новый заказ</a> | '
    html += '<a href="/dashboard">← Панель</a>'

    return html


@app.route('/order/edit/<int:order_id>', methods=['GET', 'POST'])
def edit_order(order_id):
    if not session.get('logged_in') or session['type'] != 'client':
        return "🔒 Доступ только для клиентов", 403

    # Проверяем, что заказ принадлежит текущему клиенту
    order = execute_query("SELECT * FROM ORDERS WHERE orderid = :1 AND clientid = :2", [order_id, session['user_id']]) # ORDERS
    if not order:
        return "❌ Заказ не найден или вы не имеете права на его редактирование", 404

    if request.method == 'GET':
        # Получаем текущие услуги заказа
        current_services = execute_query("SELECT serviceid FROM ORDERCOMPOSITION WHERE orderid = :1", [order_id]) # ORDERCOMPOSITION
        current_service_ids = [s['SERVICEID'] for s in current_services]

        # Получаем список всех услуг
        services = execute_query("SELECT serviceid, name, price FROM SERVICE ORDER BY name") # SERVICE
        services_options = ''.join(
            f"<option value='{s['SERVICEID']}' {'selected' if s['SERVICEID'] in current_service_ids else ''}>{s['NAME']} - {s['PRICE']}</option>"
            for s in services
        )

        return f'''
        <h2>✏️ Редактировать заказ ID={order_id}</h2>
        <form method="POST">
          <!-- Поле DETAILS убрано, так как его нет в таблице ORDERS -->
          Выберите услуги:<br>
          <select name="service_ids" multiple size="5" required>
            {services_options}
          </select><br><br>
          <button>Сохранить изменения</button>
        </form>
        <a href="/order/list">← Назад к заказам</a>
        '''

    try:
        # details = request.form['details'] # <-- details убрано
        service_ids = request.form.getlist('service_ids')

        # Обновляем описание заказа # <-- details убрано
        # execute_query("UPDATE ORDERS SET details = :1 WHERE orderid = :2", [details, order_id]) # ORDERS

        # Удаляем старые связи заказ-услуга
        execute_query("DELETE FROM ORDERCOMPOSITION WHERE orderid = :1", [order_id]) # ORDERCOMPOSITION

        # Вставляем новые связи
        total_amount = 0
        for service_id in service_ids:
            service = execute_query("SELECT price FROM SERVICE WHERE serviceid = :1", [service_id])[0] # SERVICE
            total_amount += service['PRICE']
            execute_query("INSERT INTO ORDERCOMPOSITION (serviceid, orderid) VALUES (:1, :2)", [service_id, order_id]) # ORDERCOMPOSITION

        # Обновляем сумму заказа
        execute_query("UPDATE ORDERS SET amount = :1 WHERE orderid = :2", [total_amount, order_id]) # ORDERS

        # Логируем редактирование заказа
        log_action(
            user_type=session['type'],
            user_id=session['user_id'],
            action_type='UPDATE_ORDER',
            table_name='ORDERS',
            record_id=order_id,
            details=f"Клиент {session['name']} отредактировал заказ ID={order_id}"
        )

        return f"✅ Заказ ID={order_id} успешно обновлён! <a href='/order/list'>→ Посмотреть заказы</a>"
    except Exception as e:
        return f"❌ Ошибка при редактировании заказа: {str(e)}", 500


@app.route('/order/delete/<int:order_id>')
def delete_order(order_id):
    if not session.get('logged_in') or session['type'] != 'client':
        return "🔒 Доступ только для клиентов", 403

    # Проверяем, что заказ принадлежит текущему клиенту
    order = execute_query("SELECT * FROM ORDERS WHERE orderid = :1 AND clientid = :2", [order_id, session['user_id']]) # ORDERS
    if not order:
        return "❌ Заказ не найден или вы не имеете права на его удаление", 404

    # Удаляем связи заказ-услуга
    execute_query("DELETE FROM ORDERCOMPOSITION WHERE orderid = :1", [order_id]) # ORDERCOMPOSITION
    # Удаляем сам заказ
    execute_query("DELETE FROM ORDERS WHERE orderid = :1", [order_id]) # ORDERS

    # Логируем удаление заказа
    log_action(
        user_type=session['type'],
        user_id=session['user_id'],
        action_type='DELETE_ORDER',
        table_name='ORDERS',
        record_id=order_id,
        details=f"Клиент {session['name']} удалил заказ ID={order_id}"
    )

    return f"✅ Заказ ID={order_id} успешно удалён. <a href='/order/list'>← Назад к заказам</a>"


# ========== АДМИНКА: ЗАКАЗЫ ==========
@app.route('/admin/orders')
def admin_orders():
    if not session.get('logged_in') or session.get('role') not in ['ADMIN', 'USER']:
        return "🔒 Доступ только для администраторов и сотрудников", 403

    # --- Параметры поиска ---
    search_orderid = request.args.get('search_orderid', '').strip()
    search_clientid = request.args.get('search_clientid', '').strip()
    search_employeeid = request.args.get('search_employeeid', '').strip()
    search_portid = request.args.get('search_portid', '').strip()
    search_amount = request.args.get('search_amount', '').strip()

    # --- Параметры сортировки ---
    sort = request.args.get('sort', 'orderdate') # По умолчанию сортируем по дате
    order = request.args.get('order', 'desc').lower() # По умолчанию по убыванию

    # Проверяем, что sort - это допустимое имя столбца
    allowed_sort_columns = {'orderid', 'orderdate', 'amount', 'clientid', 'employeeid', 'portid'}
    if sort not in allowed_sort_columns:
        sort = 'orderdate' # Используем значение по умолчанию, если столбец недопустим

    # Проверяем, что order - это asc или desc
    if order not in {'asc', 'desc'}:
        order = 'desc' # Используем значение по умолчанию, если порядок недопустим

    # --- Формирование SQL ---
    base_query = "SELECT * FROM ORDERS"
    where_conditions = []
    params = []

    # Добавляем условия WHERE для каждого непустого параметра поиска
    if search_orderid:
        where_conditions.append("orderid = :search_orderid")
        params.append(search_orderid)
    if search_clientid:
        where_conditions.append("clientid = :search_clientid")
        params.append(search_clientid)
    if search_employeeid:
        where_conditions.append("employeeid = :search_employeeid")
        params.append(search_employeeid)
    if search_portid:
        where_conditions.append("portid = :search_portid")
        params.append(search_portid)
    if search_amount:
        # Используем LIKE для поиска по amount, как и раньше
        where_conditions.append("amount LIKE :search_amount")
        params.append(f'%{search_amount}%')

    # Собираем WHERE часть
    where_clause = ""
    if where_conditions:
        where_clause = " WHERE " + " AND ".join(where_conditions)

    order_clause = f" ORDER BY {sort} {order.upper()}"
    final_query = base_query + where_clause + order_clause

    orders = execute_query(final_query, params) # ORDERS

    # --- Формируем HTML таблицу ---
    # --- Форма поиска и сортировки ---
    search_sort_form = f'''
    <form method="GET" style="display:inline;">
        <label>ID Заказа:</label>
        <input type="text" name="search_orderid" value="{search_orderid}" placeholder="ID заказа">
        <label>ID Клиента:</label>
        <input type="text" name="search_clientid" value="{search_clientid}" placeholder="ID клиента">
        <label>ID Сотрудника:</label>
        <input type="text" name="search_employeeid" value="{search_employeeid}" placeholder="ID сотрудника">
        <label>ID Порта:</label>
        <input type="text" name="search_portid" value="{search_portid}" placeholder="ID порта">
        <label>Сумма:</label>
        <input type="text" name="search_amount" value="{search_amount}" placeholder="Сумма">
        <button type="submit">Найти</button>
    </form>
    <form method="GET" style="display:inline; margin-left: 20px;">
        <label>Сортировать по:</label>
        <select name="sort">
            <option value="orderdate" {'selected' if sort == 'orderdate' else ''}>Дата заказа</option>
            <option value="orderid" {'selected' if sort == 'orderid' else ''}>ID заказа</option>
            <option value="amount" {'selected' if sort == 'amount' else ''}>Сумма</option>
            <option value="clientid" {'selected' if sort == 'clientid' else ''}>ID клиента</option>
            <option value="employeeid" {'selected' if sort == 'employeeid' else ''}>ID сотрудника</option>
            <option value="portid" {'selected' if sort == 'portid' else ''}>ID порта</option>
        </select>
        <label>Порядок:</label>
        <select name="order">
            <option value="asc" {'selected' if order == 'asc' else ''}>По возрастанию</option>
            <option value="desc" {'selected' if order == 'desc' else ''}>По убыванию</option>
        </select>
        <button type="submit">Применить</button>
    </form>
    <br><br>
    '''

    html = f'''
    <h1>📋 Все заказы</h1>
    {search_sort_form}
    <table border="1" cellpadding="5">
        <tr>
            <th>ORDERID</th>
            <th>ORDERDATE</th>
            <th>AMOUNT</th>
            <th>CLIENTID</th>
            <th>EMPLOYEEID</th>
            <th>PORTID</th>
            <th>Действия</th>
        </tr>
    '''

    for order in orders:
        # Получаем имя клиента
        client_name = execute_query("SELECT fullname FROM clients WHERE clientid = :1", [order['CLIENTID']])[0]['FULLNAME']
        # Получаем имя сотрудника (если есть)
        employee_name = ''
        if order['EMPLOYEEID']:
            emp = execute_query("SELECT fullname FROM employees WHERE employeeid = :1", [order['EMPLOYEEID']])
            if emp:
                employee_name = emp[0]['FULLNAME']

        actions = f'<a href="/admin/order/edit/{order["ORDERID"]}">✏️ Редактировать</a> | <a href="/admin/order/delete/{order["ORDERID"]}">🗑 Удалить</a>'

        html += f'''
        <tr>
            <td>{order['ORDERID']}</td>
            <td>{order['ORDERDATE']}</td>
            <td>{order['AMOUNT']}</td>
            <td>{client_name} (ID: {order['CLIENTID']})</td>
            <td>{employee_name} (ID: {order['EMPLOYEEID'] or 'N/A'})</td>
            <td>{order['PORTID'] or 'N/A'}</td>
            <td>{actions}</td>
        </tr>
        '''

    html += '''
    </table>
    <br>
    <a href="/dashboard">← Панель</a>
    '''

    return html

@app.route('/admin/order/edit/<int:order_id>', methods=['GET', 'POST'])
def admin_edit_order(order_id):
    if not session.get('logged_in') or session.get('role') not in ['ADMIN', 'USER']:
        return "🔒 Доступ только для администраторов и сотрудников", 403

    # Получаем заказ
    order = execute_query("SELECT * FROM ORDERS WHERE orderid = :1", [order_id]) # ORDERS
    if not order:
        return "❌ Заказ не найден", 404

    if request.method == 'GET':
        # Получаем текущие услуги заказа
        current_services = execute_query("SELECT serviceid FROM ORDERCOMPOSITION WHERE orderid = :1", [order_id]) # ORDERCOMPOSITION
        current_service_ids = [s['SERVICEID'] for s in current_services]

        # Получаем список всех услуг
        services = execute_query("SELECT serviceid, name, price FROM SERVICE ORDER BY name") # SERVICE
        services_options = ''.join(
            f"<option value='{s['SERVICEID']}' {'selected' if s['SERVICEID'] in current_service_ids else ''}>{s['NAME']} - {s['PRICE']}</option>"
            for s in services
        )

        # Получаем список всех портов
        ports = execute_query("SELECT portid, servicename FROM Port ORDER BY portid") # Port
        ports_options = ''.join(
            f"<option value='{p['PORTID']}' {'selected' if p['PORTID'] == order[0]['PORTID'] else ''}>ID: {p['PORTID']} - {p['SERVICENAME']}</option>"
            for p in ports
        )

        return f'''
        <h2>✏️ Редактировать заказ ID={order_id}</h2>
        <form method="POST">
          <!-- Поле DETAILS убрано, так как его нет в таблице ORDERS -->
          Выберите услуги:<br>
          <select name="service_ids" multiple size="5" required>
            {services_options}
          </select><br><br>
          <!-- Поле для выбора сотрудника (опционально) -->
          <label>Назначить сотрудника:</label>
          <select name="employeeid">
            <option value="">Не назначено</option>
            {"".join(f"<option value='{e["EMPLOYEEID"]}' {'selected' if e['EMPLOYEEID'] == order[0]['EMPLOYEEID'] else ''}>{e['FULLNAME']} (ID: {e['EMPLOYEEID']})</option>" for e in execute_query("SELECT employeeid, fullname FROM employees ORDER BY fullname"))}
          </select><br><br>
          <!-- Поле для выбора порта (опционально) -->
          <label>Назначить порт:</label>
          <select name="portid">
            <option value="">Не назначен</option>
            {ports_options}
          </select><br><br>
          <button>Сохранить изменения</button>
        </form>
        <a href="/admin/orders">← Назад к заказам</a>
        '''

    try:
        # details = request.form['details'] # <-- details убрано
        service_ids = request.form.getlist('service_ids')
        employee_id = request.form.get('employeeid')  # Может быть пустой строкой
        port_id = request.form.get('portid')  # Может быть пустой строкой

        # Обновляем описание заказа, сотрудника и порт # <-- details убрано
        update_fields = []
        update_params = []
        if employee_id:
            update_fields.append("employeeid = :1")
            update_params.append(employee_id)
        else:
            update_fields.append("employeeid = NULL")
        if port_id:
            update_fields.append("portid = :2")
            update_params.append(port_id)
        else:
            update_fields.append("portid = NULL")
        update_params.append(order_id) # Для WHERE

        if update_fields:
            update_sql = f"UPDATE ORDERS SET {', '.join(update_fields)} WHERE orderid = :{len(update_params)}"
            execute_query(update_sql, update_params) # ORDERS, details убрано

        # Удаляем старые связи заказ-услуга
        execute_query("DELETE FROM ORDERCOMPOSITION WHERE orderid = :1", [order_id]) # ORDERCOMPOSITION

        # Вставляем новые связи
        total_amount = 0
        for service_id in service_ids:
            service = execute_query("SELECT price FROM SERVICE WHERE serviceid = :1", [service_id])[0] # SERVICE
            total_amount += service['PRICE']
            execute_query("INSERT INTO ORDERCOMPOSITION (serviceid, orderid) VALUES (:1, :2)", [service_id, order_id]) # ORDERCOMPOSITION

        # Обновляем сумму заказа
        execute_query("UPDATE ORDERS SET amount = :1 WHERE orderid = :2", [total_amount, order_id]) # ORDERS

        # Логируем редактирование заказа администратором/сотрудником
        log_action(
            user_type=session['type'],
            user_id=session['user_id'],
            action_type='UPDATE_ORDER',
            table_name='ORDERS',
            record_id=order_id,
            details=f"Администратор/сотрудник {session['name']} отредактировал заказ ID={order_id}. Изменены: employeeid='{employee_id}', portid='{port_id}', услуги='{', '.join(service_ids)}', amount='{total_amount}'"
        )

        return f"✅ Заказ ID={order_id} успешно обновлён! <a href='/admin/orders'>→ Посмотреть все заказы</a>"
    except Exception as e:
        return f"❌ Ошибка при редактировании заказа: {str(e)}", 500


@app.route('/admin/order/delete/<int:order_id>')
def admin_delete_order(order_id):
    if not session.get('logged_in') or session.get('role') not in ['ADMIN', 'USER']:
        return "🔒 Доступ только для администраторов и сотрудников", 403

    # Удаляем связи заказ-услуга
    execute_query("DELETE FROM ORDERCOMPOSITION WHERE orderid = :1", [order_id]) # ORDERCOMPOSITION
    # Удаляем сам заказ
    execute_query("DELETE FROM ORDERS WHERE orderid = :1", [order_id]) # ORDERS

    # Логируем удаление заказа администратором/сотрудником
    log_action(
        user_type=session['type'],
        user_id=session['user_id'],
        action_type='DELETE_ORDER',
        table_name='ORDERS',
        record_id=order_id,
        details=f"Администратор/сотрудник {session.get('name')} удалил заказ ID={order_id}"
    )

    return f"✅ Заказ ID={order_id} успешно удалён. <a href='/admin/orders'>← Назад к заказам</a>"


# ========== ЗАПУСК ==========
if __name__ == '__main__':
    print("✅ Запуск...")
    print("→ http://127.0.0.1:5000/init-db (1 раз)")
    print("→ http://127.0.0.1:5000/login")
    app.run(debug=True, port=5000)