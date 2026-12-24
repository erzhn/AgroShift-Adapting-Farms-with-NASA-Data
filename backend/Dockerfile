FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Сначала зависимости — слой кэшируется, пока requirements не меняются
COPY requirements.txt requirements-dev.txt constraints.txt ./
# Тесты и линтер в рабочий образ не входят; docker-compose.yml включает их для разработки
ARG INSTALL_DEV=false
RUN pip install -c constraints.txt -r requirements.txt \
    && if [ "$INSTALL_DEV" = "true" ]; then pip install -c constraints.txt -r requirements-dev.txt; fi

COPY . .

# Приложению нужна запись только в data/runs
RUN useradd --system --no-create-home app && mkdir -p data/runs && chown app data/runs
USER app

EXPOSE 8000
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
