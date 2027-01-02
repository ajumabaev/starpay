#!/bin/bash
set -u
echo '=== parent health lines ==='
docker logs caddy-proxy --since 15m 2>&1 | grep -E 'starpay-caddy|console-caddy' | grep -E 'health|up|down|fail' | tail -40
echo '=== starpay app caddy health ==='
docker logs starpay-caddy --since 15m 2>&1 | grep -E 'health|upstream|error' | tail -25
echo '=== starpay site health block ==='
grep -n -A 20 'reverse_proxy starpay-caddy' /opt/caddy-proxy/sites/starpay.caddy
echo '=== app caddy health_uri ==='
grep -n -A 12 health_uri /opt/apps/starpay/deploy/caddy/Caddyfile
