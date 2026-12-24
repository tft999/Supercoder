import Markdown from "react-markdown";
import gfm from "remark-gfm";

export type Page = {
  id: string;
  title: string;
  body: string;
  path: string;
  topic_key?: string;
  aliases?: string[];
  edges?: Record<string, string[]>;
  wiki_type?: string;
};
export function catalog(pages: Page[]) {
  const names = new Map<string, string | null>();
  for (const p of pages) {
    for (const key of [
      p.title,
      p.topic_key,
      p.path,
      p.path?.replace(/\.md$/, ""),
      p.path?.split("/").pop()?.replace(/\.md$/, ""),
      ...(p.aliases || []),
    ]) {
      if (key)
        names.set(key, names.has(key) && names.get(key) !== p.id ? null : p.id);
    }
  }
  for (const p of pages) names.set(p.id, p.id);
  return (name: string) => names.get(name.trim().replace(/^\[\[|\]\]$/g, ""));
}
// Resolve before Markdown parses identifiers such as __eq__ as emphasis.
const tokens =
  /```[\s\S]*?```|~~~[\s\S]*?~~~|`[^`\n]*`|\[\[([^\[\]|#\n]+)(?:#[^\]|\n]*)?(?:\|([^\]\n]+))?\]\]/g;
export function wikiLinks(
  body: string,
  resolve: ReturnType<typeof catalog>,
  visit?: (id: string) => void,
) {
  return body.replace(tokens, (original, title, alias) => {
    if (!title) return original;
    const id = resolve(title);
    if (!id) return original;
    visit?.(id);
    const text = (alias || title).replace(/([\\\[\]*_`~|<>])/g, "\\$1");
    return "[" + text + "](#wiki-" + id + ")";
  });
}

export function WikiText({
  body,
  pages,
  open,
}: {
  body: string;
  pages: Page[];
  open: (id: string) => void;
}) {
  const resolve = catalog(pages);
  return (
    <Markdown
      remarkPlugins={[gfm]}
      components={{
        a: ({ href, children }) => {
          const id = href?.startsWith("#wiki-") && resolve(href.slice(6));
          return id ? (
            <a
              href={href}
              onClick={(e) => {
                e.preventDefault();
                open(id);
              }}
            >
              {children}
            </a>
          ) : (
            <a href={href}>{children}</a>
          );
        },
      }}
    >
      {wikiLinks(body, resolve)}
    </Markdown>
  );
}
