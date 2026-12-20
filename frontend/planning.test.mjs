import assert from 'node:assert/strict'
import test from 'node:test'
import {agenda,currentTerm,requireCurrentPolicies,studyInput} from './src/lib/planning.ts'

test('跨年时保留秋季学期，按日期合并同一条记录的重复提醒',()=>{
  assert.equal(currentTerm('2027-01-01'),'2026 秋')
  const row={kind:'project',id:1,title:'科研',data:{deadlines:[{due:'2027-01-10',title:'返修'},{due:'2027-01-10',title:'返修'}]}}
  const earlier={kind:'goal',id:2,title:'考试',data:{due:'2027-01-02'}}
  assert.deepEqual(agenda([row,earlier]).map(d=>d.title),['考试','科研 · 返修'])
  earlier.data.done=true
  assert.equal(agenda([row,earlier]).length,1)
})
test('同届冲突待确认，已修改政策需重新选择依据',()=>{
  const a={id:1,kind:'policy',revision:1,data:{topic:'英语',year:'2027',school:'甲',active:true,clause:'六级'}}
  const b={...a,id:2,data:{...a.data,clause:'四级'}}
  const link={kind:'threshold',title:'语言',data:{policyId:1,policyRevision:1}}
  assert.throws(()=>studyInput([a,b,link]),/不同/)
  a.data.basis='按学院细则'
  assert.doesNotThrow(()=>requireCurrentPolicies([a,b,link]))
  a.revision++
  assert.throws(()=>studyInput([a,link]),/变更/)
})
