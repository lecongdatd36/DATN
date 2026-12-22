FROM python:3.12-slim

# Ngăn Python tạo file .pyc và bật unbuffered output để xem log trực tiếp
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Cài đặt runtime libraries cho database drivers và Pillow
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    bash \
    libpq-dev \
    libodbc2 \
    libltdl7 \
    libkrb5-3 \
    libgssapi-krb5-2 \
    python3-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Sao chép và cài đặt dependencies
COPY requirements.txt requirements-sqlserver.txt /app/
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements-sqlserver.txt

# Sao chép mã nguồn dự án
COPY . /app/

# Build static assets without using production credentials or the SQL Server.
RUN RENDER=true \
    SECRET_KEY=static-build-only \
    DATABASE_URL=sqlite:////tmp/static-build.sqlite3 \
    DJANGO_SETTINGS_MODULE=QLNH.settings \
    python scripts/compile_translations.py && \
    RENDER=true \
    SECRET_KEY=static-build-only \
    DATABASE_URL=sqlite:////tmp/static-build.sqlite3 \
    DJANGO_SETTINGS_MODULE=QLNH.settings \
    python manage.py collectstatic --no-input

EXPOSE 8000

CMD ["bash", "start.sh"]

