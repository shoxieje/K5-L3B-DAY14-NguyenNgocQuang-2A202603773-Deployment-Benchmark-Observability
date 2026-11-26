# Benchmark & Observability Report — Day 14

**Họ tên:** Nguyễn Ngọc Quang (2A202603773, L3B)
**Ngày chạy:** 2026-11-26
**Môi trường:** MacBook Pro Apple M3 Pro (11 CPU, 18 GB RAM), macOS 27.2, Python 3.11.14, OrbStack (Docker)

Số liệu phần 2–3 lấy từ `reports/*.json`; phần 4–5 từ `benchmark-results/*.csv`, Prometheus API và ảnh trong `screenshots/` (các file ở gốc repo, chép từ `06-lab-complete/benchmark-observability/develop/reports/` và `production/benchmark-results/` theo SUBMISSION.md).

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < 500 ms | Request bình thường mất ~190–230 ms (p50/p90 ở mọi mức tải ≤ 50). 500 ms là ~2× mức đó: đủ chỗ cho jitter và retrieval, nhưng bắt được ngay khi request chậm bất thường vượt quá 5% (MOCK_SLOW_RATE=0.1 → p95 1700 ms, FAIL) hoặc khi quá tải (c=100 → p95 2739 ms, FAIL). Đặt theo p95 chứ không theo avg vì avg che tail latency (mục 2.2) |
| Error rate `/ask` | < 2 % | Mock có lỗi upstream nền 1% (`MOCK_ERROR_RATE=0.01`); đo được 0–1.33% ở mọi mức tải. Ngưỡng 2% chừa chỗ cho mức nền mà vẫn báo động khi lỗi tăng gấp đôi |
| Accuracy trên golden dataset | ≥ 85 % (CI) · 100 % (sau khi sửa KB) | Gate CI dùng 85% để không chặn PR vì 1–2 câu biên; kèm điều kiện **không regression** so với baseline đã commit nên câu đã đúng không được phép sai lại. Bản v2 sau sửa KB đạt 23/23 nên gate local dùng `--min-accuracy 1.0` |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 4.13 | 194.2 | 227.8 | 1704.9 | 1.00% | ✅ PASS |
| 10 | 36.35 | 192.1 | 223.2 | 1693.6 | 1.33% | ✅ PASS |
| 50 | 108.01 | 197.0 | 336.9 | 1692.2 | 0.00% | ✅ PASS |
| 100 | 65.21 | 313.2 | 2738.9 | 3241.9 | 1.00% | ❌ FAIL (p95) |

300 request mỗi mức, `MOCK_SLOW_RATE=0.03` mặc định. File: `reports/load_v2_c{1,10,50,100}.json`.

**Nhận xét:** RPS **gần tuyến tính từ 1 → 10** (4.1 → 36.4, ×8.8 khi concurrency ×10) vì mỗi request chủ yếu là chờ I/O (`asyncio.sleep` mô phỏng LLM + retrieval), event loop rảnh để phục vụ request khác; theo Little's law RPS ≈ concurrency / latency ≈ 10 / 0.25 s ≈ 40. **Từ 10 → 50 bắt đầu bão hoà** (×3 thay vì ×5): p95 tăng từ 223 lên 337 ms vì request bắt đầu phải xếp hàng. **Ở 100 thì RPS giảm** (108 → 65) và p95 nhảy lên 2.7 s. Chạy lại c=100 hai lần nữa ra 60.6 và 73.6 req/s nên đây không phải nhiễu.

