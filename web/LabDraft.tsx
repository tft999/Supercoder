import { useState } from "react";
import { api, type Row } from "./deskApi";
import type { LabProps } from "./SpaceLab";

export function ModelSettings({ data, save }: LabProps) {
  const m = data.model;
  if (!m) return null;
  return (
    <div className="lab-inset">
      <div className="lab-line">
        <strong>大模型蒸馏</strong>
        <span className="lab-tag">
          {m.grant ? "已开启" : m.configured ? "模型配置已变化" : "未开启"}
        </span>
      </div>
      <p>
        {m.provider?.label ??
          "未配置模型。请在服务端配置 DeepSeek 或 SiliconFlow 并重启服务。本地摘要仍可使用。"}
      </p>
      <p>
        仅发送贡献者另行同意的内容。成员可生成和下载实验草稿。请求可能产生模型费用。
      </p>
      {m.configured ? (
        <button
          onClick={() => {
            if (
              confirm(
                "关闭后清空本空间实验草稿，重新开启需要贡献者再次授权。确认关闭？",
              )
            )
              void save("model", { provider: "" });
          }}
        >
          关闭模型蒸馏
        </button>
      ) : (
        <button
          disabled={!m.provider}
          onClick={() => {
            if (confirm("确认允许本空间成员使用此模型蒸馏已授权的贡献？"))
              void save("model", { provider: m.provider.key });
          }}
        >
          开启模型蒸馏
        </button>
      )}
    </div>
  );
}

const results: Record<string, string> = {
  passed: "通过",
  failed: "失败",
  recovered: "恢复",
  unverified: "未核验",
};
export function LabDraft({
  data,
  url,
  save,
  group: g,
}: LabProps & { group: Row }) {
  const [preview, show] = useState<Row>(),
    [draft, open] = useState<Row | undefined>(
      data.generated?.id === g.draft?.id ? data.generated : undefined,
    ),
    [error, fail] = useState(""),
    [busy, wait] = useState("");
  if (!data.model?.grant && !g.draft) return null;
  async function run(action: string) {
    wait(action);
    fail("");
    try {
      if (action === "generate") {
        if (!preview) return;
        if (
          preview.previous &&
          !confirm("生成成功后将替换本主题当前草稿，是否继续？")
        )
          return;
        await save("draft/generate", {
          key: g.key,
          previous: preview.previous,
          fingerprint: preview.fingerprint,
        });
      } else if (action === "delete") {
        if (confirm("删除本主题的实验草稿？贡献和正式技能保持原样。"))
          await save("draft/delete", { key: g.key, id: g.draft.id });
      } else {
        const value = await api(
          url + "/draft/" + (action === "preview" ? "preview" : "read"),
          { key: g.key },
        );
        if (action === "preview") {
          if (value.revision !== data.revision)
            throw new Error("空间贡献已更新，请刷新后重试");
          show(value);
          open(undefined);
        } else {
          if (value.id !== g.draft.id) throw new Error("草稿已更新，请刷新");
          open(value);
          show(undefined);
          if (action === "download") {
            const link = document.createElement("a");
            link.href = URL.createObjectURL(
              new Blob([value.content], {
                type: "text/markdown;charset=utf-8",
              }),
            );
            link.download = "SKILL.md";
            link.click();
            setTimeout(() => URL.revokeObjectURL(link.href), 1000);
          }
        }
      }
    } catch (e: any) {
      fail(e.message);
      open(undefined);
      show(undefined);
    } finally {
      wait("");
    }
  }
  return (
    <div className="lab-inset">
      <div className="lab-line">
        <strong>模型蒸馏 · Skill 草稿</strong>
        <span className="lab-tag">
          {g.eligible} / {g.count} 个原子获授权
        </span>
      </div>
      {data.model?.grant && !g.eligible && (
        <p>
          可在「我的贡献」中校正任务，单独同意模型使用。本地摘要无需模型授权。
        </p>
      )}
      {g.draft && (
        <small>
          已保存 · {g.draft.model} ·{" "}
          {new Date(g.draft.created).toLocaleString()}
        </small>
      )}
      <div className="lab-nav">
        {data.model?.grant && g.eligible > 0 && (
          <button disabled={!!busy} onClick={() => run("preview")}>
            预览模型输入
          </button>
        )}
        {g.draft && (
          <button disabled={!!busy} onClick={() => run("read")}>
            查看草稿
          </button>
        )}
        {g.draft && data.role === "lead" && (
          <button
            className="lab-bad"
            disabled={!!busy}
            onClick={() => run("delete")}
          >
            删除草稿
          </button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {preview && (
        <>
          <small>接收模型 · {preview.model}</small>
          <p>
            以下是发送给模型的全部业务数据。请再次检查敏感信息。未获授权的贡献不会发送，生成结论仅适用于此子集。
          </p>
          {preview.items.map((r: Row) => (
            <div className="lab-item" key={r.id}>
              <strong>
                {r.id} · {r.topic} · {results[r.result]}
              </strong>
              <p>{r.method}</p>
              <small>适用条件 · {r.condition || "未填写"}</small>
            </div>
          ))}
          <button
            className="solid"
            disabled={!!busy}
            onClick={() => run("generate")}
          >
            {busy === "generate" ? "正在生成并校验…" : "确认发送并生成草稿"}
          </button>
          <button disabled={!!busy} onClick={() => show(undefined)}>
            取消
          </button>
        </>
      )}
      {draft && (
        <>
          <div className="lab-line">
            <h3>SKILL.md</h3>
            <span className="lab-tag">实验草稿 · 未经回放</span>
          </div>
          <pre className="lab-document" tabIndex={0}>
            {draft.content}
          </pre>
          <small>
            来源原子 ·{" "}
            {draft.refs
              .map((r: string, i: number) => "E" + (i + 1) + " → " + r)
              .join("　")}
          </small>
          <p>请人工复核步骤和验证用例。下载文件不会随来源撤权而删除。</p>
          <button
            className="solid"
            disabled={!!busy}
            onClick={() => run("download")}
          >
            下载 SKILL.md
          </button>
          <button disabled={!!busy} onClick={() => open(undefined)}>
            收起
          </button>
        </>
      )}
    </div>
  );
}
