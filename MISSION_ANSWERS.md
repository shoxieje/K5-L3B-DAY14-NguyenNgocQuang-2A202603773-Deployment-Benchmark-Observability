# Day 14 Lab - Mission Answers

> Môi trường chạy: macOS (`os.name` = `posix`), Python 3.11.14 trong `.venv`, Docker 29.8.2 (OrbStack).

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns found

File: `01-localhost-vs-production/develop/app.py`

| # | Anti-pattern | Dòng | Vì sao nguy hiểm |
|---|---|---|---|
| 1 | **Hardcode secret**: `OPENAI_API_KEY = "sk-..."` và `DATABASE_URL` chứa `admin:password123` | 17–18 | Push lên GitHub là lộ key/mật khẩu ngay; muốn đổi key phải sửa code và deploy lại. |
| 2 | **Log ra secret**: `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")` | 34 | Key nằm trong log, ai đọc được log (log aggregator, người support) đều lấy được key. Đã thấy thật trong log khi chạy (Exercise 1.2). |
| 3 | **Config cứng, không đọc env**: `DEBUG = True`, `MAX_TOKENS = 500` | 21–22 | Không đổi được giữa dev/staging/prod; DEBUG bật cả trên production. |
| 4 | **`print()` thay vì logging có cấu trúc**, in cả nội dung câu hỏi và câu trả lời | 33, 38 | Không có level, timestamp, không parse/search được; in nội dung người dùng có thể lộ dữ liệu cá nhân. |
| 5 | **Không có health check** (`/health`, `/ready`) | 42–43 | Platform không biết app chết hay chưa sẵn sàng để restart / ngừng route traffic. Gọi `GET /health` → **404**. |
| 6 | **Bind `host="localhost"`** | 51 | Trong container chỉ nhận kết nối từ chính container, bên ngoài (port mapping, load balancer) không gọi vào được. Phải dùng `0.0.0.0`. |
| 7 | **Port cứng `8000`**, không đọc `PORT` | 52 | Railway/Render inject `PORT` qua env var; app không nghe đúng cổng → health check fail, deploy fail. |
| 8 | **`reload=True`** luôn bật | 53 | Tiến trình reloader theo dõi file, tốn tài nguyên, không dùng cho production. |
| 9 | **Không xử lý graceful shutdown** (không lifespan, không handler SIGTERM) | cả file | Không có chỗ đóng kết nối DB / dọn dẹp khi platform tắt container. |
| 10 | **Input không validate, nhận `question` qua query string** | 31 | Câu hỏi nằm trên URL → bị ghi vào access log / proxy log; không giới hạn độ dài. |

### Exercise 1.2: Chạy bản develop

```bash
cd 01-localhost-vs-production/develop
python app.py
curl -i -X POST "http://localhost:8000/ask?question=Hello"
```

Kết quả:

```text
HTTP/1.1 200 OK
server: uvicorn
content-type: application/json

{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

Quan sát thêm:

- Gửi JSON body `{"question":"Hello"}` → **422** (`loc: ["query","question"]`): bản develop chỉ nhận query param.
- `GET /health` → **404**: không có health check.
- Log server in ra secret thật:

```text
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận.
```

→ Chạy được, nhưng **không production-ready**.

### Exercise 1.3: Comparison table

Chạy bản production (`cp .env.example .env`, `python app.py`):

```text
GET  /health                     → 200 {"status":"ok","uptime_seconds":2.8,"version":"1.0.0","environment":"development",...}
GET  /ready                      → 200 {"ready":true}
POST /ask {"question":"Hello"}   → 200 {"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock)...","model":"gpt-4o-mini"}
POST /ask {}                     → 422 {"detail":"question field is required"}
kill -TERM <pid>                 → "Shutting down / Waiting for application shutdown / Application shutdown complete"
ENVIRONMENT=production, không có AGENT_API_KEY → ValueError: AGENT_API_KEY must be set in production!
```

| Feature | Develop | Production | Tại sao quan trọng? |
|---------|---------|------------|---------------------|
| Config | Hardcode trong code (`DEBUG`, `MAX_TOKENS`, key) | Đọc từ env var qua `config.py` (dataclass `Settings`), có `.env.example` | Cùng một image chạy được ở dev/staging/prod chỉ bằng đổi env; secret không nằm trong Git (12-Factor III). |
| Secrets | Key + mật khẩu DB trong code, còn bị `print` ra log | `OPENAI_API_KEY`, `AGENT_API_KEY` từ env; log chỉ ghi độ dài câu hỏi, không ghi key | Lộ key = mất tiền / mất dữ liệu; log thường được gửi cho nhiều người/hệ thống hơn code. |
| Fail fast | Không kiểm tra | `validate()` raise lỗi nếu `ENVIRONMENT=production` mà thiếu `AGENT_API_KEY` | Thà không khởi động còn hơn chạy production mà không có auth. |
| Health check | ❌ Không có (`/health` → 404) | ✅ `/health` (liveness) + `/ready` (readiness, 503 khi chưa sẵn sàng) | Platform dùng liveness để restart container chết, load balancer dùng readiness để không route traffic vào instance chưa sẵn sàng / đang tắt. |
| Logging | `print()` text tự do | JSON (`{"time","level","msg"}`) với event `agent_request` / `agent_response` | Log dạng JSON parse/search/alert được trên Loki, Datadog... Không log dữ liệu nhạy cảm. |
| Shutdown | Đột ngột, không có cleanup | `lifespan`: tắt `is_ready` trước, chờ request đang chạy, rồi mới dừng; có handler SIGTERM | Khi platform deploy/scale down, request đang xử lý không bị cắt ngang, kết nối được đóng sạch. |
| Host / Port | `localhost:8000` cứng | `HOST=0.0.0.0`, `PORT` từ env | Chạy được trong container và trên Railway/Render (inject `PORT`). |
| Reload | `reload=True` luôn bật | `reload=settings.debug` (chỉ khi `DEBUG=true`) | Production không cần file watcher, tránh tốn tài nguyên và restart bất ngờ. |
| Input API | Query string `?question=` | JSON body, trả 422 nếu thiếu `question` | Câu hỏi không bị lưu trong URL/access log; validate input rõ ràng. |
| CORS | Không cấu hình | `ALLOWED_ORIGINS` từ env | Chỉ frontend được phép mới gọi được từ trình duyệt. |

**Những điểm bản production vẫn chưa ổn (tự kiểm tra khi chạy):**

1. **JSON log thực tế không hiện ra.** Khi chạy chỉ thấy `WARNING:root:OPENAI_API_KEY not set — using mock LLM`, không có dòng `{"event":"startup"...}` hay `agent_request` nào. Nguyên nhân: `config.py` gọi `logging.warning(...)` lúc import, việc này tự gọi `basicConfig()` với format mặc định và level WARNING; vì vậy `logging.basicConfig(... JSON ...)` trong `app.py` không còn tác dụng (root logger đã có handler). Kiểm tra: sau khi import `app`, root level vẫn là `WARNING`, format vẫn là `%(levelname)s:%(name)s:%(message)s`. Sửa: cấu hình logging trước khi import `config`, hoặc `basicConfig(..., force=True)`.
2. **`.env` không được nạp**: `python-dotenv` có trong `requirements.txt` nhưng code không gọi `load_dotenv()`, nên `cp .env.example .env` không đổi được gì; app chạy bằng giá trị mặc định trong `config.py`. Phải `export` biến hoặc để platform inject.
3. **Handler SIGTERM tự viết không điều khiển shutdown**: `uvicorn.run()` cài signal handler của nó đè lên, xử lý shutdown xong rồi mới gọi lại handler cũ. Đã kiểm tra bằng cách bọc `handle_sigterm` để in ra: handler được gọi **sau** dòng `Finished server process`, tức là sau khi app đã tắt. Dòng `Received SIGTERM` vẫn không hiện vì nó dùng `logger.info` mà logging đang bị khoá ở mức WARNING (điểm 1). Graceful shutdown vẫn đúng vì uvicorn tự xử lý SIGTERM và gọi phần shutdown của `lifespan` (xem thêm Part 5, Exercise 5.2).

## Part 2: Docker

### Exercise 2.1: Dockerfile questions

File: `02-docker/develop/Dockerfile`

1. **Base image:** `python:3.11` (dòng 8), bản Debian đầy đủ có sẵn Python 3.11, pip và build tools (gcc, make...). Dễ dùng nhưng nặng (image cuối 1.17 GB, xem 2.2).
2. **Working directory:** `/app` (`WORKDIR /app`, dòng 11). Các lệnh `COPY`, `RUN`, `CMD` sau đó đều chạy trong `/app`; kiểm tra bằng `docker exec ... pwd` → `/app`.
3. **Vì sao `COPY requirements.txt` trước:** Docker cache từng layer; một layer chỉ build lại khi input của nó đổi (hoặc layer trước đó đổi). Copy `requirements.txt` rồi `pip install` trước khi copy code thì sửa code chỉ làm mất cache từ bước `COPY app.py` trở đi, bước cài deps vẫn dùng cache. Đã đo: sửa `app.py` (trên bản copy của build context) rồi build lại → `[3/7] COPY requirements.txt` và `[4/7] RUN pip install` đều `CACHED`, cả build mất **1.1 s**, so với **81 s** cho bước `pip install` ở lần build đầu. Nếu `COPY . .` trước thì sửa một dòng code cũng phải cài lại toàn bộ deps.
4. **CMD vs ENTRYPOINT:** `CMD ["python", "app.py"]` là lệnh mặc định, bị thay thế hoàn toàn khi truyền lệnh khác vào `docker run <image> <lệnh>` (ví dụ `docker run -it my-agent:develop sh` để debug). `ENTRYPOINT` là chương trình cố định luôn chạy; tham số của `docker run` được nối thêm vào sau nó (chỉ đổi được bằng `--entrypoint`). Hay dùng chung: `ENTRYPOINT ["uvicorn"]` + `CMD ["main:app", "--port", "8000"]` thì CMD là tham số mặc định cho ENTRYPOINT.

### Exercise 2.2: Build và run

```bash
# từ gốc repo
docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
docker run -d --name cp2-develop -p 8000:8000 my-agent:develop
curl -i -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
curl -i http://localhost:8000/health
```

Kết quả:

```text
HTTP/1.1 200 OK
server: uvicorn
content-type: application/json