Đã kiểm tra nút thắt nằm ở đâu: trong lần chạy lại, histogram phía server (`http_request_duration_seconds`, đo trong middleware) cho thấy 290/301 request `/ask` xong dưới 0.5 s (trung bình 242 ms), CPU của process agent chỉ 0.2–5%, và `netstat` không có `listen queue overflow`. Tức là logic agent vẫn nhanh; ~2 s thêm vào nằm **trước khi request vào tới handler**: thiết lập 100 kết nối và parse HTTP trên **một** event loop uvicorn (1 process), cộng với client `load_test.py` cũng là một process Python (lên ~70% một core khi bắn). Kết luận: một instance chỉ phục vụ tốt khoảng ≤ 50 request đồng thời; muốn hơn thì phải scale ngang (nhiều worker/instance sau load balancer, xem mục 5) chứ không tăng concurrency được nữa.

### 2.2 Tail latency

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 193.0 | 222.4 | 232.6 |
| 0.03 (mặc định) | 226.8 | 223.1 | 1694.3 |
| 0.1 | 350.1 | 1700.5 | 1717.1 |

`--requests 300 --concurrency 20`, khởi động lại v2 với từng giá trị. File: `reports/load_v2_slow_{0,0.03,0.1}.json`.

**Nhận xét:** **p99 nhạy nhất**: chỉ 3% request chậm (+1.5 s) đã đẩy p99 từ 233 lên 1694 ms (×7.3) trong khi **avg chỉ tăng 17%** (193 → 227 ms) và **p95 gần như không đổi** (222 → 223 ms, vì 3% < 5% nên p95 vẫn rơi vào nhóm request bình thường). Khi tỉ lệ chậm vượt 5% (0.1) thì p95 cũng nhảy lên 1700 ms và vi phạm SLO, còn avg vẫn chỉ 350 ms, vẫn "trông ổn" so với ngưỡng 500 ms.

SLO không nên đặt theo average vì average **pha loãng** tail: 1 user đợi 1.7 s bị trung bình hoá với 19 user đợi 0.2 s. Với SLO `avg < 500 ms` thì cả kịch bản 10% request chậm 1.7 s vẫn PASS, dù cứ 10 user lại có 1 người bị chậm gấp 8 lần. Percentile (p95/p99) nói trực tiếp "x% user chờ không quá bao lâu", đúng với trải nghiệm thật. Ngoài ra throughput cũng giảm theo (100 → 84 → 48 req/s) vì request chậm giữ chỗ concurrency lâu hơn.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | 100.0% (23/23) |
| Avg tokens / câu | 57.3 | 108.7 | 113.7 |
| Tổng cost (USD) | 0.000408 | 0.000756 | 0.000791 |
| Cost / câu đúng (USD) | 0.00040755 | 0.00003599 | 0.00003440 |
| Latency p50 / p95 (ms) | 170.7 / 195.1 | 188.9 / 218.2 | 202.4 / 1525.9 |
| Quality gate | ❌ FAIL (exit 1) | ✅ PASS (exit 0) | ✅ PASS (exit 0, `--min-accuracy 1.0`) |

File: `reports/eval_v1.json`, `reports/eval_v2.json` (baseline v1), `reports/eval_v2_fixed.json` (baseline v2). p95 1525.9 ms của bản sau sửa là do 1–2 request trúng `MOCK_SLOW_RATE=0.03` ngẫu nhiên trong 23 câu, không phải do thay đổi KB (2 entry mới chỉ là text, retrieval vẫn là keyword match).

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `scaling-03` "Kubernetes HPA scale dựa trên những chỉ số nào?" | `cpu`, `memory`, `custom metrics` | Thêm entry `(["hpa", "horizontal pod autoscaler", "autoscal"], ...)` vào `KNOWLEDGE_BASE` (`develop/utils/mock_llm.py`): HPA scale số pod theo CPU, memory hoặc custom metrics (RPS, độ dài hàng đợi) |
| `security-02` "JWT khác gì API key trong xác thực?" | `token`, `hết hạn`, `chữ ký` | Thêm entry `(["jwt"], ...)`: API key là chuỗi bí mật cố định, không tự hết hạn; JWT là token có chữ ký số, chứa thông tin user và thời điểm hết hạn |

