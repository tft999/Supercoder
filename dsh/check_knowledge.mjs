import assert from "node:assert/strict";
import {
  turnInput,
  assistantText,
  sources,
  apply,
  prepareStep,
  recommend,
  handler,
  operate,
} from "./team-project/knowledge.mjs";
const events = [];
for (const status of [401, 403]) {
  let response;
  await handler({
    connection: { requestRejection: () => status },
    sessions: { get: () => assert.fail("untrusted session access") },
  }, {})(
    { method: "POST", headers: { "x-supercoder": "1", "content-type": "application/json" } },
    { writeHead: (code) => { response = code; }, end() {} },
  );
  assert.equal(response, status);
}
function append(type, turn, content) {
  events.push({
    type,
    data: { turn, message: { id: "m" + events.length, content } },
  });
}
append("assistant/message", 1, [{ type: "text", text: "unrelated" }]);
append("assistant/message", 2, [
  { type: "tool-call", id: "a", name: "knowledge_search" },
]);
append("tool/result", 2, [
  {
    type: "tool-result",
    toolCallId: "a",
    content: [
      {
        type: "text",
        text: JSON.stringify([
          {
            library: "lib1",
            account: "dev",
            kind: "wiki",
            title: "规则",
            item: "a",
            url: "invalid",
          },
        ]),
      },
    ],
  },
]);
append("assistant/message", 2, [
  { type: "thinking", text: "private" },
  { type: "text", text: "一" },
  { type: "text", text: "二" },
]);
for (const reads of [{ events }, { eventAt: (i) => events[i] }]) {
  const session = { surface: { nodes: [0, 1, 2, 3] }, ...reads };
  assert.equal(assistantText(session, "m3"), "一\n二");
  assert.throws(() => assistantText(session, "m2"));
  assert.equal(
    sources(session, "m3", "http://localhost")[0].url,
    "http://localhost/#lib/lib1/wiki/a",
  );
  assert.deepEqual(sources(session, "m0", "http://localhost"), []);
  assert.equal(sources(session, "m3", "http://localhost")[0].account, "dev");
}
const tools = [], definitions = {},
  hooks = {};
apply(
  {
    effect: (f) => f(),
    webServer: { register() {} },
    tools: { register: (t) => {tools.push(t.name); definitions[t.name]=t;} },
    systemPrompt: { section() {} },
    on: (key, f) => (hooks[key] = f),
  },
  {},
);
assert.deepEqual(tools, [
  "skill_find",
  "skill_read",
  "assistant_prompt",
  "resource_search","resource_recommend","resource_detail",
  "knowledge_context",
  "knowledge_search",
  "knowledge_read",
]);
assert.equal(
  await hooks["tools/pre-execute"]({ name: "pwsh" }, () => "ok"),
  "ok",
);
console.log(
  "PASS native DSH knowledge tools, assistant-only drafts, sources and unrestricted local work",
);

const session = { header: { cwd: process.cwd() } },
  agent = { session };
const big = Array.from({length:100},(_,i)=>({id:String(i),owner:"产品",name:"review-"+i,description:"流程检查",version:1}));
const ranked = await prepareStep({}, {agent,turn:1}, {kind:"enter", messages:[
  {source:{kind:"user"},content:[{type:"text",text:"只格式化，不要使用知识库"}]}
]},async (_,s,d)=>{assert.equal(d.action,"skills");return {available:big}});
assert.equal(JSON.parse(ranked.messages[1].content[0].text).available.length,8);
const lookup = async (agent,query) => JSON.parse(await definitions.skill_find.execute({query},{agent}));
assert.equal((await lookup(agent,"产品 review-99"))[0].id,"99");
assert.equal((await lookup(agent,"检查")).length,8);
assert.deepEqual(await lookup({session:{}},"产品"),[]);
const step = (text, subject = agent) =>
  prepareStep(
    {},
    { agent: subject, turn: 3 },
    {
      kind: "enter",
      messages: [
        { source: { kind: "user" }, content: [{ type: "text", text }] },
      ],
    },
    async (_, session, data) => {
      if (data.action === "skills" && data.text==="阶段检查") return {ipd:{phase:"验证",name:"车载信号"},loaded:[]};
      if (data.action === "skills")
        return data.text.includes("审查")
          ? [
              {
                id: "s",
                name: "review",
                version: 2,
                owner: "研发",
                content: "核对风险",
              },
            ]
          : [];
      calls++;
      return [
        {
          library: "lib",
          item: "doc",
          title: "退款规则",
          kind: "doc",
          body: "超过 3000 元人工审批",
        },
      ];
    },
  );