{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}

HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":3.0,"container":true}
```

- Gửi JSON body `{"question":"What is Docker?"}` như trong `CODE_LAB.md` → **422**, vì bản develop nhận `question` qua query (README lưu ý số 3).
- `docker exec cp2-develop sh -c 'whoami; pwd'` → `root`, `/app`: container develop chạy bằng **root**.
- `docker logs cp2-develop` → thấy log uvicorn của 3 request (200, 200, 422).

**Image size:**

```text
$ docker images my-agent
IMAGE               ID             DISK USAGE
my-agent:advanced   1afc2b5976bc   188MB
my-agent:develop    2c98c16be4a3   1.17GB

$ docker image inspect my-agent:develop  --format '{{.Size}}'  → 1169510072  (1169.5 MB)
$ docker image inspect my-agent:advanced --format '{{.Size}}'  → 188415952   (188.4 MB)
```

### Exercise 2.3: Multi-stage build

File: `02-docker/production/Dockerfile`

- **Stage 1 (`builder`, `python:3.11-slim`):** cài `gcc`, `libpq-dev` rồi `pip install --user -r requirements.txt` → toàn bộ package nằm trong `/root/.local`. Stage này chỉ để build, không được deploy.
- **Stage 2 (`runtime`, `python:3.11-slim` sạch):** tạo user `appuser`, chỉ `COPY --from=builder /root/.local` (layer **38.2 MB** theo `docker history`), copy `main.py` và `utils/mock_llm.py`, chuyển sang `USER appuser`, thêm `HEALTHCHECK`, chạy `uvicorn ... --workers 2`.
- **Vì sao nhỏ hơn:**
  1. Base `python:3.11-slim` thay cho `python:3.11` full: bỏ phần lớn thư viện hệ thống, header, compiler đi kèm bản full. Đây là phần giảm nhiều nhất.
  2. `gcc`, `libpq-dev` và apt cache chỉ có ở stage builder; stage runtime không chứa chúng (`which gcc` trong container → không có).
  3. `pip install --no-cache-dir` không để lại cache tải package.

**So sánh đo được:**

| Image | Base | Size (`docker image inspect`) |
|---|---|---:|
| `my-agent:develop` | `python:3.11` single-stage | 1169.5 MB |
| `my-agent:advanced` | `python:3.11-slim` multi-stage | 188.4 MB |
| **Chênh lệch** | | **−981.1 MB = nhỏ hơn 83.9 %** (≈ 6.2 lần) |

Chạy thử `docker run -p 8000:8000 -e ENVIRONMENT=production my-agent:advanced`: `POST /ask` (JSON) → 200, `/ready` → `{"ready":true}`, `whoami` → `appuser` (không phải root).

**Quan sát thêm:**

- **Build stage 1 rất chậm trên mạng chậm:** `apt-get install gcc libpq-dev` mất **654 s** (~11 phút) trong tổng ~12 phút build. Hai gói này **không cần** cho `requirements.txt` hiện tại (`fastapi`, `uvicorn` đều có wheel build sẵn cho arm64), nên bỏ bước apt thì build nhanh hơn hẳn mà image cuối không đổi.
- **Image runtime vẫn có `pip`** (`/usr/local/bin/pip`), vì `python:3.11-slim` có sẵn pip. Phần lý thuyết trong `02-docker/README.md` nói "không có pip" là chưa chính xác; multi-stage chỉ loại bỏ được những gì *mình cài thêm* ở stage builder (gcc, libpq-dev).
- **Dòng log JSON không hợp lệ:** `main.py` dòng 63 nhét `json.dumps(...)` vào trong format `"msg":"%(message)s"` → ra `"msg":"{"event": "request", ...}"` (dấu `"` lồng nhau), công cụ parse JSON sẽ lỗi.
- `.dockerignore` có hiệu lực là file ở **gốc repo** (build context là gốc), không phải `02-docker/develop/.dockerignore`. Hai file có nội dung giống nhau nên kết quả không đổi; context gửi lên daemon chỉ ~1 KB (`.venv/`, `.git/`, `.env` đều bị loại).

### Exercise 2.4: Docker Compose stack

```bash
docker compose -p k5-day14-docker -f 02-docker/production/docker-compose.yml up -d --build
docker compose -p k5-day14-docker -f 02-docker/production/docker-compose.yml ps
```

```text
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 14 seconds (healthy)   8000/tcp
nginx     nginx:alpine            Up 14 seconds             0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 25 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 25 seconds (healthy)   6379/tcp
```

Thứ tự khởi động đúng theo `depends_on`: redis + qdrant **Healthy** → agent start → nginx start.

**Architecture diagram:**

