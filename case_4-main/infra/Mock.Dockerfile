FROM python:3.13-slim
WORKDIR /srv/zunami
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY contracts ./contracts
COPY mock_api ./mock_api
USER 65534:65534
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "mock_api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
