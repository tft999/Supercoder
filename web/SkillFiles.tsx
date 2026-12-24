import { diffLines } from "diff";
import { zipSync, unzipSync, strToU8 } from "fflate";
import { useMemo } from "react";

export type Files = Record<string, string>;
export async function readPackage(f: File) {
  if (f.size > 800000) throw Error("文件不能超过 800 KB");
  if (!f.name.toLowerCase().endsWith(".zip"))
    return { content: await f.text(), files: {} as Files };
  let total = 0,
    count = 0;
  const paths = new Set<string>();
  const archive = unzipSync(new Uint8Array(await f.arrayBuffer()), {
    filter: (e) => {
      if (e.name.endsWith("/")) return false;
      total += e.originalSize;
      if (
        ++count > 25 ||
        total > 750000 ||
        e.name.length > 240 ||
        e.name
          .split("/")
          .some((n) => !n || n === "." || n === ".." || n === "__proto__") ||
        e.name.includes("\\") ||
        paths.has(e.name.toLowerCase())
      )
        throw Error("资源包过大、重复或路径不合法");
      paths.add(e.name.toLowerCase());
      return true;
    },
  });
  const main = Object.keys(archive).find((n) =>
    /^([^/]+\/)?SKILL\.md$/.test(n),
  );
  if (!main) throw Error("请将 SKILL.md 放在 ZIP 根目录或同一层文件夹内");
  const prefix = main.slice(0, -8);
  const files: Files = {};
  const decode = new TextDecoder("utf-8", { fatal: true });
  for (const [path, data] of Object.entries(archive)) {
    if (path === main) continue;
    const key = path.slice(prefix.length);
    if (
      !path.startsWith(prefix) ||
      !/^(references|assets|templates)\/.+\.(md|txt)$/.test(key)
    )
      throw Error("不支持的附件：" + path);
    files[key] = decode.decode(data);
  }
  return { content: decode.decode(archive[main]), files };
}
export function Bundle({
  files,
  content,
  remove,
}: {
  files?: Files;
  content: string;
  remove?: (name: string) => void;
}) {
  if (!files || !Object.keys(files).length) return null;
  function download() {
    const bytes = zipSync(
      Object.fromEntries(
        Object.entries({ ...files, "SKILL.md": content }).map(([n, t]) => [
          n,
          strToU8(t),
        ]),
      ),
    );
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([new Uint8Array(bytes)]));
    a.download = "skill.zip";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 3000);
  }
  return (
    <div className="sg-bundle">
      <div className="line">
        <b>参考资料与模板 · {Object.keys(files).length}</b>
        <button onClick={download}>导出 ZIP</button>
      </div>
      {Object.entries(files).map(([n, t]) => (
        <details key={n}>
          <summary>{n}</summary>
          <pre>{t}</pre>
          {remove && <button onClick={() => remove(n)}>移除附件</button>}
        </details>
      ))}
    </div>
  );
}
export function Changes({ before, after }: { before: Files; after: Files }) {
  const patches = useMemo(
    () =>
      Array.from(new Set([...Object.keys(before), ...Object.keys(after)]))
        .filter((k) => before[k] !== after[k])
        .map((k) => ({
          name: k,
          parts: diffLines(before[k] || "", after[k] || "", {
            ignoreNewlineAtEof: true,
            stripTrailingCr: true,
            timeout: 80,
            maxEditLength: 1000,
          }),
        })),
    [before, after],
  );
  return (
    <div className="sg-changes">
      {patches.map(({ name, parts }) => (
        <details open key={name}>
          <summary>
            {name} ·{" "}
            {!(name in before) ? "新增" : !(name in after) ? "移除" : "修改"}
          </summary>
          {parts ? (
            <pre>
              {parts.map((p, i) => (
                <span
                  key={i}
                  className={p.added ? "add" : p.removed ? "del" : ""}
                >
                  {p.value.replace(
                    /^(.+)/gm,
                    (p.added ? "+ " : p.removed ? "− " : "  ") + "$1",
                  )}
                </span>
              ))}
            </pre>
          ) : (
            <small>改动较大，请展开完整原文核对。</small>
          )}
        </details>
      ))}
    </div>
  );
}
