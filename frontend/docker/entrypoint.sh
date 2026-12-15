#!/bin/sh
set -eu
: "${API_BACKEND:=http://backend:8000}"
: "${NGINX_RESOLVER:=127.0.0.11}"
sed -e "s#__API_BACKEND__#${API_BACKEND}#g" -e "s#__NGINX_RESOLVER__#${NGINX_RESOLVER}#g" /etc/nginx/nginx.conf > /tmp/nginx.conf
exec nginx -c /tmp/nginx.conf -g 'daemon off;'
