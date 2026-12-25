FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgl1 libexpat1 libstdc++6 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
ENV MECHDRAW_DATA=/data NUMBA_CACHE_DIR=/tmp/numba
EXPOSE 8000
# Inside a container the server has to listen on all addresses. Publish the port on 127.0.0.1 only, there is no login.
CMD ["python", "-m", "mechdraw", "serve", "--host", "0.0.0.0"]