```text
            Client (curl / browser)
                     │
                     │ http://localhost:80   (chỉ nginx publish port ra host)
                     ▼
┌──────────────── Docker network "internal" (bridge) ────────────────┐
│                                                                    │
│   ┌──────────────────────────┐                                     │
│   │ nginx (nginx:alpine)     │  reverse proxy, rate limit          │
│   │ :80                      │  10 r/s + burst 20, security headers│
│   └────────────┬─────────────┘                                     │
│                │ proxy_pass http://agent:8000                      │
│                ▼                                                   │
│   ┌──────────────────────────┐                                     │
│   │ agent (FastAPI, uvicorn) │  image multi-stage, user appuser    │
│   │ :8000                    │  healthcheck GET /health            │
│   └──────┬────────────┬──────┘                                     │
│          │            │                                            │
│          │ REDIS_URL  │ QDRANT_URL                                 │
│          ▼            ▼                                            │
│   ┌────────────┐  ┌──────────────┐                                 │
│   │ redis:7    │  │ qdrant v1.9  │                                 │
│   │ :6379      │  │ :6333        │                                 │
│   └─────┬──────┘  └──────┬───────┘                                 │
└─────────┼────────────────┼─────────────────────────────────────────┘
          ▼                ▼
   volume redis_data   volume qdrant_data

Client → Nginx (:80) → Agent (:8000) → Redis (:6379) / Qdrant (:6333)
```

Các service nói chuyện với nhau qua network bridge `internal`, gọi nhau bằng **tên service** (Docker DNS: `agent`, `redis`, `qdrant`). Chỉ nginx publish port ra host; agent, redis, qdrant không có port trên host (thử `curl localhost:8000/health` → *connection refused*).

**Test qua Nginx:**

```text
$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"status":"ok","uptime_seconds":22.3,"version":"2.0.0","timestamp":"2026-11-26T08:04:36.748665"}

$ curl -i http://localhost/ask -X POST -H "Content-Type: application/json" -d '{"question": "Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx

{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

- Header `Server: nginx` (không có version, do `server_tokens off`) và 3 security header chứng tỏ request đi qua Nginx.
- **Rate limit của Nginx:** gửi 40 request `/ask` song song → **21 × 200, 19 × 429** (khớp `rate=10r/s burst=20 nodelay`: 1 + 20 burst được qua). `/health` nằm ở `location` riêng nên không bị rate limit.
- Gọi `/` từ trong container agent → `"environment":"staging"`: env var trong `docker-compose.yml` đã được truyền vào.

**Quan sát thêm:**

- `main.py` **không dùng Redis hay Qdrant**: `REDIS_URL`, `QDRANT_URL` được truyền vào nhưng code không đọc. Mũi tên agent → redis/qdrant là kiến trúc dự kiến; hiện tại chỉ có `depends_on` (chờ healthy).
- Port `443` được publish nhưng `nginx.conf` không có `listen 443` / cert, nên HTTPS chưa chạy.
- `docker compose` cảnh báo `the attribute 'version' is obsolete`: Compose v2 bỏ qua trường `version: "3.9"`.

Dừng stack: `docker compose -p k5-day14-docker -f 02-docker/production/docker-compose.yml down`.

## Part 3: Cloud Deployment

### Exercise 3.1: Railway deployment

- URL: https://agent-production-694f3b02.up.railway.app (agent Part 6, thư mục `06-lab-complete/`)
- Screenshot: [dashboard](screenshots/dashboard.png) · [running](screenshots/running.png) · [test](screenshots/test.png)
- Chi tiết lệnh và biến môi trường: [DEPLOYMENT.md](DEPLOYMENT.md)

Các bước đã làm:

```bash
brew install railway && railway login
cd 06-lab-complete
railway init --name day14-agent
railway add --database redis          # service Redis có volume
railway add --service agent
railway variables --service agent --skip-deploys \
  --set "AGENT_API_KEY=<secret>" --set 'REDIS_URL=${{Redis.REDIS_URL}}' \
  --set ENVIRONMENT=production --set LOG_LEVEL=INFO --set RATE_LIMIT_PER_MINUTE=10 \
  --set DAILY_BUDGET_USD=1.0 --set WEB_CONCURRENCY=2
railway up --service agent --detach   # build theo railway.toml → Dockerfile
railway domain --service agent        # sinh URL public
```

Kết quả 4 lệnh tự kiểm CP6: `/health` 200 · `/ready` 200 (`{"ready":true}`, nghĩa là kết nối được Redis) · `/ask` không có key 401 · `/ask` có key 200. Gọi 12 lần liên tiếp thì từ lần thứ 10 trả `429` (giới hạn 10/phút; lần gọi `/ask` có key ngay trước đó đã dùng 1 suất trong cửa sổ 60 giây, nên chỉ còn 9), nên rate limit trên Redis chạy đúng trên cloud.

Ghi chú:

- Trong log, app khởi động với `port=8080`: Railway tự cấp `PORT` và Dockerfile đọc `${PORT:-8000}`, nên không phải sửa gì.
- Ngay sau khi tạo domain, khoảng 1 phút đầu có lúc nhận `404 "Application not found"` dù log app đã báo `/health 200`. Đó là edge của Railway chưa định tuyến xong domain mới, đợi thêm thì hết.
- CLI 5.x cảnh báo *Config as Code (`railway.toml`) is deprecated*, nên chuyển sang `.railway/railway.ts` trước 2026-12-01. Lần deploy này `railway.toml` vẫn chạy bình thường.

### Exercise 3.2: So sánh `railway.toml` với `render.yaml`

| Khía cạnh | `railway.toml` | `render.yaml` | Vì sao khác |
|---|---|---|---|
| Phạm vi | Chỉ cấu hình **1 service** (build + deploy) | Blueprint khai báo **cả hạ tầng**: web service + Key Value (Redis) | Railway tạo service/DB bằng CLI hoặc dashboard, file chỉ mô tả cách build/chạy; Render dựng cả stack từ một file |
| Build | `builder = "DOCKERFILE"`, `dockerfilePath` | `runtime: docker`, `dockerfilePath`, thêm `rootDir: 06-lab-complete` | `railway up` upload thư mục hiện tại nên không cần rootDir; Render kéo cả repo từ Git nên phải chỉ thư mục con |
| Redis | Không khai báo; đặt biến `REDIS_URL=${{Redis.REDIS_URL}}` (reference variable) | `fromService` → `connectionString` của `day14-redis` | Cùng ý tưởng “lấy URL từ service khác” nhưng Railway làm ở tầng biến, Render làm trong Blueprint |
| Secret | `AGENT_API_KEY` đặt tay qua `railway variables` | `generateValue: true`: Render tự sinh | Cả hai đều không để secret trong Git |
| Health check | `healthcheckPath`, `healthcheckTimeout = 60` | `healthCheckPath` | Railway dùng health check để quyết định deploy thành công; Render dùng cho zero-downtime deploy |
| Restart | `restartPolicyType = "ON_FAILURE"`, tối đa 3 lần | Không có; Render tự restart | Render không cho cấu hình restart policy |
| Plan / region | Không có trong file (chọn ở project) | `plan: free`, `region: singapore` | Render gắn plan và region theo từng service trong Blueprint |
| Deploy | Thủ công: `railway up` (hoặc nối GitHub) | `autoDeploy: true`: tự deploy khi push | Render là luồng Git-first, Railway CLI-first |

### Exercise 3.3: Pipeline Cloud Run

`cloudbuild.yaml` chạy 4 bước nối tiếp nhau, mỗi bước `waitFor` bước trước. **(1) test**: dùng `python:3.11-slim`, cài requirements rồi chạy `pytest`; test fail thì pipeline dừng. **(2) build**: build image, gắn 2 tag `:$COMMIT_SHA` và `:latest`, `--cache-from` image `latest` để tái dùng layer. **(3) push**: đẩy cả 2 tag lên `gcr.io/$PROJECT_ID/ai-agent`. **(4) deploy**: `gcloud run deploy` image theo `COMMIT_SHA`, nên mỗi lần deploy trỏ đúng một commit và rollback được. Bước này đặt region `asia-southeast1`, 512Mi/1 CPU, min 1/max 10 instance, lấy `OPENAI_API_KEY` từ Secret Manager. `service.yaml` mô tả cùng service đó dưới dạng IaC (Knative): `containerConcurrency: 80`, `minScale 1` để tránh cold start, `livenessProbe` gọi `/health`, `startupProbe` gọi `/ready`, secret lấy qua `secretKeyRef`. Áp dụng bằng `gcloud run services replace`.

## Part 4: API Security

> Cổng 8000 trên máy đang bị một project khác dùng, nên cả hai app Part 4 chạy bằng `PORT=8010` (app đọc biến `PORT`). Mã HTTP và nội dung response không đổi. Token trong bài đã được che.

### Exercise 4.1: API Key authentication

File: `04-api-gateway/develop/app.py`

- **Key được check ở đâu:** trong dependency `verify_api_key()` (dòng 39–54). Header được đọc bằng `APIKeyHeader(name="X-API-Key", auto_error=False)` (dòng 36), rồi gắn vào endpoint bằng `_key: str = Depends(verify_api_key)` (dòng 70). Chỉ `/ask` cần key; `/` và `/health` để public (platform cần gọi `/health`).
- **Sai key thì sao:** không có header → **401** `Missing API key`; có header nhưng sai → **403** `Invalid API key.` Request bị chặn trước khi chạy code endpoint, nên không tốn tiền gọi LLM.
- **Rotate key:** key đọc từ env `AGENT_API_KEY` lúc khởi động (dòng 35), nên rotate = đặt giá trị mới trên platform / secret manager rồi restart (redeploy) app; không sửa code. Đã thử: restart với `AGENT_API_KEY=rotated-key-456` → key cũ `secret-key-123` bị **403**, key mới **200**. Muốn rotate không downtime thì cho phép tạm thời 2 key (cũ + mới) trong thời gian chuyển đổi, ví dụ `AGENT_API_KEYS=old,new`.

```bash
AGENT_API_KEY=secret-key-123 PORT=8010 python app.py
```

```text
$ curl -i http://localhost:8010/ask -X POST -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

