FROM python:3.9-slim

# Dependencias para Postgres y para generar los comprobantes en PDF (WeasyPrint)
RUN apt-get update && apt-get install -y \
    libpq-dev \
    gcc \
    postgresql-client \
    libpango-1.0-0 \
    libpangoft2-1.0-0 \
    libharfbuzz-subset0 \
    fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /sistema

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copiamos todo el código fuente
COPY . .

# Al arrancar el contenedor aplica las migraciones (idempotentes) y luego levanta la app.
# Si la migración falla, la app arranca igual para no dejar el sitio caído.
CMD ["sh", "-c", "python actualizar_base.py || echo 'WARN: actualizar_base.py falló'; exec python main.py"]