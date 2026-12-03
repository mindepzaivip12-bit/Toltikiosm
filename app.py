import json
import os
import queue
import random
import threading
import time
from flask import Flask, render_template, request, Response, jsonify

from tikview_core import Session, extract_aweme_id, fetch_info, play_once

app = Flask(__name__)

# job_id -> queue (SSE) + stats
JOBS = {}
JOBS_LOCK = threading.Lock()


def load_proxies_from_env():
    """Đọc proxy từ env PROXIES (mỗi con cách nhau dấu phẩy hoặc xuống dòng)."""
    raw = os.environ.get("PROXIES", "").strip()
    if not raw:
        return [None]
    items = [x.strip() for x in raw.replace("\n", ",").split(",") if x.strip()]
    out = []
    for line in items:
        if "://" in line:
            out.append(line)
        elif "@" in line:
            out.append(f"http://{line}")
        else:
            out.append(f"http://{line}")
    return out or [None]


def worker_thread(job_id, aweme_id, target, threads, delay_min, delay_max,
                  timeout, proxies, ss):
    st_ok, st_fail = [0], [0]
    lock = threading.Lock()
    stop = threading.Event()
    errors = {}

    def emit(event, data):
        try:
            ss.put({"event": event, "data": data})
        except Exception:
            pass

    def run_one(idx):
        sess = Session(proxy=proxies[idx % len(proxies)], timeout=timeout)
        counter = 0
        while not stop.is_set():
            with lock:
                if st_ok[0] + st_fail[0] >= target:
                    stop.set()
                    return
            ok, err = play_once(sess, aweme_id)
            with lock:
                if ok:
                    st_ok[0] += 1
                else:
                    st_fail[0] += 1
                    errors[err or "unknown"] = errors.get(err or "unknown", 0) + 1
                cur_ok, cur_fail = st_ok[0], st_fail[0]
                done_total = cur_ok + cur_fail

            # realtime push mỗi request
            emit("tick", {
                "ok": cur_ok, "fail": cur_fail, "total": done_total,
                "target": target,
                "pct": round(min(100.0, done_total / target * 100), 1),
            })

            # dừng nếu 40 request đầu đều lỗi
            if cur_ok == 0 and cur_fail >= 40:
                emit("log", {"msg": "40 request đầu đều lỗi → IP/proxy bị chặn"})
                stop.set()
                return

            counter += 1
            if counter % 40 == 0:
                sess.refresh()
            time.sleep(random.uniform(delay_min, delay_max))

    ts = []
    for i in range(threads):
        t = threading.Thread(target=run_one, args=(i,), daemon=True)
        t.start()
        ts.append(t)
    for t in ts:
        t.join()

    # verify view sau khi chạy
    emit("log", {"msg": "Đang đọc lại view sau khi chạy..."})
    time.sleep(3)
    after = fetch_info(Session(proxy=proxies[0], timeout=timeout), aweme_id)
    final_views = after.get("views") if "error" not in after else None
    emit("done", {
        "ok": st_ok[0], "fail": st_fail[0],
        "errors": dict(sorted(errors.items(), key=lambda x: -x[1])[:5]),
        "views_after": final_views,
    })
    time.sleep(1)
    emit("close", {})


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/check", methods=["POST"])
def api_check():
    data = request.get_json(force=True, silent=True) or {}
    link = (data.get("link") or "").strip()
    if not link:
        return jsonify({"error": "Chưa nhập link"}), 400
    try:
        aweme_id, kind, full = extract_aweme_id(link, 15)
    except Exception as e:
        return jsonify({"error": str(e)}), 400
    proxies = load_proxies_from_env()
    probe = Session(proxy=proxies[0], timeout=15)
    info = fetch_info(probe, aweme_id, full)
    if "error" in info:
        return jsonify({"error": f"Không đọc được info: {info['error']}",
                        "aweme_id": aweme_id, "kind": kind})
    return jsonify({
        "aweme_id": aweme_id, "kind": kind, "url": full,
        "author": info.get("author"), "desc": info.get("desc"),
        "views": info.get("views"), "likes": info.get("likes"),
        "comments": info.get("comments"), "images": info.get("images", 0),
    })


@app.route("/api/start", methods=["POST"])
def api_start():
    data = request.get_json(force=True, silent=True) or {}
    link = (data.get("link") or "").strip()
    target = int(data.get("views") or 1000)
    threads = int(data.get("threads") or 15)
    delay_min = float(data.get("delay_min") or 0.3)
    delay_max = float(data.get("delay_max") or 1.5)
    timeout = int(data.get("timeout") or 15)
    if not link:
        return jsonify({"error": "Chưa nhập link"}), 400
    if target <= 0 or threads <= 0:
        return jsonify({"error": "Số view / luồng không hợp lệ"}), 400

    try:
        aweme_id, kind, full = extract_aweme_id(link, timeout)
    except Exception as e:
        return jsonify({"error": str(e)}), 400

    job_id = f"{int(time.time())}-{random.randint(1000, 9999)}"
    ss = queue.Queue()
    with JOBS_LOCK:
        JOBS[job_id] = {"q": ss, "aweme_id": aweme_id, "kind": kind, "url": full}
    proxies = load_proxies_from_env()
    t = threading.Thread(
        target=worker_thread,
        args=(job_id, aweme_id, target, threads, delay_min, delay_max,
              timeout, proxies, ss),
        daemon=True,
    )
    t.start()
    return jsonify({"job_id": job_id, "aweme_id": aweme_id, "kind": kind})


@app.route("/api/stream/<job_id>")
def api_stream(job_id):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
    if not job:
        return jsonify({"error": "job không tồn tại"}), 404

    def gen():
        q = job["q"]
        while True:
            try:
                msg = q.get(timeout=30)
            except queue.Empty:
                yield "event: ping\ndata: {}\n\n"
                continue
            ev = msg["event"]
            payload = json.dumps(msg["data"], ensure_ascii=False)
            yield f"event: {ev}\ndata: {payload}\n\n"
            if ev == "close":
                break

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/healthz")
def healthz():
    return "ok", 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