$ curl -i http://localhost:8010/ask -X POST -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

$ curl -i http://localhost:8010/ask -X POST -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

**Điểm chưa ổn:** nếu quên đặt env thì app dùng key mặc định `demo-key-change-in-production` (dòng 35) thay vì từ chối khởi động; lúc start app còn `print` key ra log (dòng 91–92); so sánh key bằng `!=` thay vì `secrets.compare_digest` (có thể bị timing attack).

### Exercise 4.2: JWT authentication

File: `04-api-gateway/production/auth.py`

**JWT flow:**

1. `POST /auth/token` với username/password → `authenticate_user()` kiểm tra trong `DEMO_USERS` (sai → 401 `Invalid credentials`).
2. `create_token()` ký payload `{sub, role, iat, exp}` bằng HS256 với `JWT_SECRET` (env, có giá trị mặc định). Token sống 60 phút.
3. Client gửi `Authorization: Bearer <token>`. `verify_token()` kiểm tra chữ ký và `exp` bằng `jwt.decode`, lấy `username` + `role` từ payload, **không cần tra DB** mỗi request (stateless).
4. Không có token → 401; hết hạn → 401 `Token expired`; token bị sửa / sai chữ ký → 403 `Invalid token.`

```text
$ curl -X POST http://localhost:8010/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
{"access_token": "eyJhbGciOi...MASKED..._laxZs", "token_type": "bearer", "expires_in_minutes": 60, ...}

# payload giải mã (không cần secret, vì JWT chỉ ký chứ không mã hoá):
{'sub': 'student', 'role': 'user', 'iat': 1795681824, 'exp': 1795685424}   → sống 60 phút

$ curl -i http://localhost:8010/ask -X POST -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
x-content-type-options: nosniff
x-frame-options: DENY
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

# đổi 1 ký tự cuối của token:
HTTP/1.1 403 Forbidden
{"detail":"Invalid token."}

$ curl -i http://localhost:8010/ask -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 200 OK
{"question":"Explain JWT","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.","usage":{"requests_remaining":9,"budget_remaining_usd":1.6e-05}}
```

Thêm: sai mật khẩu ở `/auth/token` → 401; `/admin/stats` với token `student` → 403 (`Admin only`), với token `teacher` → 200; `question` rỗng hoặc dài 1001 ký tự → 422 (Pydantic `min_length=1, max_length=1000`).

### Exercise 4.3: Rate limiting

File: `04-api-gateway/production/rate_limiter.py`

- **Algorithm:** **sliding window log**. Mỗi user có một `deque` timestamp; mỗi request bỏ các timestamp cũ hơn 60 s rồi đếm phần còn lại (dòng 35–45). Không phải token bucket. Docstring gọi là "Sliding Window Counter" nhưng code lưu từng timestamp, tức là dạng *log*.
- **Limit:** user thường **10 request / 60 s** (`rate_limiter_user`), admin **100 request / 60 s** (`rate_limiter_admin`), dòng 86–87.
- **Bypass cho admin:** `app.py` dòng 141 chọn limiter theo `role` trong JWT: `role == "admin"` → limiter 100/phút. Đây là nới limit chứ không bỏ hẳn; muốn bỏ hẳn thì bỏ qua `limiter.check()` khi `role == "admin"`. Role nằm trong token đã ký, nên user không tự sửa role được (sửa token → 403).
- Request bị 429 **không** bị tính vào window (raise trước `window.append`), nên client chờ đúng `Retry-After` là gọi lại được.

Vòng lặp 20 request với token `student`:

```text
 1: HTTP 200 {"requests_remaining": 9, ...}
 2: HTTP 200 {"requests_remaining": 8, ...}
 ...
 9: HTTP 200 {"requests_remaining": 1, ...}
10: HTTP 200 {"requests_remaining": 0, ...}
11: HTTP 429 {"error": "Rate limit exceeded", "limit": 10, "window_seconds": 60, "retry_after_seconds": 59}
 ...
20: HTTP 429 {"error": "Rate limit exceeded", "limit": 10, "window_seconds": 60, "retry_after_seconds": 59}
```

Một response 429 đầy đủ (`curl -i`):

```text
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
x-ratelimit-reset: 1795681900
retry-after: 45
content-type: application/json
x-content-type-options: nosniff
x-frame-options: DENY

{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":45}}
```

Token `teacher` (admin) gửi 15 request liên tiếp → **15 × 200**.

**Điểm chưa ổn:** limiter nằm trong RAM của một process. Chạy 3 instance (Part 5) thì mỗi instance đếm riêng → thực tế 30 req/phút; restart là mất bộ đếm. Production cần đếm trong Redis (ví dụ sorted set `ZADD`/`ZREMRANGEBYSCORE` trong một script).

### Exercise 4.4: Cost guard

**Cách `cost_guard.py` có sẵn hoạt động:**

1. `check_budget(user)` chạy **trước** khi gọi LLM: tổng chi phí toàn hệ thống ≥ $10/ngày → **503**; chi phí của user trong ngày ≥ $1 → **402 Payment Required**; ≥ 80 % → ghi log warning.
2. Sau khi gọi LLM, `record_usage()` cộng token vào/ra, tính tiền theo giá GPT-4o-mini ($0.15 / 1M input, $0.60 / 1M output).
3. Reset theo ngày: record lưu `day`, sang ngày mới thì `_get_record()` tạo record mới.
4. Hạn chế: lưu trong RAM (mất khi restart, không chia sẻ giữa các instance); check rồi mới cộng nên request cuối có thể vượt budget một chút.

**Rate limit và cost guard khác nhau:** rate limit chặn *tốc độ* (10 req/phút) để chống spam/DoS; cost guard chặn *tổng tiền* theo thời gian dài. User gửi đúng 10 req/phút nhưng mỗi câu hỏi dài, gửi suốt 24 giờ thì không bao giờ bị 429, mà vẫn đốt tiền: chỉ cost guard chặn được. Ngược lại cost guard không ngăn được một burst làm sập server. Vì vậy cần cả hai.