Cả 2 câu trước đó **không khớp entry nào** (v2 trả câu generic "Tôi là AI agent..."), nên entry mới không tranh với entry cũ. Retrieval sắp theo số keyword khớp, hoà thì entry đứng trước thắng; 2 entry được thêm ở **cuối** danh sách để không đổi kết quả của 21 câu đã đúng. Eval lại với `--baseline reports/eval_v2.json`: 2 câu được cải thiện, **0 regression**.

**Quality gate trong CI (Exercise 7.3, bài 4):** chạy `run_eval.py --url http://localhost:8001 --baseline reports/eval_v2.json --out reports/eval_v1_vs_v2.json` (v1 so với v2) thì **exit code = 1**: accuracy 4.3% < 80% và 20 câu regression (danh sách trong `quality_gate.regressions` của file đó). Job CI: [`.github/workflows/quality-gate.yml`](.github/workflows/quality-gate.yml). Job này chạy trên mỗi PR đụng tới `develop/`: bật agent v2 với `MOCK_ERROR_RATE=0 MOCK_SLOW_RATE=0` (để eval không fail vì may rủi), chạy `run_eval.py --min-accuracy 0.85 --baseline reports/eval_v2_fixed.json`. Exit code 1 làm step fail, rồi job fail. Bật *Require status checks to pass* cho branch `main` thì PR không merge được. Đã chạy thử đúng các bước này ở local: 23/23, 0 regression, exit 0.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

- **Chất lượng:** v2 (RAG) tăng accuracy từ 4.3% lên 91.3% (100% sau khi bổ sung KB). v1 không có context nên chỉ trả lời đúng câu trùng với 3 câu trả lời cứng.
- **Chi phí:** v2 tốn gần **gấp đôi token mỗi câu** (108.7 so với 57.3) vì prompt kèm tài liệu, tổng cost ×1.85. Nhưng tính theo **cost / câu đúng** thì v2 rẻ hơn **~11 lần** ($0.000036 so với $0.000408), vì v1 trả tiền cho 22 câu trả lời vô dụng. Đây là lý do so sánh theo cost / câu đúng chứ không theo cost / câu.
- **Latency:** v2 chậm hơn ~18 ms ở p50 (189 so với 171 ms) và ~23 ms ở p95 (218 so với 195 ms), do thêm bước retrieval (~20 ms) và prompt dài hơn. Phần thêm này nhỏ so với SLO 500 ms.
- **Kết luận:** v2 đáng giá: tốn thêm ~85% cost và ~10% latency nhưng đổi lại câu trả lời dùng được. Cách sửa lỗi cũng rẻ: thêm tài liệu vào KB, không cần đổi model.

---

## 4. Observability stack (production)

### 4.1 Screenshot

Stack bật bằng `docker compose -p k5-day14-observability up -d --build`; tải nền là Locust headless 30 user chạy suốt các thí nghiệm A, B, D, E.

- [x] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals): [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png). Chụp lúc thí nghiệm A+B đang chạy: Error rate 22.09% và Latency p95 1.90 s đỏ, panel p50/p95/p99 thấy p95/p99 nhảy lên ~1.9 s còn p50 gần như không đổi.
- [x] Một trace chậm trong Jaeger: [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png). Trace `cd85a082…` 1.7 s, span `chat mock-llm-small` (1.7 s) chiếm gần trọn, `agent.retrieve_context` chỉ 25.5 ms (mục 4.3).
- [x] Một trace lỗi trong Jaeger: [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png). Trace `05a1ebb9…` 98.4 ms, `POST /ask` 503, span `agent.run` và `chat mock-llm-small` (69.0 ms) có dấu lỗi đỏ. Event `exception` của 2 span này (`utils.mock_llm.LLMError: Upstream LLM error: 503 Service Unavailable (mock)`, kèm stacktrace tới `utils/mock_llm.py` dòng 199) đọc từ Jaeger API, vì ảnh không mở rộng span.
- [x] Trang Alerts của Prometheus với 2 alert cùng **firing**: [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png). `AgentHighErrorRate` và `AgentHighLatencyP95` (A+B cùng lúc).

