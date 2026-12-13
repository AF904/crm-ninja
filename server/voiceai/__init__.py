"""voiceai: the live side of AI calling.

A small ASGI service (Starlette + uvicorn) next to the Django web server. Twilio Media Streams and
the browser practice page connect to it over WebSockets, which gunicorn/WSGI can't serve. It runs
Django inside (same settings and database) to read campaigns and leads and to write the call log."""
