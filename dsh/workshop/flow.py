"""HTTP exercise coordinator. The caller authors both the explanation and the policy."""
import json
import logging
from copy import deepcopy
import threading
from pathlib import Path

import project_knowledge as pk
import task_digest
import task_trace
import wiki_skill
import wiki_skill_loop
import http_bench as bench

TITLE = "HTTP 客户端 · 请求策略"
NAMES = ["01 · 监控探针","02 · 新闻正文","03 · 归档续传","04 · 新任务盲验"]
BRIEFS = [
    "monitor 探针要把服务端第一次响应的状态原样交给告警系统。只允许一次请求。",
    "article 读取新闻正文。请求入口首次暂时不可用时允许再试一次。遇到永久错误立刻停止。保留探针契约。",
    "download 下载归档。磁盘已有文件前缀，必须拼成完整文件且不得重复下载已有字节。空文件也须可用。保留已有契约。",
    "用当前生效版本处理三种未参与提案与验证的输入。禁止改策略、写 Wiki 或重试调参。"
]
LOCK = threading.Lock()

class Session:
    def __init__(self, root):
        self.path = Path(root)/"session.json"
        if not self.path.exists():
            self.new()
        else:
            self.state = json.loads(self.path.read_text("utf8"))

        self.worker = None
        if self.state["current"].get("preparing"):
            self._start_worker()

    def save(self, **items):
        self.state.update(items)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state,ensure_ascii=False,indent=2),"utf8")
        tmp.replace(self.path)

    def new(self):
        project = pk.create_project("HTTP 客户端实训 · "+pk._new_id("run")[-6:],
                                    "demo",protected=True)["project"]
        self.state = {}
        self.save(project=project["id"], name=project["name"], stage=0, history=[], current={})

    def status(self, web=False):
        s = self.state
        i,pid,c = s["stage"],s["project"],s["current"]
        out = dict(project=s["name"],project_id=pid)
        # Keep execution prompts free of past trajectories. The read-only dashboard
        # can present history, while proposers get it only after task completion.
        if web or i==4:
            out["completed"] = s["history"]
        if i==4:
            return dict(out,phase="finished",message="已完成，留出结果已冻结。")
        phase = "ready"
        if c.get("tests"):
            phase = "propose" if c.get("applied") else "maintain"
            if c.get("preview"):
                phase = "confirm_"+c["preview"]["kind"]
            if not web and not c.get("preparing"):
                out["maintenance_only"] = self.context()
        if c.get("preparing"):
            phase = "preparing"
        return dict(out,stage=i+1,task=NAMES[i],requirement=BRIEFS[i],phase=phase,
                    format=bench.POLICY_HELP if phase=="propose" else None,current=c)

    def context(self):
        s=self.state
        pid=s["project"]
        ctx=dict(training=[dict(task=r["title"],observed=r.get("prior"),corrected=r.get("work"))
                           for r in s["history"]])
        if s.get("page"):
            page=pk.get_wiki_page(s["page"])
            if page["revision"]!=s["revision"] or page["access"]!="team" or page["status"] not in ("draft","reviewed"):
                raise pk.Conflict("实训来源发生外部变更，请核对 Wiki。")
            ctx.update(page_id=page["id"],revision=page["revision"],wiki=page["body"],
                       source_refs=page["source_refs"])
        if s["current"].get("applied"):
            ctx["index"]=pk.wiki_index_text(pid)[:3500]
            ctx["impact"]=wiki_skill.impact_text(pid)[-5000:]
        return ctx

    def run(self):
        s = self.state
        i,pid,c = s["stage"],s["project"],s["current"]
        if i==4 or c.get("tests"):
            return self.status()
        if "id" not in c:
            task = pk.create_task(pid,NAMES[i],BRIEFS[i],owner="demo",knowledge_mode="skills",
                                  task_kind="holdout" if i==3 else "work")
            self.save(current=dict(id=task["id"]))
            c = s["current"]
        pin = next((p for p in wiki_skill.active_skills(pid,c["id"]) if p["title"]==TITLE), None)
        if i and not pin:
            raise pk.Conflict("任务没有固定可用版本。检查来源修订及上轮验证。")
        body = pin["body"] if pin else ""
        key = pin["candidate_id"] if pin else "default"
        tests = {}
        work = list(bench.WORK.items())
        selected = bench.HOLDOUT.items()
        if i<3:
            # Re-run earlier work examples with the frozen skill. Keep positive
            # traces alongside the current failure, never sample validation logs.
            selected = work[:i+1]
        for n,(case,spec) in enumerate(selected):
            code, detail = bench.execute(body,spec)
            raw = task_trace.append(pid,c["id"],"demo",key,n,"test",
                case+"\n"+json.dumps(detail),exit_code=code,tool=pk._digest(body))
            tests[case] = dict(detail,raw_id=raw["raw_id"])
        c.update(tests=tests,skill_id=key,policy=json.loads(body or "{}"))
        if i==3:
            ok = all(r["passed"] for r in tests.values())
            pk.complete_task(c["id"],"success" if ok else "failure","独立复用，未修改策略")
            self.save(stage=4,history=s["history"]+[dict(c,title=NAMES[i])],current={})
        else:
            ok = all(r["passed"] for r in tests.values())
            pk.complete_task(c["id"],"success" if ok else "failure","执行冻结策略，保留实际请求与回归记录")
            self.save()
        return self.status()

    def maintain(self, note):
        s=self.state
        i,pid,c=s["stage"],s["project"],s["current"]
        if i>=3 or not c.get("tests") or c.get("applied") or c.get("preview"):
            raise pk.Conflict("当前阶段不能整理 Wiki，请先查看 status。")
        note=task_trace.redact(note.strip())
        if len(note)<12 or len(note)>1500 or "[[" in note:
            raise pk.KnowledgeError("请写 12～1500 字的经验，含现象、原因、适用条件及验证方法。")
        self.context()
        refs=[r["id"] for r in task_trace.get(pid,c["id"])["raw"]]
        text="## "+NAMES[i]+"\n"+note
        op=(dict(op="update",page_id=s["page"],base_revision=s["revision"],
                 edits=[dict(action="append",text=text)]) if s.get("page") else
            dict(op="create",title="HTTP 请求如何兼顾状态、正文和下载？",body=text))
        preview=task_digest.preview(pid,c["id"],"demo",dict(op,reason=note[:500],source_refs=refs))
        c["preview"]=dict(kind="wiki",id=preview["id"],diff=preview["diff"],note=note,refs=refs)
        self.save()
        return self.status()

    def preview(self,rules,note):
        s=self.state
        i,pid,c=s["stage"],s["project"],s["current"]
        if i>=3 or not c.get("applied") or c.get("preview"):
            raise pk.Conflict("先确认 Wiki 修订，再提交一项技能补丁。")
        ctx=self.context()
        case,spec=list(bench.WORK.items())[i]
        role=spec[0]
        if set(rules)!={role}:
            raise pk.KnowledgeError(f"本轮只提交 {role} 对象，平台保留其他角色。")
        merged={**c["policy"],**rules}
        body=json.dumps(merged,ensure_ascii=False,sort_keys=True,indent=2)
        try:
            bench.policy(body)
        except ValueError as exc:
            raise pk.KnowledgeError(str(exc)) from exc
        rc,work=bench.execute(body,spec)
        if rc:
            return dict(phase="retry",observed=work,message="工作样例未通过，请根据实际请求修订补丁。")
        c["preview"]=dict(kind="skill",id=pk._new_id("skill"),policy=merged,patch=rules,
            note=task_trace.redact(note.strip()) or c["applied"]["note"],
            work=work,revision=ctx["revision"],refs=c["applied"]["refs"],
            validation_count=len(bench.VALIDATION))
        self.save()
        return self.status()

    def decide(self,preview_id,approve):
        s=self.state
        i,pid,c=s["stage"],s["project"],s["current"]
        p=c.get("preview")
        if not p or not preview_id or p["id"]!=preview_id:
            raise pk.Conflict("预览已失效。请核对 status 和当前预览编号。")
        tid=c["id"]
        if p["kind"]=="wiki":
            applied=next((r["result"] for r in task_digest.history(pid,tid)
                          if r["id"]==p["id"] and r["status"]=="applied"),None)
            if applied and not approve:
                raise pk.Conflict("Wiki 已写入，请核对已确认修订。")
            decision=applied or task_digest.decide(pid,tid,p["id"],"demo",approve)
            if approve:
                c["applied"]=dict(note=p["note"],refs=p["refs"])
                s.update(page=decision["page_id"],revision=decision["revision"])
            c.pop("suggestion", None)
            c.pop("preview")
            self.save()
            return self.status()
        if not approve:
            if c.get("candidate"):
                raise pk.Conflict("候选已冻结，请核对验证状态。")
            c.pop("preview")
            self.save()
            return self.status()
        if p["revision"]!=self.context()["revision"]:
            raise pk.Conflict("Wiki 在技能预览后发生变化。")
        if not c.get("candidate"):
            body=json.dumps(p["policy"],ensure_ascii=False,sort_keys=True,indent=2)
            active=next((x for x in wiki_skill.active_skills(pid) if x["title"]==TITLE),None)
            if (active["candidate_id"] if active else "default")!=c["skill_id"]:
                raise pk.Conflict("已生效版本变更，不能使用原预览。")
            candidate=pk.create_candidate(pid,page_ids=[s["page"]],title=TITLE,
                target_resource_type="skill",proposed_by="demo",abstract=p["note"],evidence_refs=p["refs"],
                skill_body=body,validation_cases=list(bench.VALIDATION))
            c["candidate"]=candidate["id"]
            self.save()
        cid=c["candidate"]
        report=pk.get_candidate(cid)["trial"]["report"]
        if not report:
            report=wiki_skill_loop.validate(pid,cid,"demo",evaluator=bench.evaluate)["report"]
        if pk.get_candidate(cid)["status"] == "reviewing":
            pk.review_candidate(cid,"accept" if report["eligible"] else "reject","demo",
                                "HTTP 实训按已确认的固定用例判定",report["task_id"])
        c.pop("candidate")
        c.pop("preview")
        if report["improved"] or report.get("revalidated"):
            case=list(bench.WORK)[i]
            summary=dict(title=NAMES[i],task_id=tid,revision=s["revision"],skill_id=cid,
                before=report["before"],after=report["after"],total=len(report["cases"]),
                validation_task=report["task_id"],prior={case:c["tests"][case]},work=p["work"])
            self.save(stage=i+1,current={},history=s["history"]+[summary])
        else:
            c["rejection"]=dict(policy=p["policy"],report=report,skill_id=cid,
                                retained=c["skill_id"])
            self.save()
        return dict(report=report,skill_id=cid,revision=s["revision"],next=self.status())

    def _start_worker(self):
        current = self.state["current"]
        if self.worker and self.worker.is_alive():
            return
        self.worker = threading.Thread(target=self._prepare, args=(current["id"],), daemon=True)
        self.worker.start()

    def _prepare(self, tid):
        try:
            with LOCK:
                stage = self.state["stage"]
                current = deepcopy(self.state["current"])
            case, spec = list(bench.WORK.items())[stage]
            observed = current["tests"][case]
            patch, check = suggest_patch(current["policy"], observed, spec)
            original = request_summary(observed)
            corrected = request_summary(check)
            note = (f"{BRIEFS[stage]} 原策略实测{original}。"
                    f"本轮仅调整 {observed['role']} 的{describe_patch(patch)}，"
                    f"工作样例复测{corrected}，符合本轮要求。适用范围限本轮角色与已测情形。")
            with LOCK:
                active = self.state["current"]
                if active.get("id") != tid or not active.get("preparing"):
                    return
                if not active.get("preview"):
                    self.maintain(note)
                active["suggestion"] = dict(patch=patch, work=check, summary=describe_patch(patch),
                                            validation_count=len(bench.VALIDATION))
                active.pop("preparing")
                self.save()
        except Exception:
            logging.exception("Workshop preparation failed for %s", tid)
            with LOCK:
                active = self.state["current"]
                if active.get("id") == tid:
                    active.pop("preparing", None)
                    active["prepare_error"] = "自动整理未完成，执行证据已保存。可以重试或在 Harness 手动整理。"
                    self.save()

    def _work(self):
        if self.state["stage"] == 4:
            return self.status()
        if not self.state["current"].get("tests"):
            self.run()
        current = self.state["current"]
        if not current or current.get("preparing") or current.get("applied") or current.get("preview"):
            return self.status(web=True)
        current.pop("prepare_error", None)
        current["preparing"] = True
        self.save()
        self._start_worker()
        return self.status(web=True)

    def _review(self, preview_id):
        current = self.state["current"]
        suggestion = current.get("suggestion")
        preview = current.get("preview")
        if not suggestion or not preview or preview["kind"] != "wiki" or preview["id"] != preview_id:
            raise pk.Conflict("审核内容已变化，请查看最新结果。")
        self.decide(preview_id, True)
        draft = self.preview(suggestion["patch"], preview["note"])
        if draft["phase"] == "retry":
            return draft
        return self.decide(draft["current"]["preview"]["id"], True)

    def action(self, action, rules, note, preview_id):
        with LOCK:
            return deepcopy(self._action(action, rules, note, preview_id))

    def _action(self, action, rules, note, preview_id):
        current = self.state["current"]
        if action in ("status", "dashboard"):
            return self.status(web=action == "dashboard")
        if action == "work":
            if preview_id and preview_id != current.get("id"):
                raise pk.Conflict("任务已切换，请查看当前进度。")
            result = self._work()
            if result["phase"] != "finished":
                result.pop("completed", None)
            return result
        if current.get("preparing"):
            raise pk.Conflict("已保存任务结果，后台正在整理本轮证据。")
        if action == "review":
            return self._review(preview_id)
        if action == "run":
            return self.run()
        if action == "maintain":
            return self.maintain(note)
        if action == "preview":
            return self.preview(rules, note)
        if action in ("approve", "reject"):
            return self.decide(preview_id, action == "approve")
        if action == "new" and preview_id == self.state["project"]:
            self.new()
            return self.status()
        raise pk.KnowledgeError("操作无效。另开实训须指定当前项目 ID，旧记录将保留。")


def request_summary(result):
    codes = " → ".join(str(r["status"]) for r in result["requests"])
    return f"{codes}，接收 {result['received']} 字节"


def describe_patch(patch):
    options = next(iter(patch.values()))
    if "retry" in options:
        return f"重试规则（遇到 {options['retry'][0]} 再请求一次）"
    if "resume" in options:
        return "下载规则（从已有字节处续传）"
    return "跳转规则（只取首个响应）"


def suggest_patch(policy, observed, spec):
    """Try evidence-backed changes against the work input only."""
    requests = observed["requests"]
    options = []
    if len(requests) > 1:
        options.append(dict(follow=False))
    if observed["local_bytes"]:
        options.append(dict(resume=True))
    for code in dict.fromkeys(r["status"] for r in requests):
        if 500 <= code < 600 or code == 429:
            options.append(dict(retry=[code]))
    for option in options:
        patch = {observed["role"]: option}
        rc, check = bench.execute(json.dumps({**policy, **patch}), spec)
        if not rc:
            return patch, check
    raise pk.KnowledgeError("现有证据不足以提出通过工作样例的单项修订。")
