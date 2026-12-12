const fs=require('fs');
let rafCb=null; const got={canvas:[],body:[],document:[],window:[]};
function target(name){return {dispatchEvent(e){got[name].push(e.type+':'+e.code); return true;}}}
const canvas=target('canvas');
global.window=Object.assign(target('window'),{});
global.document=Object.assign(target('document'),{body:target('body'),
  querySelectorAll:()=>[canvas],
  createEvent:()=>({initEvent(t){this.type=t}}), createElement:()=>({style:{},getContext:()=>null})});
Object.defineProperty(global,'navigator',{value:{getGamepads:()=>[{connected:true,axes:[0,0],buttons:Array.from({length:16},(_,i)=>({pressed:i===0,value:i===0?1:0}))}]}});
global.requestAnimationFrame=cb=>{rafCb=cb};
global.KeyboardEvent=class{constructor(t,i){this.type=t;Object.assign(this,i)}};
const {execFileSync}=require('child_process');
const code=execFileSync('python3',['-c',"import sys;sys.path.insert(0,'src');import html2r36s as h;print(h.controls_js())"],{encoding:'utf8'});
eval(code);
rafCb(); // poll: A pressed
console.log(got);
for(const k of Object.keys(got)) if(!got[k].includes('keydown:Space')) throw new Error('missing '+k);
console.log('SHIM OK');
