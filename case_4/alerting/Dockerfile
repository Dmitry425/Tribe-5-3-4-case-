FROM python:3.13-slim
WORKDIR /srv/zunami
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY contracts ./contracts
COPY alerting/__init__.py ./alerting/
COPY alerting/telegram_bot/*.py ./alerting/telegram_bot/
# Docker copies this writable directory into the empty worker volume on first use.
RUN mkdir -p /data/telegram && chown 65534:65534 /data/telegram
USER 65534:65534
CMD ["python", "-m", "alerting.telegram_bot.bot", "run"]