**Sửa 1 lỗi trong `production/Dockerfile` để stack chạy được:** container agent crash-loop với `ModuleNotFoundError: No module named 'uvicorn'`. Nguyên nhân: deps được cài `--user` rồi copy sang `/home/agent/.local`, nhưng user `agent` tạo bằng `useradd -d /app` nên HOME là `/app` và Python tìm user site ở `/app/.local`. Đã thêm `ENV PYTHONUSERBASE=/home/agent/.local`. Promtool test cho alert rules: `SUCCESS`.

### 4.1b Exercise 7.4 — đọc dashboard khi có tải

Đo trên stack mặc định (2 agent v2, `mock-llm-small`), Locust headless 30 user / ramp 5, query Prometheus sau ~2.5 phút, cửa sổ `[2m]`:

1. **p95 và avg:** avg = **240 ms**, p95 = **295 ms** (p50 = 181 ms, p99 = **1845 ms**). Avg và p95 gần nhau vì ~97% request có latency bình thường (~180–300 ms); nhưng p99 cao gấp ~7.7 lần avg. Đây là 3% request trúng `MOCK_SLOW_RATE=0.03` (+1.5 s). Khoảng cách avg với các percentile cao cho thấy **tail latency**: avg bị request nhanh kéo xuống nên không thấy được nhóm user bị chậm, vì vậy SLO đặt theo p95/p99.
2. **Requests/s theo instance:** 9.04 và 9.24 req/s, chia gần đều (lệch ~2%). Nginx dùng round-robin mặc định trên upstream `agent:8000 resolve`, trỏ tới IP của từng container. Khi scale 3 instance (mục 5) cũng chia đều: 2425 / 2396 / 2403 request. Trong `screenshots/grafana-dashboard.png` (15 phút cuối), panel này còn cho thấy lịch sử scale: lúc đầu chỉ có `192.168.156.4` (benchmark 1 instance), sau đó thêm `.8` và `.9` (benchmark 3 instance), rồi còn 2 đường khi về mặc định 2 replicas. Mỗi container mới tự xuất hiện vì Prometheus dùng `dns_sd_configs`, không phải sửa config.
3. **Input tokens/s > output tokens/s:** input 1342 so với output 712 tokens/s (~1.9×). Agent v2 làm RAG nên prompt gửi LLM = system prompt + **tài liệu retrieve được (context)** + câu hỏi, dài hơn hẳn câu trả lời ngắn. Ví dụ một request: 81 input so với 46 output tokens. Ở thí nghiệm E (v1, không có context), tổng tokens/s giảm một nửa (2085 → 1034).
4. **`curl http://localhost:8080/metrics`** trả **404 Not Found** (trang lỗi của nginx). `nginx.conf` có `location = /metrics { return 404; }`: metric lộ thông tin nội bộ (route, lưu lượng, version, model, chi phí) nên không public ra internet. Prometheus vẫn scrape được vì gọi thẳng `agent:8000/metrics` trong mạng Docker nội bộ, không đi qua nginx.

