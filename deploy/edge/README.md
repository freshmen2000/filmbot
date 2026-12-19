# Вход из интернета: VPS (Москва) + WireGuard

```
пользователь → https://кинокот.рф → VPS 208.92.226.157 (Caddy, HTTPS)
                                      │ обратный SSH-туннель (autossh с devbox): 127.0.0.1:8090 на VPS → API дома
                                      ▼
                     devbox 192.168.0.128:8090 → API → PostgreSQL, Redis, Ollama, vision
```
Дом может быть за любым NAT (у нас — за роутером соседа): входящие порты дома не нужны.
Сайт лежит на VPS и открывается, даже если дом недоступен; API тогда отвечает `{"error":"home_offline"}`.

WireGuard пробовали: в российских сетях его поток обрывается через несколько минут. SSH по TCP стабилен.

## Порядок
1. DNS REG.RU (кинокот.рф): A `@` и A `www` → IP VPS.
2. devbox: `./tunnel-devbox.sh key` → публичный ключ туннеля.
3. devbox → VPS: `ssh-copy-id root@<IP VPS>`, `scp -r deploy/edge root@<IP VPS>:`.
4. VPS: `cd edge && ACME_EMAIL=<почта> ./edge-setup.sh "<ключ из шага 2>"` (после этого вход только `ssh vagan@<IP>`).
5. devbox: `./tunnel-devbox.sh <IP VPS>` → служба `kinokot-tunnel` (autossh, переподключается сама).
6. Проверка: `https://кинокот.рф/health` → `{"status":"ok"}`.

## Доступ домой снаружи (вместо старого autossh)
```bash
ssh -J vagan@<IP VPS> -p 2222 vagan@127.0.0.1                                  # devbox
ssh -J vagan@<IP VPS> -p 2222 -L 8006:192.168.0.200:8006 vagan@127.0.0.1       # Proxmox: https://localhost:8006
```

## Обслуживание
- Логи Caddy (VPS): `journalctl -u caddy -f`; туннель (devbox): `systemctl status kinokot-tunnel`.
- Обновить сайт: скопировать файлы в `/var/www/kinokot/` на VPS.
