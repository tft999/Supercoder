import { useState } from "react";
import { api, type Row } from "./deskApi";
import type { LabProps } from "./SpaceLab";

const types: Record<string, string> = {
  input: "输入",
  test: "测试",
  patch: "修改",
  tool_call: "调用工具",
  tool_result: "工具结果",
  error: "异常",
  feedback: "反馈",
};
export function LabContribution({ data, url, save }: LabProps) {
  const [draft, set] = useState<Row>(),
    [message, fail] = useState("");
  async function open(task: string) {
    set(undefined);
    fail("");
    try {
      set({ ...(await api(url + "/tasks/" + encodeURIComponent(task))), task });
    } catch (e: any) {
      fail(e.message);
    }
  }
  const items: Row[] = draft?.segments ?? [];
  function replace(i: number, ...parts: Row[]) {
    set({
      ...draft,
      segments: [...items.slice(0, i), ...parts, ...items.slice(i + 1)],
    });
  }
  return (
    <>
      <details className="panel" open={!data.tasks.length}>
        <summary>管理来源 · {data.grants.length} 项已授权</summary>
        <p>
          源项目负责人可授权本空间使用已开启学习的项目，最长 30
          天。每位成员自行选择任务。撤销来源会清除该来源的全部实验贡献。
        </p>
        {data.sources.map((r: Row) => (
          <div className="lab-line lab-item" key={r.id}>
            {r.name}
            <button
              onClick={() => {
                if (confirm("允许本空间的项目成员选择自己的冻结任务？"))
                  void save("sources", { project: r.id, enabled: true });
              }}
            >
              授权此空间
            </button>
          </div>
        ))}
        {data.grants.map((r: Row) => (
          <div className="lab-line lab-item" key={r.key}>
            {r.name} · {new Date(r.expires * 1000).toLocaleDateString()} 到期
            <button
              onClick={() => {
                if (confirm("撤销来源并清除相关贡献？"))
                  void save("sources", { project: r.key, enabled: false });
              }}
            >
              撤销来源
            </button>
          </div>
        ))}
        {!data.sources.length && !data.grants.length && (
          <small>暂无可管理的来源。请联系已开启任务学习的项目负责人。</small>
        )}
      </details>
      <section className="panel">
        <h3>我的冻结任务</h3>
        {!data.tasks.length && <p>暂无符合授权条件的已完成任务。</p>}
        {data.tasks.map((t: Row) => (
          <div className="lab-line lab-item" key={t.id}>
            {t.title}
            <button onClick={() => open(t.id)}>
              {data.mine.includes(t.id) ? "校正贡献" : "预览分段"}
            </button>
          </div>
        ))}
        {data.mine.map((task: string, i: number) => (
          <button key={task} onClick={() => save("withdraw", { task })}>
            撤回 ·{" "}
            {data.tasks.find((t: Row) => t.id === task)?.title ??
              "已失效贡献 " + (i + 1)}
          </button>
        ))}
        {message && <p role="alert">{message}</p>}
      </section>
      {draft && (
        <section className="panel">
          <h3>{draft.title} · 仅本人预览</h3>
          <div className="lab-nav">
            {draft.events.map((e: Row, i: number) => (
              <span className="lab-tag" key={i}>
                {i + 1} {types[e.kind]}
                {e.kind === "test" ? (e.code === 0 ? "通过" : "失败") : ""}
              </span>
            ))}
          </div>
          <p>
            按输入和技能切换建议分段。可调整起止编号、拆分或合并，删除不想贡献的部分。每次最多提交
            50 段。
          </p>
          <label>
            贡献范围
            <select
              value={draft.destination}
              onChange={(e) => set({ ...draft, destination: e.target.value })}
            >
              <option value="">空间公共</option>
              {data.projects
                .filter((p: Row) => data.destinations.includes(p.id))
                .map((p: Row) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
            </select>
          </label>
          {items.map((r, i) => (
            <div className="lab-inset" key={i}>
              <div className="lab-line">
                <strong>轨迹原子 {i + 1}</strong>
                <button
                  disabled={r.start >= r.end}
                  onClick={() =>
                    replace(
                      i,
                      { ...r, end: r.start },
                      { ...r, start: r.start + 1, topic: "", method: "" },
                    )
                  }
                >
                  拆分首项
                </button>
                {items[i + 1] && (
                  <button
                    onClick={() => {
                      const next = items[i + 1];
                      set({
                        ...draft,
                        segments: [
                          ...items.slice(0, i),
                          {
                            ...r,
                            end: next.end,
                            method: [r.method, next.method]
                              .filter(Boolean)
                              .join("；"),
                          },
                          ...items.slice(i + 2),
                        ],
                      });
                    }}
                  >
                    合并下一段
                  </button>
                )}
                <button onClick={() => replace(i)}>移除</button>
              </div>
              <div className="lab-grid">
                {["start", "end"].map((k, j) => (
                  <label key={k}>
                    {j ? "结束" : "起始"}编号
                    <input
                      type="number"
                      min="1"
                      max={draft.events.length}
                      value={r[k]}
                      onChange={(e) =>
                        replace(i, { ...r, [k]: Number(e.target.value) })
                      }
                    />
                  </label>
                ))}
              </div>
              <label>
                意图
                <input
                  maxLength={80}
                  value={r.topic}
                  placeholder="例如，刷新多节点缓存"
                  onChange={(e) => replace(i, { ...r, topic: e.target.value })}
                />
              </label>
              <label>
                方法
                <textarea
                  maxLength={800}
                  value={r.method}
                  placeholder="写下可复用的操作与验证方式"
                  onChange={(e) => replace(i, { ...r, method: e.target.value })}
                />
              </label>
              <label>
                适用条件
                <input
                  maxLength={200}
                  value={r.condition}
                  onChange={(e) =>
                    replace(i, { ...r, condition: e.target.value })
                  }
                />
              </label>
              {data.targets.length > 0 && (
                <label>
                  建议关联版本（仅作选题参考）
                  <select
                    value={r.target}
                    onChange={(e) =>
                      replace(i, { ...r, target: e.target.value })
                    }
                  >
                    <option value="">不关联</option>
                    {data.targets.map((t: Row) => (
                      <option value={t.key} key={t.key}>
                        {t.name} v{t.version}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          ))}
          <p>
            空间成员将看到你填写的文字、范围、关联版本和区间测试结论。请移除个人信息、路径和凭据。再次提交会覆盖本任务原贡献。
          </p>
          {data.model?.grant && (
            <div className="lab-inset">
              <label>
                <input
                  type="checkbox"
                  checked={!!draft.consent}
                  onChange={(e) => set({ ...draft, consent: e.target.checked })}
                />{" "}
                允许模型蒸馏本次贡献
              </label>
              <small>
                {data.model.provider.label}{" "}
                将收到意图、方法、条件和区间结果。空间成员可以生成和下载草稿。每次提交均需重新勾选。
              </small>
              {draft.previous_grant === data.model.grant && !draft.consent && (
                <p>此次提交将取消原模型授权，相关草稿会失效。</p>
              )}
            </div>
          )}
          <button
            className="primary"
            disabled={
              !items.length ||
              items.length > 50 ||
              items.some(
                (r) => r.topic.trim().length < 2 || r.method.trim().length < 2,
              )
            }
            onClick={() =>
              save("contribute", {
                task: draft.task,
                destination: draft.destination,
                snapshot: draft.snapshot,
                segments: items,
                model_grant: draft.consent ? data.model.grant : "",
              })
            }
          >
            确认并贡献
          </button>
          <button onClick={() => set(undefined)}>取消</button>
        </section>
      )}
    </>
  );
}