**Implement `check_budget` theo đề bài ($10/user/tháng, lưu trong Redis, reset đầu tháng):**

```python
from datetime import datetime, timezone
import redis

MONTHLY_BUDGET_USD = 10.0
MICRO = 1_000_000  # lưu tiền dạng số nguyên micro-dollar, tránh lỗi làm tròn float

# Check + cộng trong MỘT Lua script → Redis chạy nguyên khối, không có race condition
_CHECK_AND_RESERVE = """
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local cost = tonumber(ARGV[1])
if current + cost > tonumber(ARGV[2]) then
  return -1
end
local new_total = redis.call('INCRBY', KEYS[1], cost)
redis.call('EXPIREAT', KEYS[1], ARGV[3])
return new_total
"""

def _month_key(user_id: str, now: datetime) -> tuple[str, int]:
    month = now.strftime("%Y-%m")                       # key mới mỗi tháng → tự reset
    if now.month == 12:
        next_month = now.replace(year=now.year + 1, month=1, day=1, hour=0, minute=0, second=0, microsecond=0)
    else:
        next_month = now.replace(month=now.month + 1, day=1, hour=0, minute=0, second=0, microsecond=0)
    return f"budget:{user_id}:{month}", int(next_month.timestamp()) + 7 * 24 * 3600  # giữ thêm 7 ngày để đối soát

class BudgetGuard:
    def __init__(self, r: redis.Redis, monthly_budget_usd: float = MONTHLY_BUDGET_USD):
        self.r = r
        self.budget_micro = int(round(monthly_budget_usd * MICRO))
        self._script = r.register_script(_CHECK_AND_RESERVE)

    def check_budget(self, user_id: str, estimated_cost: float, now: datetime | None = None) -> bool:
        """True = còn budget (đã trừ estimated_cost); False = vượt budget (không trừ gì)."""
        if estimated_cost < 0:
            raise ValueError("estimated_cost must be >= 0")
        now = now or datetime.now(timezone.utc)
        key, expire_at = _month_key(user_id, now)
        cost_micro = int(round(estimated_cost * MICRO))
        return self._script(keys=[key], args=[cost_micro, self.budget_micro, expire_at]) != -1
```

Khác với lời giải mẫu trong `CODE_LAB.md` (`GET` rồi `INCRBYFLOAT`):

- **Atomic:** lời giải mẫu đọc rồi mới cộng bằng 2 lệnh riêng. Nhiều request cùng lúc (nhiều instance) đều đọc thấy còn tiền và cùng được qua → vượt budget. Lua script chạy nguyên khối trong Redis.
- **Số nguyên micro-dollar** thay vì float: 1000 lần × $0.01 ra đúng $10.00.
- **Tháng tính theo UTC** và `EXPIREAT` tới đầu tháng sau (+7 ngày) thay vì `expire(32 ngày)` tính từ lần ghi cuối.
- Request bị từ chối **không** bị cộng tiền.

**Test với Redis thật** (`docker run -p 6390:6379 redis:7-alpine`, 6 test, tất cả pass):

```text
1. limit $10: 9.99 ok, +0.01 ok (=10.00), +0.000001 blocked, spent = 10.0
2. 1000 x $0.01 -> spent = 10.0 (1001st blocked)
3. carol independent of alice/bob: ok
4. alice in 2026-12 -> allowed again, spent Dec = 1.0 | Nov key still 10.0
   TTL budget:alice:2026-11 = 1006029 s, expire at 2026-12-08 00:00:00+00:00
5. atomic (Lua): allowed = 40 of 200, spent = 10.0
6. naive GET+INCRBYFLOAT: spent = 11.75 USD (budget 10) -> overshoot
ALL ASSERTIONS PASSED
```

Test 5 và 6 cho thấy khác biệt: 200 request song song × $0.25 với bản Lua thì đúng 40 request qua, tiêu đúng $10.00; cùng kiểu tải với lời giải mẫu thì tiêu **$11.75**, vượt budget 17.5 %.

**Lỗi tìm thấy trong `production/app.py`:**

- Dòng 160: `"budget_remaining_usd": usage.total_cost_usd` thực ra trả về **số tiền đã tiêu**, không phải số tiền còn lại. Vòng lặp 4.3 cho thấy giá trị này **tăng** dần (0.000209 → 0.000374), trong khi `/me/usage` báo `budget_remaining_usd: 0.999626`. Sửa: `cost_guard.daily_budget_usd - usage.total_cost_usd`.
- `limiter.check()` chạy trước `cost_guard.check_budget()`: user hết budget (402) vẫn bị trừ 1 lượt rate limit.
- Middleware xoá header `server`, nhưng response vẫn có `server: uvicorn`, vì uvicorn thêm header này *sau* middleware. Muốn ẩn phải chạy `uvicorn --no-server-header`.
- `JWT_SECRET` có giá trị mặc định trong code (`auth.py` dòng 22) và `uvicorn.run(..., reload=True)` vẫn bật, giống anti-pattern ở Part 1.

## Part 5: Scaling & Reliability

> Cổng 8000 vẫn bận (project khác), nên app `develop/` chạy bằng `PORT=8010`; hai instance local ở 5.3 chạy cổng 8011/8012. Stack Docker 5.4–5.5 dùng đúng cổng 8080 và `-p k5-day14-scaling` như README lưu ý số 7.

### Exercise 5.1: Health checks

File: `05-scaling-reliability/develop/app.py`, phần implement:

```python
@app.get("/health")
def health():                       # LIVENESS: process còn sống không?
    uptime = round(time.time() - START_TIME, 1)
    checks = {}
    mem = psutil.virtual_memory()   # chỉ check thứ của chính process/máy, KHÔNG check Redis/DB
    checks["memory"] = {"status": "ok" if mem.percent < 90 else "degraded", "used_percent": mem.percent}
    overall = "ok" if all(v["status"] == "ok" for v in checks.values()) else "degraded"
    return {"status": overall, "uptime_seconds": uptime, "version": "1.0.0", ...}   # luôn 200 nếu process chạy

@app.get("/ready")
def ready():                        # READINESS: có nên route traffic vào không?
    if not _is_ready:               # False khi đang startup hoặc đang shutdown
        raise HTTPException(503, "Agent not ready. Check back in a few seconds.")
    return {"ready": True, "in_flight_requests": _in_flight_requests}
```

Bản có dependency (`production/app.py` dòng 208–215): `/ready` gọi `_redis.ping()`, lỗi thì **503**.

```text
$ curl -i http://localhost:8010/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":2.8,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T08:41:20.012929+00:00","checks":{"memory":{"status":"ok","used_percent":74.3}}}

$ curl -i http://localhost:8010/ready
HTTP/1.1 200 OK
{"ready":true,"in_flight_requests":1}
```

**Liveness khác readiness ở đâu:** `/health` fail → platform **restart** container; `/ready` fail → load balancer **ngừng gửi traffic** nhưng không restart. Vì vậy `/health` không được phụ thuộc Redis/DB: Redis chết mà `/health` trả lỗi thì platform restart *mọi* instance liên tục, trong khi restart không sửa được Redis. Đúng là: Redis chết → `/health` 200, `/ready` 503 (tiêu chí của Part 6).

**Lỗi tìm thấy khi chạy:** `/ask` là `async def` nhưng gọi `ask()` có `time.sleep(3)` (mock develop có delay 3 s), nên **chặn cả event loop**. Gửi `/ask` rồi 0.5 s sau gọi `/health` → `/health` mất **2.52 s** mới trả lời. LLM thật chậm hơn timeout của healthcheck (5 s ở compose Part 5) thì platform tưởng container chết và restart nó giữa chừng. Sửa: khai báo `def ask_agent` (FastAPI chạy trong threadpool) hoặc `await asyncio.to_thread(ask, question)`. Ngoài ra `in_flight_requests` đếm cả chính request `/ready` (nên luôn ≥ 1).