### 4.2 Thí nghiệm "phá hệ thống"

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (giá trị 18.5%) | pending sau ~15 s, **firing sau 75 s** | Error rate (Golden Signals) đỏ 22%; *Requests/s theo status code* thấy dải 503 |
| B | `MOCK_SLOW_RATE=0.3` (chồng lên A) | `AgentHighLatencyP95` (p95 = 1.90 s) | pending sau ~23 s, **firing sau 143 s** | *Latency p50/p95/p99*: p95, p99 ≈ 1.9–2.0 s, avg 0.60 s, p50 gần như không đổi; *LLM latency p95* cũng nhảy lên ~1.9 s, nên chậm ở LLM chứ không ở code |
| C | `LLM_MODEL=mock-llm-large` (10 user) | `LLMCostBurnRateHigh` ($6.26/giờ theo cửa sổ 5m) | pending sau ~55 s, **firing sau 174 s** | *Cost burn rate (USD/giờ)*: $0.76 → $10.78/giờ (cửa sổ 1m) ở 6.2 → 5.4 req/s, tức cost/request **×16.3**; p95 292 → 689 ms |
| D | `docker pause k5-day14-observability-agent-1` | `AgentInstanceDown` | pending sau ~11 s, **firing sau 41 s** | *Instances up* 2 → 1. Error rate của agent vẫn xanh (0.69%), trong khi nginx trả **29 lỗi 504** (`upstream timed out`) mà agent không bao giờ đếm |
| E | `AGENT_VERSION=v1` | **Không có** (sau 3 phút: alerts rỗng) | — | *Retrieval hit ratio* mất dữ liệu; *Tokens/s* giảm một nửa (2085 → 1034); bảng *Phiên bản đang chạy* đổi sang v1. RPS (18.8 → 18.7), error rate (1.86% → 1.75%) và p95 (292 → 198 ms, thậm chí *tốt hơn*) đều trông khoẻ |

Thời gian đo bằng script poll `GET /api/v1/alerts` của Prometheus mỗi 2 s, tính từ lúc `docker compose up -d` (hoặc `docker pause`) xong. Thời gian firing ≈ thời gian để `rate(...[1m])` vượt ngưỡng (vài chục giây) cộng `for` của rule (A: 1m, B: 2m, C: 2m, D: 30s). C lâu nhất vì rule dùng cửa sổ `[5m]` nên cần nhiều request đắt hơn mới kéo trung bình lên quá $2.

**Ghi chú về C:** với 30 user (~18.5 req/s) thì `LLMCostBurnRateHigh` **đã firing ngay cả khi chạy model small** (18.5 × ~$0.00004/request × 3600 ≈ $2.7/giờ > $2). Nên tôi giảm tải nền xuống 10 user (6.2 req/s, $0.76/giờ, alert inactive) để đo được chuyển trạng thái inactive → firing. Bài học: ngưỡng cost phải gắn với traffic dự kiến (hoặc alert theo **cost / request**), nếu không traffic tăng hợp lệ cũng bị báo động giả.

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

Đây là lỗi **chất lượng**: hạ tầng hoàn toàn khoẻ (thậm chí nhanh hơn vì bỏ retrieval), chỉ có câu trả lời là sai, nên metric hạ tầng không bắt được. Cách phát hiện:

1. **Chặn trước khi deploy:** quality gate eval trong CI (`.github/workflows/quality-gate.yml`). Ở phần 3, v1 so với baseline v2 có exit code 1 với 20 regression, nên bản này không lên được production.
2. **Online eval / canary:** định kỳ (vd mỗi 5 phút) chạy một phần golden dataset vào production thật, xuất `agent_eval_accuracy` thành metric và alert khi < 85%.
3. **Alert trên metric "proxy chất lượng" đã có sẵn:** retrieval hit ratio rớt (`agent_retrieval_total{result="hit"}` / tổng < 80% hoặc absent), tokens/request giảm đột ngột so với tuần trước, hoặc `agent_info{version}` khác version mong đợi sau deploy.
4. **Tín hiệu từ user:** tỉ lệ thumbs-down/feedback, tỉ lệ hỏi lại cùng câu.

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất bạn tìm được:

