"""An AI service on this computer for the tests. It speaks the formats of Anthropic and of OpenAI, so the real packages are used,
and it answers from the data it gets, the way a model would. `calls` keeps every request."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

KEY = "sk-test-0123456789"


def answer(schema, data):
    """A sensible answer to each of the four questions. `data` is the JSON text of the question."""
    has = schema["properties"]
    if "function" in has:
        return dict(function="A shaft runs in two bearings.", roles=[dict(part=p, role="Carries load") for p in has["roles"]["items"]["properties"]["part"]["enum"][:3]],
                    general=dict(value="m", reason="Usual for machined parts", confidence="high"),
                    **({"joints": [dict(joint=j, hole="H7", shaft="g6", reason="Slides") for j in has["joints"]["items"]["properties"]["joint"]["enum"]]} if "joints" in has else {}),
                    questions=[dict(topic="function", question="Which load acts on it?", why="It decides the fits")])
    if "verdict" in has:
        empty = dict(verdict="good", reason="", front="", up="", views=[], section=dict(choice="automatic", view="front", at=0), datums=[], details=[], add_dims=[], skip_dims=[])
        if data["sheet"]["part"]["id"] == "P002" and not data["already_tried"]:          # one part gets another view
            return empty | dict(verdict="change", reason="A back view shows the far side", views=["right", "top", "back"])
        return empty
    if "tolerances" in has:
        out = []
        for f in data["sheet"]["features"]:
            if f["kind"] in ("hole", "shaft") and "fits" in f:
                out.append(dict(feature=f["id"], type="size", symbol="", value="H7" if f["kind"] == "hole" else "k6", datums=[], reason="It locates the part", confidence="high"))
            if f["kind"] == "hole" and "screw" in f and data["sheet"]["sheet"]["datums"]:
                out.append(dict(feature=f["id"], type="geometric", symbol="position", value="0.2", datums=data["sheet"]["sheet"]["datums"][:1], reason="The screws must go in", confidence="medium"))
        faces = [f["id"] for f in data["sheet"]["features"] if f["kind"] == "face"]
        out += [dict(feature=i, type="roughness", symbol="", value="Ra 3.2", datums=[], reason="Seat", confidence="low") for i in faces[:1]]
        return dict(tolerances=out, questions=[dict(topic="material", question="Which material?", why="It is not in the CAD file")])
    ids = has["remove"]["items"]["properties"]["id"]["enum"]
    rough = [s["id"] for s in data["suggestions"] if s["choice"].startswith("Ra") and not s.get("settled")]
    assert ids == [s["id"] for s in data["suggestions"] if not s.get("settled")]
    return dict(remove=[dict(id=rough[0], reason="Not needed")] if rough else [], change=[dict(id=rough[1], value="1.6", reason="Finer")] if len(rough) > 1 else [],
                summary=f"{len(ids)} suggestions were read together.", questions=[dict(topic="function", question="Which load acts on it?", why="It decides the fits")])


class Fake(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.calls, self.answer, self.fault = [], answer, None        # fault(path, body) -> (status, message) or None
        threading.Thread(target=self.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server_port}"


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, code, body, kind="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def refuse(self, code, message):
        kind = {401: "authentication_error", 404: "not_found_error", 429: "rate_limit_error"}.get(code, "invalid_request_error")
        self.reply(code, {"type": "error", "error": {"type": kind, "message": message}})

    def allowed(self):
        if KEY in (self.headers.get("x-api-key"), (self.headers.get("authorization") or "").removeprefix("Bearer ")):
            return True
        self.refuse(401, "invalid x-api-key " + str(self.headers.get("x-api-key") or self.headers.get("authorization")))

    def do_GET(self):
        if self.allowed():
            ids = ["model-b", "models/model-a"]
            self.reply(200, {"object": "list", "data": [{"id": i, "object": "model", "type": "model", "display_name": i, "created_at": "2026-01-01T00:00:00Z", "created": 1, "owned_by": "x"} for i in ids],
                             "has_more": False, "first_id": ids[0], "last_id": ids[-1]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.calls.append((self.path, body))
        if not self.allowed():
            return
        bad = self.server.fault and self.server.fault(self.path, body)
        if bad:
            return self.refuse(*bad)
        claude = self.path.split("?")[0].endswith("/messages")
        content = body["messages"][-1]["content"]
        text = content if isinstance(content, str) else next(c["text"] for c in content if c["type"] == "text")
        given = body.get("output_config", {}).get("format") if claude else (body.get("response_format") or {}).get("json_schema")
        schema = given["schema"] if given else json.loads(re.search(r"and nothing else:\n(.*)", text)[1])
        out = self.server.answer(schema, json.JSONDecoder().raw_decode(text)[0] if text.startswith("{") else {})
        out = out if isinstance(out, str) else json.dumps(out)
        if not claude:
            return self.reply(200, {"id": "x", "object": "chat.completion", "created": 1, "model": body["model"], "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 110},
                                    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": out}}]})
        events = [{"type": "message_start", "message": {"id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": [], "stop_reason": None,
                                                        "stop_sequence": None, "usage": {"input_tokens": 100, "output_tokens": 1}}},
                  {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
                  {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": out}}, {"type": "content_block_stop", "index": 0},
                  {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 10}}, {"type": "message_stop"}]
        self.reply(200, "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode(), "text/event-stream")


if __name__ == "__main__":                               # by hand: python tests/fake_ai.py, then use the address with --provider other
    import time
    print(Fake().url, flush=True)
    while True:
        time.sleep(1)
