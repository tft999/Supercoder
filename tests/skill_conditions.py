"""Offline condition vectors for Skill Wiki. All mutations target a disposable SQLite database."""

import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import knowledge_schema
import project_knowledge as pk
import skill_maintainer as agent


def fixture():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    # Partial rows deliberately allow inconsistent joins to exercise the read-side guard.
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("CREATE TABLE users(username TEXT, role TEXT)")
    knowledge_schema.migrate(db)
    db.executescript("""
        INSERT INTO market_skills VALUES ('X','模板替换','v1','A','live');
        INSERT INTO market_versions VALUES ('v1','X',1,'c',1,'now');
        INSERT INTO market_bindings VALUES ('c','A','v1','user','now');
        INSERT INTO wiki_skill_trials(candidate_id,snapshot) VALUES ('c','{"digest":"d"}');
        INSERT INTO share_members VALUES ('A','user','owner');
        INSERT INTO skill_learning VALUES ('A','user','consent',0);
    """)
    return db


def work(db, i, code=0):
    task, raw = f"t{i:02}", f"r{i:02}"
    db.execute(
        """INSERT INTO project_tasks(id,project_id,title,status,created_at)
        VALUES (?,'A','工作','done','now')""",
        (task,),
    )
    db.execute("INSERT INTO task_skill_pins VALUES (?,'c')", (task,))
    db.execute(
        """INSERT INTO raw_sources(id,project_id,task_id,source_type,content_path,content_digest,captured_at)
        VALUES (?,'A',?,'test_report','unused','hash','now')""",
        (raw, task),
    )
    db.execute(
        "INSERT INTO task_events VALUES (?,'run',1,'hash','test',?,?)",
        (task, code, raw),
    )
    db.execute(
        "INSERT INTO task_event_context VALUES (?,?)",
        (raw, json.dumps(dict(skill_id="c", skill_digest="d"))),
    )
    packet = dict(
        skill_feedback=[
            dict(candidate_id="c", digest="d", tests=[dict(raw_id=raw, exit_code=code)])
        ]
    )
    db.execute(
        "INSERT INTO task_consolidations VALUES (?,'pending',?,'now')",
        (task, json.dumps(packet)),
    )