- `trace_id`: `cd85a082a601ea1d5a11a1ae50480192` (stack chạy với cấu hình thí nghiệm A+B: `MOCK_ERROR_RATE=0.2`, `MOCK_SLOW_RATE=0.3`, Locust 30 user)
- Tổng thời gian: 1746.7 ms (`POST /ask`)
- Span chiếm nhiều thời gian nhất: `chat mock-llm-small` (1710.3 ms, **97.9%**). `agent.retrieve_context` chỉ 25.5 ms (1.5%). Attributes: `gen_ai.request.model=mock-llm-small`, `gen_ai.usage.input_tokens=76`, `gen_ai.usage.output_tokens=39`. Kết luận: chậm do upstream LLM, không phải do code agent hay retrieval, nên tối ưu code không giúp gì; cần timeout + retry/hedging, hoặc cache/stream câu trả lời.
- Dòng log tương ứng (`docker compose -p k5-day14-observability logs agent | grep cd85a082a601ea1d5a11a1ae50480192`):

```json
{"ts": "2026-11-26T15:44:05.188100+00:00", "level": "INFO", "service": "observable-agent", "instance": "3440e8e61df5", "event": "llm_call", "trace_id": "cd85a082a601ea1d5a11a1ae50480192", "span_id": "666cb8651a41dcf7", "request_id": "93f26d5143be", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 76, "output_tokens": 39, "cost_usd": 3.5e-05, "llm_ms": 1677.5}
{"ts": "2026-11-26T15:44:05.188680+00:00", "level": "INFO", "service": "observable-agent", "instance": "3440e8e61df5", "event": "http_request", "trace_id": "cd85a082a601ea1d5a11a1ae50480192", "span_id": "666cb8651a41dcf7", "request_id": "93f26d5143be", "method": "POST", "route": "/ask", "status": 200, "ms": 1746.0}
```

Trace lỗi (cùng lần chạy): `05a1ebb9fd87f9a0cd0ac1b8ee00e6a9`, 98.4 ms, 503. Span `chat mock-llm-small` (69.0 ms) có `error.type=upstream_unavailable` và event `exception`:

```json
{"ts": "2026-11-26T15:44:19.573213+00:00", "level": "INFO", "service": "observable-agent", "instance": "3440e8e61df5", "event": "llm_error", "trace_id": "05a1ebb9fd87f9a0cd0ac1b8ee00e6a9", "span_id": "67f00bbe88f74af4", "request_id": "073fd7dbd0df", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
{"ts": "2026-11-26T15:44:19.573825+00:00", "level": "INFO", "service": "observable-agent", "instance": "3440e8e61df5", "event": "http_request", "trace_id": "05a1ebb9fd87f9a0cd0ac1b8ee00e6a9", "span_id": "67f00bbe88f74af4", "request_id": "073fd7dbd0df", "method": "POST", "route": "/ask", "status": 503, "ms": 97.4}
```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 59.83 | 200 | 230 | 1700 | 73 / 7146 (1.02%) |
| 3 | 59.82 | 200 | 230 | 1700 | 78 / 7140 (1.09%) |

Số của dòng `POST /ask` trong `production/benchmark-results/scale_{1,3}_stats.csv` (dòng Aggregated tính cả `/health`: 65.85 so với 66.25 req/s). Mỗi lần chạy đủ 120 s (kiểm tra bằng `*_stats_history.csv`).

**Lưu ý về cách chạy:** lệnh `docker compose run --rm locust ...` trong CHECKPOINTS sẽ khởi động lại dependency của `locust` (nginx → agent) và **đưa agent về `replicas: 2`** trong compose file. Lần chạy đầu tôi kiểm tra thấy "1 instance" thực ra có 2 agent, còn "3 instance" bị giảm về 2. Vì vậy số liệu trên chạy lại với **`docker compose run --rm --no-deps locust ...`** và đã xác nhận: `sum(up{job="agent"})` = 1 rồi 3 trước khi chạy, vẫn còn 1/3 agent sau khi chạy, và với 3 instance tải chia đều (2425 / 2396 / 2403 request trong 2 phút).

**Giải thích kết quả:** Scale từ 1 lên 3 instance **không cải thiện** RPS hay p95: p50/p95/p99 giống nhau trong độ làm tròn 10 ms của Locust, avg chỉ lệch 237.4 so với 235.1 ms. Nút thắt nằm ở hai chỗ, đều không phải số instance:

