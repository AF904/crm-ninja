FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app/server
COPY server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server/ /app/server/
COPY index.html email.js admin.js phone.js calendar.js aiwriter.js /app/
COPY vendor/ /app/vendor/
RUN python manage.py collectstatic --noinput -v 0
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py ensure_owner && gunicorn crmninja.wsgi -b 0.0.0.0:8000 --workers 3 --timeout 120"]
