import { transformSync } from "rolldown/utils";
import { readFileSync, writeFileSync } from "node:fs";
const [source, dest] = process.argv.slice(2);
const result = transformSync("knowledge.jsx", readFileSync(source, "utf8"), {
  jsx: { runtime: "classic" },
});
if (result.errors?.length) throw Error(String(result.errors));
writeFileSync(
  dest,
  'window.__ModuleLoader__.load({id:"@local/dsh-team-project",factory(require){\n' +
    result.code +
    "\nreturn {name,inject,apply};}});\n",
);
