// node --experimental-strip-types --test projects.test.mjs
import assert from 'node:assert/strict'
import test from 'node:test'
import {workTime,examChoice,deadlines} from './src/lib/projects.ts'

test('工时去重、缺签退和跨日休息',()=>{
  const t = workTime([
    {签到:'2026-01-01T09:00',签退:'2026-01-01T11:00'},
    {签到:'2026-01-01T10:00',签退:'2026-01-01T12:00'},
    {签到:'2026-01-02T23:00',签退:'2026-01-03T01:00',休息开始:'2026-01-02T23:50',休息结束:'2026-01-03T00:10'},
    {签到:'2026-01-03T10:00'}
  ])
  assert.deepEqual(t,{elapsed:280,overlap:60,missing:1,days:{'2026-01-01':180,'2026-01-02':50,'2026-01-03':50}})
  assert.throws(()=>workTime([{签到:'2026-01-01T12:00',签退:'2026-01-01T09:00'}]))
})
test('按申请截止当天核对有效期',()=>{
  const rows=[{考试日期:'2025-01-01',成绩:'630',有效期至:'2026-06-01'},{考试日期:'2026-01-01',成绩:'610'}]
  assert.equal(examChoice(rows,'2026-06-01',false).成绩,'630')
  assert.equal(examChoice(rows,'2026-06-02',false).成绩,'610')
  assert.equal(examChoice(rows,'2026-06-01',true).成绩,'610')
})
test('报名回执和退赛关闭提醒',()=>{
  const f={校内选拔日期:'2026-03-01',官方报名截止:'2026-03-08'}
  assert.equal(deadlines(f,'组队').length,2)
  assert.deepEqual(deadlines({...f,报名回执:'R123'},'备赛'),[])
  assert.deepEqual(deadlines(f,'退赛'),[])
})
