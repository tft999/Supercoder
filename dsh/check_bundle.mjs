// Check the installed profile inputs, including the package boundary DSH
// uses when resolving client modules from absolute server module URLs.
import assert from "node:assert/strict";
import { readFileSync, realpathSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { runInNewContext } from "node:vm";

const root = realpathSync(process.argv[2] || fileURLToPath(
  new URL("./bundle-built/team-project/", import.meta.url),
));
const read = (dir, file) => readFileSync(join(dir, file), "utf8");
const manifest = JSON.parse(read(root, "package.json"));
const patch = read(root, "cordis.patch.yml");
assert.match(patch, /SUPERCODER_NATIVE_KNOWLEDGE: '1'/);
assert.equal(manifest.dsh.client.platform, "web");
assert.equal(patch.split("name: '" + manifest.name + "'").length, 2);

const guards = [...patch.matchAll(/name: '(file:[^\r\n]+\/guard\.mjs)'/g)];
assert.ok(guards.length, "No preset guard registered");
const paths = new Set(guards.map(([, url]) =>
  realpathSync(fileURLToPath(url.replaceAll("''", "'"))),
));
assert.equal(paths.size, 1);
const [guard] = paths;
assert.equal(dirname(guard), resolve(root, "server-guard"));
const server = JSON.parse(read(dirname(guard), "package.json"));
assert.notEqual(server.name, manifest.name);
assert.equal(server.dsh?.client, undefined);
assert.equal(typeof (await import(pathToFileURL(guard))).apply, "function");
const host = await import(pathToFileURL(join(root, manifest.main)));
assert.ok(host.inject.includes("connection"));
const clients = [];
runInNewContext(read(root, manifest.exports["./client"]), {
  window: { __ModuleLoader__: { load: (client) => clients.push(client) } },
});
assert.deepEqual(clients.map((client) => client.id), [manifest.name]);
assert.equal(clients[0].factory(() => ({})).name, host.name);
console.log("PASS one desktop client, separate server guard and native knowledge routing");