### Exercise 5.2: Graceful shutdown

Với uvicorn, cách đúng **không phải** tự viết `signal.signal(SIGTERM, ...)` rồi tự `sys.exit`, vì uvicorn đã cài handler riêng. Bốn bước của đề bài được làm như sau:

```python
@asynccontextmanager
async def lifespan(app):
    global _is_ready
    _is_ready = True            # startup xong
    yield
    # ── chạy sau khi uvicorn nhận SIGTERM ──
    _is_ready = False           # 1. /ready → 503, load balancer ngừng gửi request mới
    # 2. request đang chạy: uvicorn đã chờ xong TRƯỚC khi vào đây (timeout_graceful_shutdown=30)
    redis_client.close()        # 3. đóng kết nối
    # 4. return → uvicorn exit 0

uvicorn.run(app, host="0.0.0.0", port=port, timeout_graceful_shutdown=30)
```

Test: gửi `/ask` (mất 3 s), 0.5 s sau `kill -TERM <pid>`, 0.5 s sau nữa gửi thêm một request mới:

```text
t0 send ask:      15:41:46.459
t0+0.5 SIGTERM:   15:41:46.968
in-flight /ask  → {"answer":"Tôi là AI agent được deploy lên cloud..."}  [HTTP 200, 3.04s]   ← hoàn thành
request mới     → curl: (56) Recv failure: Connection reset by peer  [HTTP 000]          ← bị từ chối
process exited:   15:41:49.830
```

Log server:

```text
INFO:     Shutting down
INFO:     127.0.0.1:53801 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 15:41:49,609 INFO 🔄 Graceful shutdown initiated...
2026-11-26 15:41:49,609 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [68282]
2026-11-26 15:41:49,610 INFO Received signal 15 — uvicorn will handle graceful shutdown
```

→ Request đang chạy **hoàn thành 200** dù SIGTERM đến giữa chừng; uvicorn ngừng nhận kết nối mới; process thoát sạch sau ~2.9 s.

**Quan sát thêm:**

- Thứ tự thật: uvicorn **chờ hết request đang chạy trước**, rồi mới chạy phần shutdown của `lifespan`. Vì vậy vòng `while _in_flight_requests > 0` trong lifespan không bao giờ chạy (không có dòng `Waiting for ... in-flight`), và `/ready` không kịp trả 503 cho load balancer vì socket đã đóng. Trên Kubernetes phải thêm `preStop: sleep 5` để load balancer kịp bỏ instance ra trước khi app ngừng nhận kết nối.
- `handle_sigterm` tự viết chỉ chạy **sau khi** shutdown xong (dòng `Received signal 15` ở cuối log): uvicorn 0.30 giữ signal lại rồi gọi lại handler cũ khi đã tắt. Handler này chỉ để log, không điều khiển được shutdown.
- Vòng chờ trong lifespan dùng `time.sleep(1)` trong hàm `async`, nên nếu có chạy thì cũng chặn event loop; phải dùng `await asyncio.sleep(1)`.

### Exercise 5.3: Stateless design

File: `05-scaling-reliability/production/app.py`. Code đã stateless: mọi session/history lưu trong Redis với key `session:<id>` và TTL 1 giờ (`save_session` / `load_session`, dòng 59–73); instance không giữ gì trong RAM. Theo hướng của đề bài, refactor anti-pattern thành:

```python
# ❌ conversation_history = {}  → mỗi instance một bản riêng, mất khi restart
# ✅
def append_to_history(session_id: str, role: str, content: str):
    key = f"history:{session_id}"
    r.rpush(key, json.dumps({"role": role, "content": content, "ts": time.time()}))
    r.ltrim(key, -20, -1)      # giữ 20 message cuối
    r.expire(key, 3600)

def load_history(session_id: str) -> list[dict]:
    return [json.loads(m) for m in r.lrange(f"history:{session_id}", 0, -1)]
```

`RPUSH` là atomic, tốt hơn cách hiện tại của `append_to_history` (đọc cả JSON → sửa → ghi lại): 2 request cùng session chạy song song trên 2 instance thì một message bị ghi đè mất.

**Chứng minh bằng 2 instance local** (`uvicorn app:app --port 8011` và `--port 8012`, cùng một `session_id`, lượt 1 vào 8011, lượt 2 vào 8012):

| | Không có Redis (app tự fallback in-memory) | Có Redis chung |
|---|---|---|
| History đọc trên 8011 | 2 message: chỉ `What is Docker?` + trả lời | 4 message |
| History đọc trên 8012 | 2 message: chỉ `What is Redis?` + trả lời | 4 message |
| Kết luận | Session bị **tách đôi**, mỗi instance nhớ một nửa cuộc hội thoại | Instance nào cũng thấy đủ |

**Điểm chưa ổn trong `production/app.py`:**

- **Fallback in-memory âm thầm:** lúc import, nếu `ping()` Redis lỗi thì `USE_REDIS = False` vĩnh viễn (dòng 42–45), chỉ in một dòng cảnh báo. Instance khởi động lúc Redis chưa lên sẽ chạy in-memory mãi, `/ready` vẫn 200, và gây đúng lỗi tách session ở bảng trên. Production nên fail (503 ở `/ready`) thay vì fallback.
- **`turn` sai lệch 1:** history được load *sau khi* đã thêm câu hỏi hiện tại rồi lại `+ 1` (dòng 154), nên câu hỏi đầu tiên báo `turn = 2`. Đã thấy khi chạy.
- `python app.py` không chạy được: `uvicorn.run(app, reload=True)` với object app → `WARNING: You must pass the application as an import string to enable 'reload'` rồi thoát ngay. Dockerfile chạy `uvicorn app:app` nên container không bị.

### Exercise 5.4: Load balancing

```bash
cd 05-scaling-reliability/production
docker compose -p k5-day14-scaling up -d --build --scale agent=3
```

```text
NAME                       STATUS                    PORTS
k5-day14-scaling-agent-1   Up 8 seconds (healthy)    8000/tcp
k5-day14-scaling-agent-2   Up 8 seconds (healthy)    8000/tcp
k5-day14-scaling-agent-3   Up 8 seconds (healthy)    8000/tcp
k5-day14-scaling-nginx-1   Up 8 seconds              0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up 19 seconds (healthy)   6379/tcp
```

10 request `POST http://localhost:8080/chat`, mỗi request không có `session_id`:

```text
 1 instance-08a6ab | X-Served-By: 192.168.156.3:8000 | redis
 2 instance-ae0631 | X-Served-By: 192.168.156.4:8000 | redis
 3 instance-4d3556 | X-Served-By: 192.168.156.5:8000 | redis
 4 instance-08a6ab | X-Served-By: 192.168.156.3:8000 | redis
 ...
10 instance-08a6ab | X-Served-By: 192.168.156.3:8000 | redis

$ docker compose -p k5-day14-scaling logs agent | grep 'POST /chat' | ...
   3 agent-1
   4 agent-2
   3 agent-3
```

Nginx chia **round-robin** đều cho 3 instance (3/4/3). `server agent:8000` trong `upstream` được Docker DNS phân giải ra 3 IP lúc Nginx khởi động.

**Tắt 1 instance giữa chừng** (`docker kill k5-day14-scaling-agent-2`, SIGKILL giả lập crash), tiếp tục chat trong cùng session:

```text
200 0.143s instance-ae0631        ← q1
200 0.131s instance-4d3556        ← q2
200 0.142s instance-08a6ab        ← q3
>>> docker kill agent-2
200 0.157s instance-ae0631        ← q4
200 0.138s instance-4d3556        ← q5
000 10.001s (curl timeout 10s)    ← q6: tới lượt agent-2 đã chết
200 0.137s instance-ae0631        ← q7
200 0.117s instance-4d3556        ← q8
000 10.007s (curl timeout 10s)    ← q9
history: count = 14 | user msgs: ['q1','q2','q3','q4','q5','q7','q8']
```

