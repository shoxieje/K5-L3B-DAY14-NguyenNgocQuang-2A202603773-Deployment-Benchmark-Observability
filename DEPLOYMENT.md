# Deployment Information

## Public URL
https://agent-production-694f3b02.up.railway.app

## Platform
Railway: project `day14-agent`, environment `production`, gồm 2 service:

- `agent`: build từ `06-lab-complete/Dockerfile` (theo `06-lab-complete/railway.toml`), deploy bằng `railway up`
- `Redis`: database Redis của Railway (`railway add --database redis`), có volume `redis-volume`

## Test Commands

```bash
BASE=https://agent-production-694f3b02.up.railway.app
export AGENT_API_KEY=<key đã đặt trên Railway>
```

### 4 lệnh tự kiểm (CP6)
```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

### Health Check
```bash
curl $BASE/health
# {"status":"ok","version":"1.0.0","environment":"production","uptime_seconds":4.5}

curl $BASE/ready
# {"ready":true}
```

### API Test (with authentication)
```bash
curl -X POST $BASE/ask \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"question": "What is Docker?"}'
# {"question":"What is Docker?","answer":"Container là cách đóng gói app ...","usage":{"requests_remaining":9,"cost_usd":1.1e-05}}
```

Không có key thì nhận `401 {"detail":"Invalid or missing API key. Include header: X-API-Key: <key>"}`.

### Rate limit (RATE_LIMIT_PER_MINUTE=10)
```bash
for i in $(seq 1 12); do
  curl -s -o /dev/null -w "%{http_code} " -X POST $BASE/ask \
    -H "X-API-Key: $AGENT_API_KEY" -H 'Content-Type: application/json' -d '{"question":"x"}'
done
# 200 200 200 200 200 200 200 200 200 429 429 429
```
(Chỉ có 9 lần 200 vì lần gọi `/ask` ở bước trước đã dùng 1 suất trong cửa sổ 60 giây.)

## Environment Variables Set
Đặt trên service `agent` bằng `railway variables --set` (không có trong Git):

| Biến | Giá trị |
|---|---|
| `AGENT_API_KEY` | secret ngẫu nhiên (`secrets.token_urlsafe(32)`) |
| `REDIS_URL` | `${{Redis.REDIS_URL}}`: Railway tự thay bằng URL nội bộ của service Redis |
| `ENVIRONMENT` | `production` |
| `LOG_LEVEL` | `INFO` |
| `RATE_LIMIT_PER_MINUTE` | `10` |
| `DAILY_BUDGET_USD` | `1.0` |
| `WEB_CONCURRENCY` | `2` |
| `PORT` | Railway tự cấp (`8080`); Dockerfile đọc `${PORT:-8000}` |

## Screenshots
- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
