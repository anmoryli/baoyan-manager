import { api } from './api'

export type PendingTool = {server:string;url:string;tool:string;arguments:unknown;ticket:string}
type Queue = {steer:string[];followup:string[]}
export type Workflow = {
  kind:'bundle'|'policy'|'recommend'
    |'identity'|'rank'|'remember'|'recall'|'clarify'|'profile'|'progress'|'grades'|'blocked'
  sources:{title:string,url:string,verified:boolean}[]
  items?:{label:string,matches:{name:string}[],required:boolean}[]
  missing?:string[];warnings?:string[];pdf?:boolean;pages?:number;draft?:boolean;choices?:string[]
}
export type Turn = {workflow?:Workflow;id:string;thread:string;role:string;question:string;model:string;created_at:string;answer:string;status:string;trace:string[];error?:string;pending?:PendingTool;next_id?:string;queued?:Queue;steered?:string[]}
export const inProgress=(t:Turn)=>t.status==='running'||t.status==='stopping'
export const enqueueTurn=(id:string,mode:keyof Queue,value:string)=>api('/api/assistant/runs/'+id,{body:{[mode]:value}})
export type Preview = {role:string;question:string;text:string;destination:string;model:string;sources:string[];tool_names:string[]}

// 任务在本机后端执行。切换页面时只停止刷新，重新打开可从数据库继续查看。
export async function followTurn(id:string, update:(turn:Turn)=>void, alive:()=>boolean=()=>true){
  for(;;){
    const turn=await api<Turn>('/api/assistant/runs/'+id)
    if(!alive())return turn
    update(turn)
    if(!inProgress(turn))return turn
    await new Promise(resolve=>setTimeout(resolve,300))
  }
}
export const stopTurn=(id:string)=>api('/api/assistant/runs/'+id,{body:{stop:true}})
