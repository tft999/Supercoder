import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { apply } from "./team-project/guard.mjs";

const dir = fs.mkdtempSync(path.join(os.tmpdir(), "team-test-"));
process.env.DSH_HOME = dir;
const hooks = {},
  calls = [],
  tools = {};
const stub = {
  async execute({ workspace, session, data }) {
    assert.match(workspace, /^[a-f0-9]{64}$/);
    assert.match(session, /^[a-f0-9]{64}$/);
    const a = JSON.parse(data);
    calls.push(a);
    const state =
      {
        begin: "working",
        resume: "working",
        pause: "paused",
        deliver: "delivered",
      }[a.action] || "ready";
    return {
      content: [
        {
          type: "text",
          text: JSON.stringify({
            state,
            task_id: "task_abc",
            scope: "scope",
            project_id: "proj_ab",
            account: "test",
            role: "owner",
            skills: [],
            learning: true,
          }),
        },
      ],
    };
  },
};
apply({
  on: (k, f) => {
    hooks[k] = f;
  },
  tools: { register: (x) => (tools[x.name] = x), get: () => stub },
});
function agent(id, text) {
  return {
    session: {
      id,
      header: { cwd: dir },
      surface: { nodes: [1] },
      eventAt: () => ({
        type: "user/message",
        data: { source: { kind: "user" }, content: [{ type: "text", text }] },
      }),
    },
  };
}
async function work(agent, action, extra = {}) {
  return JSON.parse(
    await tools.team_work.execute({ action, ...extra }, { agent }),
  );
}
try {
  const first = agent("s1", "先看看，等我下一步");
  await work(first, "open");
  await work(first, "begin", { title: "核对" });
  hooks["tools/result"](
    { agent: first, name: "pwsh", arguments: { command: "private" } },
    { isError: false, value: { exitCode: 0 } },
  );
  assert.equal(
    (await work(first, "deliver", { summary: "暂存" })).state,
    "paused",
  );
  const second = agent("s2", "继续");
  await work(second, "resume", { task_id: "task_abc" });
  hooks["tools/result"]({ agent: second, name: "read" }, { isError: false });
  hooks["session/event"](second.session, { type: "turn/end" });
  assert.equal(calls.at(-1).action, "pause");
  const third = agent("s3", "继续并交付");
  await work(third, "resume", { task_id: "task_abc" });
  const record = fs.readdirSync(path.join(dir, "team-progress"));
  assert.equal(record.length, 1);
  const saved = fs.readFileSync(
    path.join(dir, "team-progress", record[0]),
    "utf8",
  );
  assert.ok(!saved.includes("private") && !saved.includes("暂存"));
  assert.equal(
    (await work(third, "deliver", { summary: "核对完成" })).state,
    "delivered",
  );
  assert.deepEqual(calls.at(-1).counts, { shell: 1, read: 1 });
  assert.equal(fs.readdirSync(path.join(dir, "team-progress")).length, 0);
  console.log("PASS workspace checkpoint, pause, resume and delivery");
} finally {
  fs.rmSync(dir, { recursive: true, force: true });
}