Cho curl chờ lâu hơn (`-m 90`): request tới lượt instance chết trả **200 sau 22.8 s**, các request khác ~0.14 s. Log Nginx: `connect() failed (113: Host is unreachable) while connecting to upstream`.

**Giải thích:**

- **State không mất:** instance chết nhưng session vẫn đủ q1–q8 (trừ các request bị timeout phía client), vì history nằm trong Redis chứ không trong instance.
- **Failover chậm:** container chết thì IP của nó không còn ai trả lời, nên không có *connection refused* ngay mà phải chờ tới khi báo *Host unreachable*. `proxy_next_upstream error timeout` rồi mới chuyển sang instance khác. Sau một lần lỗi, Nginx bỏ instance đó ra 10 s (`max_fails=1 fail_timeout=10s` mặc định), rồi thử lại, nên cứ ~10 s lại có một request bị chậm. Sửa: đặt `proxy_connect_timeout 2s;` và `server agent:8000 max_fails=1 fail_timeout=30s;`.
- `restart: unless-stopped` **không** tự bật lại container bị `docker kill` (Docker coi là dừng thủ công). `docker start` lại thì agent-2 nhận lại IP cũ `192.168.156.3` và tham gia round-robin ngay. Nếu IP đổi thì Nginx không biết, vì `upstream` chỉ resolve DNS lúc khởi động (dòng `resolver` không áp dụng cho `server` trong `upstream` ở Nginx open-source).

### Exercise 5.5: Test stateless

```text
$ python test_stateless.py
Session ID: 6373eab8-c25e-42df-9a2c-7d1fcfa8a0aa

Request 1: [instance-ae0631]   Q: What is Docker?
Request 2: [instance-4d3556]   Q: Why do we need containers?
Request 3: [instance-08a6ab]   Q: What is Kubernetes?
Request 4: [instance-ae0631]   Q: How does load balancing work?
Request 5: [instance-4d3556]   Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-ae0631', 'instance-4d3556', 'instance-08a6ab'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
  [user]: What is Docker?...
  [assistant]: Container là cách đóng gói app để chạy ở mọi nơi. Build once...
  ...
  [user]: What is Redis used for?...
  [assistant]: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã đư...

✅ Session history preserved across all instances via Redis!
```

**Giải thích kết quả:** 5 câu của cùng một session đi qua **cả 3 instance** (round-robin: ae0631 → 4d3556 → 08a6ab → ...), nhưng history đọc lại có đủ **10 message** (5 user + 5 assistant) đúng thứ tự. Mỗi request, instance nhận được đọc history từ Redis, thêm câu mới, ghi lại Redis; không instance nào giữ state riêng. Nếu lưu trong RAM thì như bảng ở 5.3: mỗi instance chỉ thấy phần của mình và `GET /history` trả kết quả khác nhau tuỳ request rơi vào instance nào.

Dừng stack: `docker compose -p k5-day14-scaling down`.

## Part 6: Final Project

Chạy trong `06-lab-complete/`, có Docker (OrbStack, Docker 29.8.2), Python 3.11 (`posix`):

```bash
cd 06-lab-complete
python check_production_ready.py
```

```text
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Một số dòng chi tiết trong cùng lần chạy: image **207 MB** (MiB, theo script); `429 sau 5 request thành công (RATE_LIMIT_PER_MINUTE=5)` với 2 worker; restart agent vẫn 429; `docker stop` → **exit code 0, 0.5 s**; 18 dòng log của app đều là JSON hợp lệ.

### Cách làm từng phần

| Tiêu chí | File | Cách làm |
|---|---|---|
| 1. Dockerfile | `Dockerfile` | 2 stage: `builder` (`python:3.11-slim`) tạo virtualenv `/opt/venv` và `pip install --only-binary=:all:`; `runtime` (`python:3.11-slim` sạch) chỉ copy `/opt/venv`, `app/`, `utils/`. User `agent` uid 10001, `HEALTHCHECK` gọi `/health` theo `PORT`. `CMD ["sh","-c","exec uvicorn ... --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-2} --timeout-graceful-shutdown 8 --no-server-header"]`: `exec` để uvicorn là **PID 1** (đã kiểm `/proc/1/cmdline`). Bỏ hẳn bước `apt-get install gcc` (mọi package đều có wheel), nên build từ đầu chỉ **15 s** thay vì ~12 phút như image Part 2. |
| 2. Compose | `docker-compose.yml` | `agent` build từ Dockerfile, `REDIS_URL=redis://redis:6379/0`, `depends_on: redis: condition: service_healthy`, `env_file: .env` với `required: false`; `redis:7-alpine` có healthcheck, AOF + volume để state còn khi restart, `noeviction` để Redis đầy thì báo lỗi chứ không âm thầm xoá bộ đếm rate limit / chi phí. Cổng host đổi được bằng `HOST_PORT`. |
| 3. `.dockerignore` | `.dockerignore` | Loại `.env`, `.env.*` (giữ `.env.example`), `__pycache__/`, `*.pyc`, `venv/`, `.venv/`, `.git/`, `*.md`, `benchmark-observability/`, script chấm. Build context chỉ còn ~20 KB. |
| 4. `/health` | `app/main.py` | Luôn 200 khi process chạy, **không** gọi Redis (liveness không được phụ thuộc dependency). |
| 5. `/ready` | `app/main.py`, `app/redis_client.py` | 503 nếu đang tắt hoặc `redis.ping()` lỗi. Client tạo bằng `redis.from_url(...)` (không kết nối lúc import) với `socket_connect_timeout=1`, nên container khởi động được khi không có Redis và `/ready` trả 503 trong ~17 ms. |
| 6. API key | `app/auth.py` | `APIKeyHeader("X-API-Key")`, so sánh bằng `secrets.compare_digest`; thiếu / sai → **401** + `WWW-Authenticate`. Không bao giờ log key; log và khoá Redis dùng `key_id` = 16 ký tự đầu SHA-256 của key. |
| 7. Rate limit | `app/rate_limiter.py` | Sliding window log trong Redis sorted set `ratelimit:<key_id>`. Một **Lua script** làm `ZREMRANGEBYSCORE → ZCARD → ZADD → PEXPIRE` nguyên khối, nên 2 worker (hay nhiều instance) không cùng lọt qua slot cuối. Vượt → **429** + `Retry-After` (tính từ request cũ nhất trong window). |
| 8. Cost guard | `app/cost_guard.py` | Trước khi gọi LLM: đọc tổng chi phí ngày `cost:day:YYYY-MM-DD` (và tháng `cost:month:YYYY-MM` nếu có `MONTHLY_BUDGET_USD`), vượt → **402**. Sau khi gọi: `INCRBY` chi phí theo token (giá gpt-4o-mini) bằng số nguyên micro-USD, trong 1 transaction, có TTL. Key theo ngày (UTC) nên tự reset. |
| 9. Config | `app/config.py`, `.env.example` | Dataclass đọc env: `PORT`, `ENVIRONMENT`, `LOG_LEVEL`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD`. Có `load_dotenv(override=False)` (sửa lỗi `.env` không được nạp ở Part 1; env thật vẫn thắng). `validate()` chạy lúc startup: `ENVIRONMENT` khác `development` mà thiếu `AGENT_API_KEY` thì **không khởi động**. |
| 10. Log JSON | `app/logging_config.py` | `JsonFormatter` tự viết bằng `json.dumps`; các field `extra=` thành key JSON. Cấu hình log **trước** khi import module khác và xoá handler cũ (tránh lỗi basicConfig của Part 1). Middleware ghi 1 dòng `request` / request (method, path, status, ms, `request_id`), bỏ qua `/health` và `/ready` để không spam log. |
| 11. Graceful shutdown | `app/main.py`, `Dockerfile` | Dùng `lifespan` của FastAPI, không tự đăng ký handler SIGTERM (đã thấy ở Part 1 và 5 là handler tự viết bị uvicorn đè). uvicorn ngừng nhận kết nối, chờ request đang chạy, rồi lifespan đặt `ready=False` và đóng Redis. `/ask` là `def` (chạy trong threadpool) nên LLM chậm không chặn event loop: `/health` trả lời trong **2 ms** khi đang có `/ask` (Part 5 là 2.52 s). |
| 12. Deploy config | `railway.toml`, `render.yaml` | Railway: `builder = "DOCKERFILE"`, `healthcheckPath = "/health"`. Render: `type: web`, `runtime: docker`, `rootDir: 06-lab-complete`, `healthCheckPath: /health`, `AGENT_API_KEY` dùng `generateValue: true`, Redis là service `keyvalue` nối vào bằng `fromService`. Port lấy từ `PORT` do platform cấp. |

### Tự kiểm tra thêm ngoài script chấm

Chạy stack bằng compose (`HOST_PORT=8010 AGENT_API_KEY=... RATE_LIMIT_PER_MINUTE=3 docker compose -p k5-day14-final up -d --build`):

```text
GET  /health                         → 200 {"status":"ok","version":"1.0.0","environment":"staging",...}
GET  /ready                          → 200 {"ready":true}
POST /ask không có key               → 401 {"detail":"Invalid or missing API key. Include header: X-API-Key: <key>"}
POST /ask vượt limit 3/phút          → 429, retry-after: 35
                                       {"detail":{"error":"Rate limit exceeded","limit":3,"window_seconds":60,"retry_after_seconds":35}}
