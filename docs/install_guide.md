# Руководство по установке

## Требования
- Python 3.10+
- Redis (локально или в Docker)
- MongoDB (локально или в Docker)

## Установка
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Переменные окружения (опционально)
```bash
export APP_SECRET_KEY="change-me"
export JWT_SECRET="change-me-too"
export DB_PATH="data/app.db"
export REDIS_URL="redis://localhost:6379/0"
export MONGO_URL="mongodb://localhost:27017/"
export MONGO_DB="subd_logs"
```

## Запуск Redis и MongoDB через Docker (если не установлены локально)
```bash
docker run -d --name subd-redis -p 6379:6379 redis:7
docker run -d --name subd-mongo -p 27017:27017 mongo:7
```

## Запуск приложения
```bash
python app.py
```

Открыть: `http://127.0.0.1:5000`

## Тестовые пользователи
- `admin / admin123`
- `user1 / user123`
