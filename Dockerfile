FROM python:3.12-slim AS app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Шрифты для картинок «Кино-итогов»: Inter (основной) и DejaVu (запасной, есть кириллица)
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-inter fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY bot ./bot
COPY api ./api

# Бот не работает под root
RUN useradd --system --uid 10001 app
USER app

CMD ["python", "-m", "bot.main"]


# Образ для разовых задач индексации трейлеров: + ffmpeg, yt-dlp и Deno (нужен yt-dlp для YouTube)
FROM app AS tools
USER root
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno
# + плагин PO-токенов: yt-dlp получает токен у сервиса pot (compose), как браузер, — против «Sign in to confirm you're not a bot»
RUN pip install "yt-dlp[default]" bgutil-ytdlp-pot-provider
USER app
ENTRYPOINT ["python", "-m", "bot.trailers"]
CMD []
