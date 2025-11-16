FROM python:3.10-slim

WORKDIR /app

COPY . .

# Установка зависимостей
RUN pip install --upgrade pip && pip install -r requirements.txt

# Копируем файл переменных среды
COPY file.env .env

CMD ["python", "main.py"]
