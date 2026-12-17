export function criticalAt(t) {
  const phase = t>=50?5:t>40?4:t>=30?3:t>=20?2:t>=10?1:0;
  return {phase, vm:[20,98,95,95,null,35][phase], cpu:[8,95,null,null,null,18][phase],
    ram:[64,256,null,null,null,84][phase], status:["ok","high_cpu","stopped","stopped","no_data","ok"][phase],
    open:t>=10 && t<50};
}

export function validRecord(data) {
  if (data?.version!==1 || !/^[a-f0-9]{40}$/.test(data.revision)) return false;
  const {agent,worker}=data;
  if (agent?.fifo!==true || agent.uuid!==true || agent.overflow!==1 || agent.receipts?.join?.()!=="duplicate,accepted" ||
      worker?.ordered!==true || worker.forbidden!=="failed" || worker.rateLimitSeconds!==17) return false;
  return [agent,worker].every(test=>Array.isArray(test.frames) && test.frames.length===5 &&
    test.frames.every((r,i)=>r?.created===(i?2:1) && r.waiting===[1,2,2,1,0][i] &&
      r.attempts===[1,1,1,2,3][i] && Number.isInteger(r.confirmed) && r.created===r.waiting+r.confirmed &&
      (test===worker ? r.failed===0 && r.cursor===r.created : r.dropped===0)));
}

export function player(end, render) {
  let index=0, timer, speed=1;
  function refresh() { render(index,!!timer); }
  function pause() { clearInterval(timer); timer=null; refresh(); }
  function seek(i) { index=Math.min(end,Math.max(0,i)); pause(); }
  function play() {
    if (timer) return pause();
    if (index===end) index=0;
    timer=setInterval(()=>{
      if (++index===end) pause();
      else refresh();
    }, (end===50?1000:2400)/speed);
    refresh();
  }
  return {seek,play,pause,step:n=>seek(index+n),speed(v){ speed=v; if(timer){pause();play();} }};
}