class Conditions(unittest.TestCase):
    def setUp(self):
        self.db = fixture()
        self.addCleanup(self.db.close)
        work(self.db, 1)
        self.db.commit()

    def counts(self):
        return tuple(
            self.db.execute("SELECT count(*) FROM " + view).fetchone()[0]
            for view in ("skill_records", "skill_inputs")
        ) + (len(agent.batch(self.db)),)

    def test_vectors(self):
        # Expected triple = visible Raw records / authorized checks / next batch.
        self.assertEqual(self.counts(), (1, 1, 1))
        invalid = {
            "未完成": "UPDATE project_tasks SET status='open'",
            "独立验证": "UPDATE project_tasks SET task_kind='validation'",
            "留出任务": "UPDATE project_tasks SET task_kind='holdout'",
            "排除归档": "UPDATE task_consolidations SET status='excluded'",
            "无任务固定版本": "DELETE FROM task_skill_pins",
            "无项目绑定": "DELETE FROM market_bindings",
            "其他项目绑定": "UPDATE market_bindings SET project_id='B'",
            "原件跨项目": "UPDATE raw_sources SET project_id='B'",
            "原件跨任务": "UPDATE raw_sources SET task_id='other'",
            "事件跨任务": "UPDATE task_events SET task_id='other'",
            "非测试事件": "UPDATE task_events SET kind='input'",
            "退出码不同": "UPDATE task_events SET exit_code=1",
            "只绑定未使用": "DELETE FROM task_event_context",
            "其他技能": "UPDATE task_event_context SET context=json_set(context,'$.skill_id','other')",
            "摘要不符": "UPDATE task_event_context SET context=json_set(context,'$.skill_digest','other')",
            "失去反馈": "UPDATE task_consolidations SET packet='{}'",
            "额外文档不能冒充检查": "UPDATE skill_evidence SET category='案例'",
        }
        for path in ("candidate_id", "digest", "tests[0].raw_id", "tests[0].exit_code"):
            invalid[path] = (
                f"UPDATE task_consolidations SET packet=json_set(packet,'$.skill_feedback[0].{path}','wrong')"
            )
        unauthorized = {
            "无授权": "DELETE FROM skill_learning",
            "负责人降级": "UPDATE share_members SET role='reviewer'",
            "授权人变更": "UPDATE skill_learning SET actor='other'",
            "未发布": "UPDATE market_skills SET state='paused'",
            "历史截止点": "UPDATE skill_learning SET after_task=1",
            "授权前任务": "UPDATE skill_learning SET after_task=2",
        }
        blocked = {
            "待审核": "INSERT INTO skill_notes(id,skill_id,version_id,topic,base_revision,body,evidence,author,created_at) VALUES ('n','X','v1','"
            + agent.TOPIC
            + "',0,'body','[]','user','now')",
            "已处理": "INSERT INTO skill_agent_items VALUES ('r01','consent','n',1,0,'')",
            "重试时间未到": "INSERT INTO skill_agent_items VALUES ('r01','consent',NULL,1,101,'')",
        }
        allowed = {
            "恰好到期": "INSERT INTO skill_agent_items VALUES ('r01','consent',NULL,1,100,'')",
            "到期后": "INSERT INTO skill_agent_items VALUES ('r01','consent',NULL,1,99,'')",
            "历史兼容": "UPDATE task_events SET run_id='c'; DELETE FROM task_event_context",
        }
        with patch.object(agent.time, "time", return_value=100):
            for cases, expected in [
                (invalid, (0, 0, 0)),
                (unauthorized, (1, 0, 0)),
                (blocked, (1, 1, 0)),
                (allowed, (1, 1, 1)),
            ]:
                for name, sql in cases.items():
                    with self.subTest(case=name):
                        self.db.execute("SAVEPOINT variant")
                        try:
                            for statement in sql.split(";"):
                                self.db.execute(statement)
                            self.assertEqual(self.counts(), expected)
                        finally:
                            self.db.execute("ROLLBACK TO variant")
                            self.db.execute("RELEASE variant")
        print(
            "SQL vectors including baseline:",
            1 + sum(map(len, (invalid, unauthorized, blocked, allowed))),
        )

    def test_batch_limit(self):
        for i in range(2, 14):
            work(self.db, i, code=1)
            self.assertEqual(self.counts(), (i, i, min(i, 12)))
        ids = [r["id"] for r in agent.batch(self.db)]
        self.assertEqual(len(set(ids)), 12)
        self.db.executemany(
            "INSERT INTO skill_agent_items VALUES (?,'consent','note',0,0,'')",
            [(i,) for i in ids],
        )
        self.assertEqual([r["id"] for r in agent.batch(self.db)], ["r13"])

    def test_render(self):
        sources = {
            "R1": dict(version=1, passed=True),
            "R2": dict(version=1, passed=False),
        }

        def entry(*refs, text="证据结论"):
            return dict(text=text, refs=refs)

        base = dict(
            lessons=[entry("R1")],
            counterexamples=[entry("R2")],
            boundaries=[],
            changes=[],
        )
        self.assertIn("R2", agent.render(json.dumps(base), sources))
        for change in [
            dict(lessons=[entry("R2")]),
            dict(counterexamples=[entry("R1")]),
            dict(lessons=[]),
            dict(changes=[entry("R3")]),
            dict(changes=[entry()]),
            dict(boundaries="wrong"),
            dict(changes=[entry("R1", text=" ")]),
            dict(changes=[entry("R1", text="https://example.org")]),
            dict(changes=[entry("R1", text="a@example.org")]),
            dict(changes=[entry("R1", text="伪造 R2")]),
            dict(changes=[entry("R1", text="字" * 6001)]),
        ]:
            with (
                self.subTest(field=next(iter(change))),
                self.assertRaises(
                    pk.KnowledgeError if "@" in str(change) else ValueError
                ),
            ):
                agent.render(json.dumps(base | change), sources)


if __name__ == "__main__":
    unittest.main()
