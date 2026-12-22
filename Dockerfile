FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TWIGGY_DB=/state/twiggy.sqlite3
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes -r requirements.txt && useradd --system --uid 10001 genie && mkdir /state && chown genie /state
COPY data/restaurants.json data/dishes.json data/
COPY twiggy/*.py twiggy/
COPY twiggy/static/ twiggy/static/
USER genie
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.getenv('PORT','8000')+'/health',timeout=3)"
CMD ["sh","-c","exec python -m uvicorn twiggy.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --no-access-log"]
