import {strict as assert} from 'node:assert'
import {apply} from './team-project/guard.mjs'
const hooks = {}
apply({on:(key, handler)=>{hooks[key]=handler}})
const agent = {}
for (const tool of ["library_context","library_workspace","library_read","library_search","artifact_register"]) {
  const args={workspace_dir:"untrusted"}
  const event={agent:{session:{header:{cwd:process.cwd()}}},name:"mcp__teamproject__"+tool,arguments:args}
  assert.equal((await hooks['tools/pre-execute'](event,async()=>({kind:"allow"}))).kind,"allow")
  assert.equal(args.workspace_dir,(await import("node:fs")).realpathSync(process.cwd()))
}
for (const [name,args] of [
  ['mcp__teamproject__propose_wiki_skill',{task_id:'task_1'}],
  ['mcp__teamproject__advance_improvement',{task_id:'task_1',step:'skill',consent:true,cases:['c']}],
]) {
  const res=await hooks['tools/pre-execute']({agent,name,arguments:args},async()=>({kind:'allow'}))
  assert.equal(res.kind,'deny',name)
  assert.match(res.reason,/delegate_maintenance\(role="skill"/)
}
function result(tool,text,args={},isError=false) {
  hooks['tools/result']({agent,name:'mcp__teamproject__'+tool,arguments:args},{isError,content:[{type:'text',text}]})
}
async function expectOpen(open, target=agent) {
  for(const name of ['pwsh','bash','read','edit','write','glob','grep','apply_patch']) {
    const decision=await hooks['tools/pre-execute']({agent:target,name},async()=>({kind:'allow'}))
    assert.equal(decision.kind,open?'allow':'deny',name)
  }
}
await expectOpen(false)
result('whoami','未认证。请调用 open_login')
await expectOpen(false)
result('whoami','已绑定：demo（user）')
result('list_projects','团队项目：\n- proj_1')
const context='当前团队项目：练习（proj_1）\n- task_1 · 练习 · pending · 按任务匹配技能\n- task_2 · Wiki · pending'
result('select_project',context,{project_id:'proj_1'})
result('project_context',context)
await expectOpen(false)
result('query_project_knowledge','项目记忆命中（receipt_id=r_1）',{task_id:'task_1'})
await expectOpen(false)
const empty='当前查询没有匹配的可用技能。'
result('active_skills',empty,{})
await expectOpen(false)
result('active_skills','读取生效技能失败',{task_id:'task_1'})
await expectOpen(false)
result('active_skills',empty,{task_id:'task_1'})
await expectOpen(false)
function decide(task_id) {
  for (const action of ['search','skip']) {
    result('skill_step',JSON.stringify({project_id:'proj_1',task_id,action,selected:[],receipt:'r1',epoch:1}),{task_id,action})
  }
}
result('skill_step',JSON.stringify({project_id:'proj_1',task_id:'task_1',action:'search',selected:[],receipt:'r0'}),{task_id:'task_1',action:'search'})
for(const name of ['read','glob','grep','edit','pwsh']) {
  const res=await hooks['tools/pre-execute']({agent,name},async()=>({kind:'allow'}))
  assert.equal(res.kind,['read','glob','grep'].includes(name)?'allow':'deny')
}
decide('task_1')
await expectOpen(true)
hooks['tools/result']({agent,name:'pwsh'},{isError:false,value:{exitCode:1}})
await expectOpen(false)
decide('task_1')
for(let i=0;i<10;i++) hooks['tools/result']({agent,name:'read'},{isError:false})
await expectOpen(false)
await expectOpen(false,{})
result('skill_cycle','{}',{action:'finish'})
await expectOpen(false)
result('query_project_knowledge','项目记忆命中（receipt_id=r_2）',{task_id:'task_2'})
await expectOpen(true)
result('skill_cycle','{"id":"task_3","knowledge_mode":"auto"}',{action:'start'})
result('active_skills',empty,{task_id:'task_1'})
await expectOpen(false)
result('active_skills','当前项目生效技能 1 条',{task_id:'task_3'})
await expectOpen(false)
decide('task_3')
await expectOpen(true)
async function finishArgs(task_id) {
  const args={action:'finish',task_id}
  await hooks['tools/pre-execute']({agent,name:'mcp__teamproject__skill_cycle',arguments:args},async()=>({kind:'allow'}))
  return args
}
assert.equal((await finishArgs('task_3')).text,undefined)
result('skill_cycle','{"id":"task_4","knowledge_mode":"auto","background_learning":true}',{action:'start'})
decide('task_4')
hooks['tools/result']({agent,name:'pwsh',arguments:{command:'private'}},{isError:false,value:{exitCode:0}})
assert.equal((await finishArgs('task_4')).text,'tool-counts:{"shell":1}')
assert.equal((await finishArgs('task_3')).text,undefined)
result('select_project','项目不存在',{project_id:'proj_bad'})
await expectOpen(false)
result('whoami','令牌已失效')
await expectOpen(false)
const create={name:'春招',confirmed:true}
const invokeCreate=()=>hooks['tools/pre-execute']({agent,name:'mcp__teamproject__create_project',arguments:create},async()=>({kind:'allow'}))
assert.equal((await invokeCreate()).kind,'deny')
result('whoami','已绑定：demo（user）')
result('list_projects','团队项目：\n暂无可访问项目。')
assert.equal((await invokeCreate()).kind,'allow')
result('create_project','当前账号已有同名项目',create)
result('project_context',context)
await expectOpen(false)
result('create_project',JSON.stringify({created:true,name:'春招',project_id:'proj_1'}),create)
await expectOpen(false)
result('project_context',context)
decide('task_1')
await expectOpen(true)
result('create_project','身份已切换，请重新核对',create)
await expectOpen(false)
console.log('PASS Team Project workflow guard')