let calls = 0;
assert.equal((await step("格式化代码")).messages.length, 1);
assert.deepEqual(await lookup(agent,"review-99"),[]);
assert.equal(calls, 0);
const injected = (await step("实现退款审批")).messages[1];
assert.deepEqual(injected.source, {kind:"supercoder-knowledge"});
assert.match(injected.content[0].text, /3000/);
const sample = {
  surface: { nodes: [0, 1] },
  events: [
    { type: "user/message", data: injected },
    { type: "assistant/message", data: { turn: 3, message: { id: "answer" } } },
  ],
};
assert.equal(sources(sample, "answer", "http://localhost")[0].via, "自动匹配");
const v4 = {
  surface: { nodes: [0,1,2,3] },
  events: [
    sample.events[0],
    { type: "tool/call", data: {turn:3, name:"skill_read", callId:"v4"} },
    { type: "tool/result", data: {turn:3, message: {
      toolCallId:"v4", isError:false, content:[{type:"text",text: JSON.stringify({
        id:"s", name:"review", content:"步骤", owner:"研发", account:"dev",version:1,
      })}],
    }} },
    sample.events[1],
  ],
};
assert.deepEqual(sources(v4,"answer","http://localhost").map(h=>h.via),["自动匹配","Agent 读取"]);
v4.events[2].data.message.isError = true;
assert.equal(sources(v4,"answer","http://localhost").length,1);
await operate({}, session, { action: "preferences", mode: "off" });
const loaded = (await step("审查")).messages[1];
assert.match(loaded.content[0].text, /核对风险/);
sample.events[0].data = loaded;
assert.deepEqual(
  sources(sample, "answer", "http://localhost").map((s) => [
    s.kind,
    s.title,
    s.version,
  ]),
  [["skill", "review", 2]],
);
await step("实现退款审批");
assert.equal(calls, 1);
for (const action of ["context", "search", "read", "prepare","resource_search","resource_recommend","resource_detail"])
  await assert.rejects(operate({}, session, { action }), /已关闭/);
await step("实现退款审批", { session: {} });
assert.equal(calls, 2);
await operate({}, session, { action: "preferences", mode: "priority" });
await step("调整样式");
assert.equal(calls, 3);
console.log("PASS per-session modes, automatic context and turn provenance");

const phaseMessage = (await step("阶段检查", {session:{}})).messages[1];
assert.equal(JSON.parse(phaseMessage.content[0].text).ipd.phase, "验证");
console.log("PASS bound IPD context without enabled skills");

{
const queries = [];
const execution = {agent:{session:{header:{}}},signal:new AbortController().signal};
let activation, disposed=false;
const service={startActivation: async spec=>{
  activation=spec;
  return {result:Promise.resolve({output:[{type:"text",text:JSON.stringify([
    {index:1,reason:"复用灰度检查表",url:"fake"}, {index:100,reason:"fake"}, {index:1,reason:"duplicate"}
  ])}]}),dispose(){disposed=true}};
}};
const lookup=async (_,session,data)=>{
  if(data.action==="panel")return {scope:"team",project:"p",spaceName:"商城",ipd:{phase:"验证"}};
  queries.push(data.query);
  return {hits:[{id:data.query,title:data.query,url:"real",action:"apply"}]};
};
const advice=await recommend({get:()=>service},{},execution,"退款",lookup);
assert.deepEqual(queries,["退款","市场：退款"]);
assert.equal(activation.provider,"spawn");
assert.deepEqual(activation.toolFilter,{allow:[]});
assert.match(activation.prompt[0].text,/商城.*验证/);
assert.ok(disposed && advice.delegated);
assert.equal(advice.hits.length,1);
assert.equal(advice.hits[0].origin,"资源市场");
assert.equal(advice.hits[0].url,"real");
assert.equal(advice.hits[0].action,"apply");
const partial=await recommend({}, {}, execution,"退款",async (...args)=>{
  if(args[2].query==="市场：退款")throw Error();
  return lookup(...args);
});
assert.ok(!partial.delegated && partial.hits.length===1);
assert.match(partial.notice,/资源市场查询失败/);
console.log("PASS isolated recommendation, dual search, verified links and fallback");

}
const roleAgent = {session:{}};
const roleStep = (assistant) => prepareStep({}, {agent:roleAgent,turn:10},
  {kind:"enter",messages:[{source:{kind:"user"},content:[{type:"text",text:"调整缩进"}]}]},
  async (_,session,data)=>data.action==="skills"?{assistant,loaded:[],scope:"role"}:[]);
const roleDecision = await roleStep({
  instructions:"核对信号",
  dependencies:[{id:"tpl",kind:"prompt",status:"ready",name:"量程",description:"omit"}]
});
const rolePacket = JSON.parse(roleDecision.messages[1].content[0].text);
assert.equal(rolePacket.assistant.instructions,"核对信号");
assert.equal(rolePacket.assistant.dependencies[0].description,undefined);
assert.equal(rolePacket.skills.length,0);
await roleStep(null);
assert.deepEqual(JSON.parse(await definitions.assistant_prompt.execute({id:"tpl"},{agent:roleAgent})),{unavailable:true});
console.log("PASS assistant without skills and prompt invalidation on role change");
const captureSession = {surface:{nodes:[0,1,2]},events:[
  {type:"user/message",data:{turn:1,source:{kind:"user"},content:[{type:"text",text:"public"},{type:"image",text:"ignored"}]}},
  {type:"user/message",data:{turn:1,source:{kind:"plugin"},content:[{type:"text",text:"context"}]}},
  {type:"assistant/message",data:{turn:1,message:{id:"reply",content:[{type:"text",text:"answer"}]}}}
]};
assert.equal(turnInput(captureSession,"reply"),"public");
captureSession.events[0].data.turn=0;
assert.equal(turnInput(captureSession,"reply"),"");
console.log("PASS case preview excludes plugin context and previous turns");