docker compose stop redis:
  GET  /health                       → 200
  GET  /ready                        → 503 {"ready":false,"reason":"redis unavailable"}   (0.017 s)
  POST /ask                          → 503 {"detail":"Rate limiter unavailable, try again later"}  (0.004 s)
docker compose start redis           → /ready 200 trở lại
id (trong container)                 → uid=10001(agent)
/proc/1/cmdline                      → /opt/venv/bin/python /opt/venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 2 ...
```

Một dòng log:

```json
{"ts": "2026-11-26T10:03:20.729+00:00", "lvl": "WARNING", "logger": "app.rate_limiter", "event": "rate_limited", "key_id": "22e91cd989843319", "limit": 3, "retry_after_s": 35}
```

**Các quyết định thiết kế:**

- **Redis chết thì `/ask` trả 503 (fail closed)**, không cho qua. Lý do: không đếm được rate limit / chi phí thì cho qua là tiêu tiền mù. Đổi lại, đây là một điểm phụ thuộc: Redis chết là agent ngừng phục vụ (nhưng `/health` vẫn 200 nên platform không restart vô ích, còn `/ready` 503 nên load balancer ngừng gửi traffic).
- **Budget tính chung toàn hệ thống** theo ngày (đúng câu "tổng chi phí vượt `DAILY_BUDGET_USD`"), không theo từng key. Đây là lý do script báo `402 ở request thứ 1`: các lần chạy trước trong cùng lần chấm đã tiêu quá budget 0.000001 USD.
- Check budget **trước** rồi mới cộng **sau** khi gọi LLM, nên khi nhiều request chạy song song, tổng có thể vượt budget một ít (tối đa bằng số request đang chạy). Muốn chặn tuyệt đối thì phải "giữ chỗ" chi phí ước tính trước khi gọi, như bản Lua ở Exercise 4.4.
- Số token của mock LLM là ước lượng (~4 ký tự / token), vì mock không trả `usage` như API thật.

## AI log

| Phần | Hỏi AI gì | Nhận được gì | Tự sửa / tự kiểm tra thế nào |
|---|---|---|---|
| Part 1 | Nhờ Claude Code đọc các Dockerfile và `docker-compose.yml`, build 2 image, chạy container và stack Compose, đo size | Lệnh build/run/compose, output curl thật, số đo `docker image inspect`, sơ đồ kiến trúc | Tự tính % chênh lệch từ số byte đo được; kiểm tra cache bằng cách sửa `app.py` trên bản copy và build lại (bước pip `CACHED`); thử `curl localhost:8000` để xác nhận agent không publish port; gửi 40 request song song để thấy 429 của Nginx |
| Part 2 | Nhờ Claude Code cài Railway CLI (Homebrew), tạo project + Redis + service `agent`, đặt biến môi trường, `railway up`, sinh domain; viết `DEPLOYMENT.md`, bảng so sánh `railway.toml`/`render.yaml` và tóm tắt pipeline Cloud Run | Project Railway chạy được, URL public, `DEPLOYMENT.md`, mục Part 2 | Tự `railway login` trên trình duyệt; tự chạy 4 lệnh CP6 trong terminal riêng và chụp `test.png`, `dashboard.png`, `running.png` trên Railway; kiểm 404 "Application not found" lúc đầu là do domain mới chưa định tuyến xong (log app vẫn `/health 200`); cắt ảnh để không lộ email; key giữ ngoài repo |
| Part 3 | Nhờ Claude Code đọc code auth / rate limiter / cost guard, chạy develop và production (cổng 8010 vì 8000 đang bận), viết `check_budget` bằng Redis và test | Output `curl -i` 401/403/200/429, bản implement dùng Lua script + micro-dollar, 6 test chạy với Redis thật | Tự chạy vòng lặp 20 request để thấy 429 ở request 11; đổi 1 ký tự của token để thấy 403; so sánh với lời giải mẫu trong `CODE_LAB.md` bằng test 200 request song song (mẫu vượt lên $11.75); đối chiếu `budget_remaining_usd` với `/me/usage` để tìm bug |
| Part 4| Nhờ Claude Code đọc code health check / shutdown / stateless, chạy develop (cổng 8010), chạy 2 instance local có và không có Redis, chạy stack `--scale agent=3`, tắt một instance giữa chừng | Output curl/log thật, bảng so sánh có/không Redis, phân bố round-robin, thời gian failover | Tự đo `/health` khi `/ask` đang chạy để thấy event loop bị chặn (2.52 s); đọc thứ tự log shutdown để thấy vòng chờ in-flight không chạy; `docker kill` một agent rồi đếm request lỗi và kiểm history trong Redis; đo thời gian failover của Nginx (22.8 s) và đọc log lỗi `Host is unreachable` |
| Part 5 | Nhờ Claude Code chạy load test 4 mức concurrency + 3 mức `MOCK_SLOW_RATE`, eval v1/v2, sửa `KNOWLEDGE_BASE`, viết job CI; bật stack observability, chạy Locust headless 1 vs 3 instance, làm thí nghiệm A–E, tìm trace chậm/lỗi, chụp Grafana/Jaeger/Prometheus, điền `BENCHMARK_REPORT.md`; nhờ thêm một subagent review toàn bộ bài | Các file JSON/CSV, 2 entry KB mới, `.github/workflows/quality-gate.yml`, số liệu và phân tích trong report, danh sách lỗi cần sửa từ review | Kiểm chéo số liệu bằng nguồn thứ hai: thấy RPS giảm ở c=100 nên đọc histogram phía server và CPU (agent vẫn nhanh, nghẽn ở tầng kết nối); phát hiện `docker compose run locust` âm thầm đưa agent về 2 replicas nên lần đo scale đầu sai, chạy lại với `--no-deps` và xác nhận `up` = 1/3; phát hiện `LLMCostBurnRateHigh` firing ngay với tải 30 user nên đo C ở 10 user; sửa `production/Dockerfile` (thiếu `PYTHONUSERBASE`, agent crash-loop); chạy thử job CI ở local (exit 0); review xác nhận mọi số trong report khớp JSON/CSV |
