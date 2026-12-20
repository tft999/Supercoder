import {strict as assert} from 'node:assert'
import {apply} from '../dsh/team-project/guard.mjs'
const hooks={},tools=new Map(),agent={id:'parent'}
let resolve,child,disposals=0
const parent=new AbortController()
const service={
 getProvider:()=>true,
 startActivation:async config=>{
   child=config
   return {result:new Promise(r=>{resolve=r}),dispose:async()=>{disposals++}}
 }
}
const ctx={tools:{register:t=>tools.set(t.name,t),get:()=>({execute:async()=>({content:[{type:'text',text:'{"ok":true}'}]})})},
 get:()=>service,on:(k,h)=>hooks[k]=h}
apply(ctx)
apply(ctx,{role:'registry'})
function result(name,text,args={}) {
 hooks['tools/result']({agent,name:'mcp__teamproject__'+name,arguments:args},{content:[{type:'text',text}]})
}
result('whoami','已绑定：demo（user）')
result('list_projects','团队项目：\n- proj_1')
result('select_project','当前团队项目：练习（proj_1）',{project_id:'proj_1'})
result('project_context','当前团队项目：练习（proj_1）')
const exec={agent,signal:parent.signal}
const args={role:'wiki',task_id:'task_1',consent:true,background:true}
const delegate=tools.get('delegate_maintenance')
const status=async()=>JSON.parse(await tools.get('maintenance_status').execute({},exec))
const started=JSON.parse(await delegate.execute(args,exec))
assert.equal(started.status,'running')
await assert.rejects(delegate.execute(args,exec))
parent.abort()
assert.ok(!child.signal.aborted)
await tools.get('maintenance_submit').execute({payload:'{}'},{agent:{id:child.childId}})
resolve()
await new Promise(r=>setImmediate(r))
assert.equal((await status()).status,'submitted')
assert.equal(disposals,1)
console.log('PASS background lifecycle')
