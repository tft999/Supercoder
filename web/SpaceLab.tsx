import { useEffect, useState } from "react";
import { api, type Row } from "./deskApi";
import "./spaceLab.css";
import { ModelSettings } from "./LabDraft";
import { LabQuality } from "./LabQuality";
import { LabPool } from "./LabPool";
import { LabContribution } from "./LabContribution";

export type LabProps = {
  data: Row;
  url: string;
  save: (action: string, body: Row) => Promise<boolean>;
};

function Settings({ data, save, url }: LabProps) {
  const [atoms, setAtoms] = useState<boolean>(data.atoms),
    [quality, setQuality] = useState<boolean>(data.quality),
    [dest, setDest] = useState<string[]>(data.destinations);
  const changed =
    data.atoms !== atoms ||
    data.quality !== quality ||
    dest.join() !== data.destinations.join();
  return (
    <section className="panel">
      <h2>空间学习设置</h2>
      <p>
        两个实验可单独开启。关闭轨迹蒸馏将清空本空间实验授权和贡献，正式任务和技能保持原样。
      </p>
      <label>
        <input
          type="checkbox"
          checked={atoms}
          onChange={(e) => setAtoms(e.target.checked)}
        />{" "}
        团队轨迹蒸馏
      </label>
      <small>
        成员自愿提交已复核的方法。仅使用冻结任务，不读取本机聊天记录。
      </small>
      {atoms && (
        <div className="lab-inset">
          <strong>允许贡献到</strong>
          <p>本空间公共范围始终可选。取消项目勾选会移除该项目的实验贡献。</p>
          {data.projects.map((p: Row) => (
            <label key={p.id}>
              <input
                type="checkbox"
                checked={dest.includes(p.id)}
                onChange={(e) =>
                  setDest(
                    e.target.checked
                      ? [...dest, p.id]
                      : dest.filter((x) => x !== p.id),
                  )
                }
              />{" "}
              {p.name}
            </label>
          ))}
        </div>
      )}
      <label>
        <input
          type="checkbox"
          checked={quality}
          onChange={(e) => setQuality(e.target.checked)}
        />{" "}
        技能持续演化
      </label>
      <small>汇总版本证据，生成改进建议。不会自动修改、启用或发布技能。</small>
      <button
        className="solid"
        disabled={!changed}
        onClick={() => {
          if (
            data.atoms &&
            (!atoms ||
              data.destinations.some((id: string) => !dest.includes(id))) &&
            !confirm("确认移除停用范围内的实验贡献？此操作无法撤销。")
          )
            return;
          save("settings", { atoms, quality, destinations: dest });
        }}
      >
        保存学习设置
      </button>
      {atoms &&
        (changed ? (
          <p>保存学习设置后可管理模型蒸馏。</p>
        ) : (
          <ModelSettings {...{ data, save, url }} />
        ))}
    </section>
  );
}
export default function SpaceLab({ team }: { team: string }) {
  const url = "/spaces/" + encodeURIComponent(team) + "/evolution";
  const [data, set] = useState<Row>(),
    [error, fail] = useState(""),
    [busy, wait] = useState(false),
    [tab, select] = useState("概览"),
    [notice, notify] = useState("");
  useEffect(() => {
    let live = true;
    api(url)
      .then((x) => {
        if (live) set(x);
      })
      .catch((e) => {
        if (live) fail(e.message);
      });
    return () => {
      live = false;
    };
  }, [url]);
  async function save(action: string, body: Row) {
    if (busy || !data) return false;
    wait(true);
    fail("");
    notify("");
    try {
      const result = await api(url + "/" + action, {
        ...body,
        revision: data.revision,
      });
      const next = await api(url);
      if (action === "draft/generate") next.generated = result;
      set(next);
      notify(
        action === "draft/generate"
          ? "已生成实验草稿，尚未发布"
          : "空间实验已更新",
      );
      return true;
    } catch (e: any) {
      fail(e.message);
      if ([403, 404, 409].includes(e.status)) set(undefined);
      return false;
    } finally {
      wait(false);
    }
  }
  const alert = error && (
    <div role="alert">
      {error}
      <button onClick={() => location.reload()}>刷新实验</button>
    </div>
  );
  if (!data) return alert || <p role="status">读取空间实验…</p>;
  const lead = data.role === "lead";
  const contributor = data.atoms && data.role !== "viewer";
  const tabs = [
    "概览",
    ...(data.atoms ? ["团队贡献池"] : []),
    ...(contributor ? ["我的贡献"] : []),
    ...(data.quality ? ["质量档案"] : []),
    ...(lead ? ["学习设置"] : []),
  ];
  const props = { data, url, save };
  return (
    <div className="space-lab">
      <div className="lab-head">
        <div>
          <small>共享空间 · 实验功能</small>
          <h2>智能演化</h2>
        </div>
        <strong>
          {data.atoms
            ? data.quality
              ? "联合演化"
              : "轨迹蒸馏"
            : data.quality
              ? "质量演化"
              : "未开启"}
        </strong>
      </div>
      <div className="lab-nav">
        {tabs.map((t) => (
          <button
            key={t}
            aria-pressed={tab === t}
            onClick={() => {
              select(t);
              notify("");
            }}
          >
            {t}
          </button>
        ))}
      </div>
      {alert}
      {notice && <p role="status">{notice}</p>}
      <fieldset disabled={busy} key={data.revision}>
        {tab === "概览" && (
          <>
            <div className="lab-grid">
              {[
                [
                  "团队轨迹蒸馏",
                  data.atoms,
                  "从不同任务中归纳共同方法，保留适用条件和反例。",
                ],
                [
                  "技能持续演化",
                  data.quality,
                  "按版本核对反馈与测试证据，区分修复、派生和新建。",
                ],
              ].map(([name, on, desc]) => (
                <section className="panel" key={name}>
                  <small>{on ? "已开启" : "未开启"}</small>
                  <h3>{name}</h3>
                  <p>{desc}</p>
                </section>
              ))}
            </div>
            {!data.atoms && !data.quality && (
              <p>
                {lead
                  ? "在学习设置中选择要试用的功能。"
                  : "空间负责人尚未开启实验。"}
              </p>
            )}
          </>
        )}
        {tab === "质量档案" && data.quality && (
          <LabQuality profiles={data.profiles} />
        )}
        {tab === "团队贡献池" && data.atoms && <LabPool {...props} />}
        {tab === "我的贡献" && contributor && <LabContribution {...props} />}
        {tab === "学习设置" && lead && <Settings {...props} />}
      </fieldset>
    </div>
  );
}
