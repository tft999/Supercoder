"""Fifth round acceptance. Network calls go only to a loopback HTTP fixture."""

import json
import os
import sqlite3
from contextlib import contextmanager, closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from space_lab_flow import setup, seed

GOOD = dict(
    name="cache-refresh",
    description="多节点缓存过期时检查并刷新",
    prerequisites=["已确认缓存策略"],
    steps=[dict(text="核对失效时间", refs=["E1"])],
    limits=[],
    fallback="异常时停止并回滚",
    checks=["输入过期缓存并检查刷新后的时间戳"],
)


@contextmanager
def provider():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            calls.append(
                (
                    self.path,
                    json.loads(self.rfile.read(int(self.headers["Content-Length"]))),
                )
            )
            response = json.dumps(
                dict(
                    choices=[
                        dict(
                            finish_reason="stop", message=dict(content=json.dumps(GOOD))
                        )
                    ]
                )
            )
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(response.encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as http:
        thread = Thread(target=http.serve_forever, daemon=True)
        thread.start()
        try:
            with patch.dict(
                os.environ,
                LLM_PROVIDER="deepseek",
                DEEPSEEK_MODEL="lab-test",
                DEEPSEEK_API_KEY="offline-only",
                DEEPSEEK_BASE_URL=f"http://127.0.0.1:{http.server_port}",
                NO_PROXY="127.0.0.1",
            ):
                yield calls
        finally:
            http.shutdown()
            thread.join()


@patch.dict(os.environ, LLM_PROVIDER="none")
def check(folder):
    _, _, call, url = setup(folder)
    import db
    import llm
    import space_lab
    import team_skills
    import lab_drafts
    from fastapi import HTTPException

    pid, tasks = seed()
    team = url.split("/")[2]
    lab = Path(db.DB_PATH).with_suffix(".evolution.sqlite")
    with closing(sqlite3.connect(lab)) as c, c:
        c.executescript(space_lab.SCHEMA)
        c.execute("INSERT INTO settings VALUES(?,7,1,0,'[]')", (team,))

    def get():
        return call("lead", url)

    def write(action, status=200, user="lead", **body):
        return call(
            user, url + "/" + action, dict(body, revision=get()["revision"]), status
        )

    assert get()["revision"] == 7 and not get()["model"]["provider"]
    write("sources", project=pid, enabled=True)

    def contribute(i, grant=""):
        user = "lead" if not i else "dev"
        preview = call(user, url + "/tasks/" + tasks[i])
        write(
            "contribute",
            user=user,
            task=tasks[i],
            snapshot=preview["snapshot"],
            model_grant=grant,
            segments=[
                dict(
                    start=1,
                    end=4,
                    topic="缓存刷新",
                    method="核对失效时间" if not i else "仅限团队内部",
                    condition="多节点",
                )
            ],
        )

    contribute(1)
    with closing(sqlite3.connect(lab)) as c, c:
        c.execute(
            "UPDATE contributions SET segments=json_remove(segments,'$.model_grant','$.submission')"
        )
    with provider() as calls:
        model = get()["model"]["provider"]
        write("model", 403, user="dev", provider=model["key"])
        write("model", provider=model["key"])
        grant = get()["model"]["grant"]
        assert get()["groups"][0]["eligible"] == 0
        contribute(0, grant)
        group = get()["groups"][0]
        assert group["eligible"] == 1 and group["count"] == 2
        key = group["key"]

        def preview():
            return call("lead", url + "/draft/preview", dict(key=key))

        def request(p, status=200):
            return call(
                "lead",
                url + "/draft/generate",
                dict(
                    key=key,
                    **{k: p[k] for k in ("revision", "fingerprint", "previous")},
                ),
                status,
            )

        def read():
            return call("dev", url + "/draft/read", dict(key=key))

        for action in ("read", "preview"):
            call("reader", url + "/draft/" + action, dict(key=key), 403)
        p = preview()
        assert len(p["items"]) == 1 and not calls
        request(dict(p, fingerprint="stale"), 409)
        assert not calls
        before = Path(db.DB_PATH).read_bytes()
        draft = request(p)
        assert draft["content"] == read()["content"]
        assert team_skills.parse(draft["content"])[0] == GOOD["name"]
        assert Path(db.DB_PATH).read_bytes() == before
        path, body = calls[0]
        assert (
            path == "/chat/completions"
            and body["model"] == "lab-test"
            and body["response_format"]["type"] == "json_object"
        )
        assert json.loads(body["messages"][1]["content"]) == p["items"]
        for private in (
            "仅限团队内部",
            "私有任务",
            pid,
            *tasks,
            team,
            grant,
            "offline-only",
            *p["refs"],
        ):
            assert private not in str(body)
        request(p, 409)
        print(
            "PASS previous schema, private default, HTTP adapter, minimal input, formal parser and read-only platform"
        )
        p = preview()
        for bad in [
            "not JSON",
            json.dumps(dict(GOOD, steps=[dict(text="无效证据", refs=["E2"])])),
            json.dumps(dict(GOOD, fallback="token=invalid")),
        ]:
            with patch.object(llm.DeepSeekLLM, "chat", return_value=bad):
                request(p, 502)
            assert read()["id"] == draft["id"]
        with patch.object(
            llm.DeepSeekLLM,
            "chat",
            side_effect=llm.LLMError("private provider details"),
        ):
            assert "private" not in str(request(p, 502))
        with patch.dict(os.environ, DEEPSEEK_MODEL="changed"):
            assert not get()["model"]["grant"]
            request(p, 409)
        mixed = p["items"] + [dict(id="E2", result="failed")]
        try:
            lab_drafts.render(json.dumps(GOOD), mixed)
        except HTTPException as error:
            assert error.status_code == 502
        else:
            raise AssertionError("lost counterexample")
        assert "失败" in lab_drafts.render(
            json.dumps(dict(GOOD, limits=[dict(text="不要在断网时使用", refs=["E2"])])),
            mixed,
        )
        write("draft/delete", 403, user="dev", id=draft["id"], key=key)
        write("draft/delete", id=draft["id"], key=key)
        call("dev", url + "/draft/read", dict(key=key), 404)
        request(preview())

        def revoke(*args, **kwargs):
            write("withdraw", task=tasks[0])
            return json.dumps(GOOD)

        with patch.object(llm.DeepSeekLLM, "chat", side_effect=revoke):
            request(preview(), 409)
        with closing(sqlite3.connect(lab)) as c:
            assert not c.execute("SELECT 1 FROM lab_drafts").fetchone()
        contribute(0, grant)
        request(preview())
        write("model", provider="")
        write("model", provider=model["key"])
        assert get()["groups"][0]["eligible"] == 0 and not get()["groups"][0]["draft"]
        with patch.dict(
            os.environ,
            LLM_PROVIDER="siliconflow",
            LLM_MODEL="fixture-model",
            SILICONFLOW_API_KEY="offline-only",
            LLM_BASE_URL=os.environ["DEEPSEEK_BASE_URL"] + "/v1",
        ):
            write("model", provider="")
            write("model", provider=get()["model"]["provider"]["key"])
            new = get()["model"]["grant"]
            assert new and new != grant
            contribute(1, new)
            assert get()["groups"][0]["eligible"] == 1
            report = preview()
            assert report["items"][0]["method"] == "仅限团队内部"
            request(report)
            assert (
                calls[-1][0] == "/v1/chat/completions"
                and calls[-1][1]["model"] == "fixture-model"
            )
            assert "response_format" not in calls[-1][1]
            assert "siliconflow" in read()["model"]
            contribute(1)
            assert not get()["groups"][0]["draft"]
            call("lead", url + "/draft/preview", dict(key=key), 409)
            contribute(2, new)
            failedkey = get()["groups"][0]["key"]
            call("dev", url + "/draft/preview", dict(key=failedkey), 422)
            assert get()["groups"][0]["failed"] == 1
            contribute(0, new)
            # No provider call for direct requests from a viewer.
            view = call("dev", url + "/draft/preview", dict(key=failedkey))
            count = len(calls)
            write(
                "draft/generate",
                403,
                user="reader",
                key=failedkey,
                previous="",
                fingerprint=view["fingerprint"],
            )
            assert len(calls) == count
            write("withdraw", user="dev", task=tasks[2])
            request(preview())
            with patch("lab_evidence.time", return_value=4000000000):
                assert not call("reader", url)["groups"]
            with closing(sqlite3.connect(lab)) as c:
                assert not c.execute("SELECT 1 FROM lab_drafts").fetchone()
            print("PASS expiration from viewer summary clears dependent draft")
        print(
            "PASS SiliconFlow transport, explicit renewal, opt-out, failure-only evidence and viewer isolation"
        )
        print(
            "PASS malformed output, failures, counterexamples, revocation during inference, clear and renew"
        )


if __name__ == "__main__":
    with TemporaryDirectory() as folder:
        check(Path(folder))
