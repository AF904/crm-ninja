FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
# close-import.json is optional (kept out of git); the [n] glob lets the build succeed without it
COPY index.html close-import.jso[n] /usr/share/nginx/html/
EXPOSE 80
