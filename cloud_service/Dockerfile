FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple -r /app/requirements.txt
COPY . /app/cloud_service
RUN useradd --system --uid 10001 cloud && mkdir -p /srv/private && chown cloud:cloud /srv/private
USER cloud
CMD ["uvicorn", "cloud_service.asgi:app", "--host", "0.0.0.0", "--port", "8787"]
