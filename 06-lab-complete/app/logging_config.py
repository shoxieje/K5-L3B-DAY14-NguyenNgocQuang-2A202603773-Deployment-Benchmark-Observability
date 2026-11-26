"""
Structured logging (tiêu chí 10): mỗi dòng log của app là đúng 1 JSON object.

Dùng:  logger.info("request", extra={"path": "/ask", "status": 200, "ms": 12.3})
→ {"ts": "...", "lvl": "INFO", "logger": "app.main", "event": "request", "path": "/ask", "status": 200, "ms": 12.3}
"""
import json
import logging
import sys
from datetime import datetime, timezone

# Thuộc tính có sẵn của LogRecord — không đưa vào JSON như field "extra"
_RESERVED = set(vars(logging.LogRecord("", 0, "", 0, "", (), None))) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "lvl": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _RESERVED and not key.startswith("_"):
                entry[key] = value
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        # default=str: giá trị lạ (datetime, Exception...) không làm hỏng dòng log
        return json.dumps(entry, ensure_ascii=False, default=str)


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    # force: thay mọi handler cũ (tránh lỗi ở Part 1 — basicConfig() bị gọi trước nên format JSON không ăn)
    for h in list(root.handlers):
        root.removeHandler(h)
    root.addHandler(handler)
    root.setLevel(level)
