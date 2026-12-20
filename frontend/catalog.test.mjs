import assert from 'node:assert/strict'
import test from 'node:test'
import { compare } from './src/lib/catalog.ts'

const meta={issuer:'教务处',audience:'工学院',year:'2026',edition:'初版'}
const row={name:'设计大赛',category:'A',group:'本科',code:'01'}
const item={id:1,data:{...meta,...row,active:true}}

test('相同表重导、组别拆分和按官方编号改名',()=>{
  const {matches,missing}=compare([row,{...row,group:'研究生'}],[item],meta)
  assert.deepEqual(matches.map(m=>m.status),['重复','新增'])
  assert.equal(missing.length,0)
  assert.equal(compare([{...row,name:'设计竞赛'}],[item],meta).matches[0].status,'更新')
})

test('扫描识别需要复核，其他学院的数据不混入本次缺失项',()=>{
  const other={id:2,data:{...item.data,audience:'文学院'}}
  const result=compare([{...row,code:'02',ocr:'1'}],[item,other],meta)
  assert.equal(result.matches[0].status,'待核对')
  assert.deepEqual(result.missing.map(r=>r.id),[1])
})

test('新修订批次保留未变的赛事，批内重行仅写入一次',()=>{
  const result=compare([row,row],[item],{...meta,edition:'修订版'})
  assert.deepEqual(result.matches.map(m=>m.status),['更新','重复'])
})