1. **Tải do Locust tạo ra là cố định (closed-loop):** 100 user, mỗi user đợi `between(0.5, 2)` s (trung bình 1.25 s) giữa các request, cộng ~0.24 s chờ response, nên tối đa ≈ 100 / 1.49 ≈ 67 req/s. Đo được 65.9 req/s tổng: đã chạm trần đó. 1 instance phục vụ hết tải này mà không xếp hàng, thêm instance thì không có thêm request nào để xử lý.
2. **Latency do LLM quyết định:** panel *LLM latency p95* ≈ 198 ms ≈ p50 của `/ask`, và p99 = 1700 ms chính là 3% request bị mock LLM làm chậm thêm 1.5 s. Đây là thời gian chờ upstream, không phụ thuộc instance nào xử lý. CPU mỗi agent khi chạy chỉ < 1% vì agent async chủ yếu `await` I/O.

Scale ngang chỉ giúp khi instance **bão hoà** (CPU, event loop hoặc số kết nối). Ở phần 2.1, một process đơn bắt đầu xấu đi khi quá ~50 request đồng thời. Muốn thấy hiệu quả scale phải tăng tải vượt mức đó (nhiều user hơn, `wait_time` ngắn hơn); còn muốn giảm p95/p99 thì phải xử lý ở LLM (timeout, retry/hedge request chậm, cache, model nhanh hơn), không phải thêm container.

---

## 6. Kết luận

- 3 điều bạn học được về benchmark & observability:
  1. **Average nói dối, percentile thì không.** 3% request chậm làm p99 tăng ×7.3 trong khi avg chỉ +17%. Ở mức 10% request chậm thì avg 350 ms vẫn "đạt" ngưỡng 500 ms, trong khi p95 đã 1.7 s. SLO phải đặt theo p95/p99.
  2. **Phải kiểm tra benchmark trước khi tin số liệu.** Lần chạy scale đầu tiên `docker compose run` âm thầm đổi số instance (1 → 2, 3 → 2); ở load test local, RPS giảm ở c=100 nhưng histogram phía server cho thấy agent vẫn nhanh. Luôn đối chiếu với một nguồn thứ hai (metric phía server, `up`, số request mỗi instance) và biết tải là open-loop hay closed-loop trước khi kết luận "scale không giúp gì".
  3. **Metric chỉ thấy những gì chính service đó thấy, và không thấy chất lượng.** 504 ở nginx (thí nghiệm D) không có trong error rate của agent; đổi sang v1 (thí nghiệm E) làm câu trả lời sai mà không alert nào kêu. Cần cả ba trụ cột (metric, trace có `trace_id` nối với log JSON) cộng với eval chất lượng trong CI và trên production.
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?
  - **Error rate ở tầng load balancer / synthetic check từ bên ngoài** (blackbox exporter gọi `/ask` mỗi 30 s) để bắt 502/504 và sự cố DNS/TLS mà agent không thấy.
  - **Online eval accuracy** và alert retrieval hit ratio < 80% hoặc `absent()`: bắt lỗi kiểu thí nghiệm E. Alert khi `agent_info{version}` khác version mong đợi.
  - **Cost theo request và theo ngân sách ngày** (`increase(llm_cost_usd_total[1d])` so với budget, giống cost guard ở Part 6) thay cho ngưỡng $/giờ cố định đang báo giả khi traffic tăng hợp lệ.
  - **Burn-rate alert nhiều cửa sổ** (5m + 1h) theo error budget thay vì ngưỡng cứng, để giảm báo giả mà vẫn bắt nhanh sự cố lớn.
  - **Saturation:** in-flight requests / event-loop lag mỗi instance, alert trước khi chạm ngưỡng ~50 request đồng thời đo ở phần 2.1; và `rate(llm_requests_total{status="timeout"})` riêng cho upstream LLM.
