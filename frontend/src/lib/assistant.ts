import { api } from './api'

export type PendingTool = {server:string;url:string;tool:string;arguments:unknown;ticket:string}
export type Turn = {id:string;thread:string;role:string;question:string;model:string;created_at:string;answer:string;status:string;trace:string[];error?:string;pending?:PendingTool}
export type Preview = {role:string;question:string;text:string;destination:string;model:string;sources:string[];tool_names:string[]}

// 任务在本机后端执行。切换页面时只停止刷新，重新打开可从数据库继续查看。
export async function followTurn(id:string, update:(turn:Turn)=>void, alive:()=>boolean=()=>true){
  for(;;){
    const turn=await api<Turn>('/api/assistant/runs/'+id)
    if(!alive())return turn
    update(turn)
    if(turn.status!=='running')return turn
    await new Promise(resolve=>setTimeout(resolve,300))
  }
}
export const stopTurn=(id:string)=>api('/api/assistant/runs/'+id,{body:{stop:true}})
