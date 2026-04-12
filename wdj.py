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
    :param user_type: 'client' или 'employee'
    :param user_id: ID пользователя (clientid/employeeid)
    :param action_type: 'LOGIN', 'REGISTER', 'DELETE_USER', 'ADD_USER' и т.д.
    :param table_name: имя таблицы, если применимо (например, 'clients', 'employees')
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
        return "❌ Неверный логин или пароль", 401

    session.update({
        'user_id': user['ID'],
        'type': user['TYPE'],
        'role': user['ROLE'],
        'name': user['NAME'],
        'logged_in': True
    })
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
        user_info += '<a href="#">➕ Создать заказ</a><br>'
    elif session['role'] == 'ADMIN':
        user_info += '<a href="/admin/users">⚙️ Управление пользователями</a><br>'
        user_info += '<a href="/admin/audit">⚙️ Логи</a><br>'
    
    return user_info


@app.route('/logout')
def logout():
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
    elif type_ == 'employee':
        execute_query("DELETE FROM employees WHERE employeeid = :1", [id_])
    else:
        return "❌ Неизвестный тип", 400

    return f"✅ Пользователь {type_} {id_} удалён. <a href='/admin/users'>← Назад</a>"


# ========== ЗАПУСК ==========
if __name__ == '__main__':
    print("✅ Запуск...")
    print("→ http://127.0.0.1:5000/init-db (1 раз)")
    print("→ http://127.0.0.1:5000/login")
    app.run(debug=True, port=5000)