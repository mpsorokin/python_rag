"""Local HTTP fixture for the production image. Hold both requests open across SIGTERM."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Provider(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        if self.path == "/v1/embeddings":
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            if "pending" in body["input"][0]:
                time.sleep(15)
            data = [{"index": i, "embedding": [0.1] * 1024} for i in range(len(body["input"]))]
            response = {"model": body["model"], "data": data, "usage": {"total_tokens": 10}}
            self.wfile.write(json.dumps(response).encode())
            return

        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for content, finish in [("Tokens expire", None), (" after 15 minutes [1].", "stop")]:
            chunk = {
                "id": "test",
                "created": 1,
                "model": body["model"],
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": finish}],
                "usage": {"prompt_tokens": 200, "completion_tokens": 10, "total_tokens": 210},
            }
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
            self.wfile.flush()
            if not finish:
                time.sleep(5)
        self.wfile.write(b"data: [DONE]\n\n")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Provider).serve_forever()  # noqa: S104
