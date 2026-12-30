// Phone-style calendar: month or week on top, the chosen day's events below.
// Uses api(), say() and el() from index.html.
const Calendar=(()=>{
  const NAMES={google_calendar:'Google Calendar',outlook_calendar:'Outlook Calendar',my_calendar:'My event'};
  const pad=n=>String(n).padStart(2,'0');
  const key=d=>d.getFullYear()+'-'+pad(d.getMonth()+1)+'-'+pad(d.getDate());
  const day=(d,n=0)=>new Date(d.getFullYear(),d.getMonth(),d.getDate()+n);
  const parse=k=>{const [y,m,d]=k.split('-').map(Number);return new Date(y,m-1,d)};
  const clock=d=>pad(d.getHours())+':'+pad(d.getMinutes());
  const format=(d,options)=>d.toLocaleDateString(undefined,options);
  const time=d=>d.toLocaleTimeString(undefined,{hour:'numeric',minute:'2-digit'});
  let selected=day(new Date()),view='month',events=[],drawn='',editing=null,request=0;

  function make(tag,className,text){const n=document.createElement(tag);if(className)n.className=className;if(text!==undefined)n.textContent=text;return n}
  function days(){
    if(view==='week'){const first=day(selected,-selected.getDay());return Array.from({length:7},(_,i)=>day(first,i))}
    const first=new Date(selected.getFullYear(),selected.getMonth(),1),last=new Date(selected.getFullYear(),selected.getMonth()+1,0);
    return Array.from({length:Math.ceil((first.getDay()+last.getDate())/7)*7},(_,i)=>day(first,i-first.getDay()));
  }
  function on(date){
    const k=key(date),next=day(date,1);
    return events.filter(e=>{
      if(e.all_day)return e.starts<=k&&e.ends>k;
      const s=new Date(e.starts),f=new Date(e.ends);
      return s<next&&(f>date||(+s===+f&&s>=date));
    }).sort((a,b)=>b.all_day-a.all_day||a.starts.localeCompare(b.starts));
  }
  async function load(){
    // Two spare days on each side cover every time zone.
    const shown=days(),mine=++request;
    const rows=await api('calendar?start='+key(day(shown[0],-2))+'&end='+key(day(shown.at(-1),3)));
    if(mine!==request)return;  // A newer month was opened meanwhile.
    events=rows;draw();
  }
  function draw(){
    const today=key(new Date()),state=JSON.stringify([key(selected),view,today,events]);
    if(state===drawn)return;
    drawn=state;
    const focus=document.activeElement?.dataset?.day;
    el('caltitle').textContent=format(selected,{month:'long',year:'numeric'});
    el('calview').textContent=view==='month'?'Week':'Month';
    el('calview').setAttribute('aria-label','Show '+(view==='month'?'week':'month'));
    const grid=el('calgrid');grid.replaceChildren();
    for(const d of days()){
      const list=on(d),b=make('button','cal-day'),dots=make('span','cal-dots');
      b.type='button';b.dataset.day=key(d);
      if(d.getMonth()!==selected.getMonth())b.classList.add('outside');
      if(key(d)===today){b.classList.add('today');b.setAttribute('aria-current','date')}
      b.setAttribute('aria-pressed',key(d)===key(selected));
      b.setAttribute('aria-label',format(d,{weekday:'long',month:'long',day:'numeric'})+', '+list.length+(list.length===1?' event':' events'));
      for(const e of list.slice(0,3))dots.append(make('i',e.source));
      b.append(make('span','cal-num',d.getDate()),dots);
      b.onclick=()=>go(d);
      grid.append(b);
    }
    if(focus)(grid.querySelector('[data-day="'+focus+'"]')||grid.querySelector('[aria-pressed=true]')).focus();
    const agenda=el('calagenda'),list=on(selected);
    agenda.replaceChildren(make('h3','',(key(selected)===today?'Today, ':'')+format(selected,{weekday:'long',month:'long',day:'numeric'})));
    if(!list.length)agenda.append(make('p','cal-empty','No events'));
    for(const e of list){
      const own=e.mode==='personal',row=make(own?'button':'div','cal-event '+e.source),when=make('span','cal-time'),what=make('span');
      if(e.all_day)when.textContent='All day';
      else{
        const s=new Date(e.starts),f=new Date(e.ends);
        when.append(make('span','',s<selected?'Continues':time(s)),document.createElement('br'),make('span','',f>day(selected,1)?'Next day':time(f)));
      }
      what.append(make('strong','',e.title),make('small','',[e.location,NAMES[e.source]+(e.mode==='sample'?' (sample)':'')].filter(Boolean).join(' · ')));
      row.append(when,make('span','cal-bar'),what);
      if(own){row.type='button';row.onclick=()=>open(e)}
      agenda.append(row);
    }
    const samples=events.some(e=>e.mode==='sample');
    if(samples||!events.length){
      const b=make('button','cal-link',samples?'Remove sample events':'Add sample events');b.type='button';
      b.onclick=()=>attempt(async()=>{
        const now=day(new Date()),offset=-now.getTimezoneOffset(),zone=(offset<0?'-':'+')+pad(Math.floor(Math.abs(offset)/60))+':'+pad(Math.abs(offset)%60);
        const r=samples?await api('calendar/samples','DELETE'):await api('calendar/samples','POST',{midnight:key(now)+'T00:00:00'+zone});
        say(r.message);await load();
      });
      agenda.append(b);
    }
  }
  const attempt=async fn=>{try{await fn()}catch(e){say(e.message)}};
  function go(date){selected=day(date);draw();attempt(load)}
  function move(step){
    if(view==='week')return go(day(selected,7*step));
    // Keep the day number, but stay inside short months: Jan 31 goes to Feb 28.
    const y=selected.getFullYear(),m=selected.getMonth()+step;
    go(new Date(y,m,Math.min(selected.getDate(),new Date(y,m+1,0).getDate())));
  }

  function allDay(){const x=el('evallday').checked;el('eventform').classList.toggle('all-day',x);for(const id of ['evstarttime','evendtime']){el(id).hidden=x;el(id).required=!x}}
  function open(e){
    editing=e||null;
    let start,end;
    if(!e){const now=new Date(),h=key(selected)===key(now)?Math.min(now.getHours()+1,23):9;start=new Date(selected);start.setHours(h);end=new Date(start);end.setHours(h+1)}
    else if(e.all_day){start=parse(e.starts);end=day(parse(e.ends),-1);start.setHours(9);end.setHours(10)}
    else{start=new Date(e.starts);end=new Date(e.ends)}
    el('eventheading').textContent=e?'Edit event':'New event';
    el('evtitle').value=e?e.title:'';el('evplace').value=e?e.location:'';el('evallday').checked=!!(e&&e.all_day);
    el('evstart').value=key(start);el('evend').value=key(end);el('evstarttime').value=clock(start);el('evendtime').value=clock(end);
    el('evdelete').hidden=!e;el('eventerror').textContent='';allDay();el('eventbox').showModal();
  }
  async function submit(e){
    e.preventDefault();
    const all=el('evallday').checked,data={title:el('evtitle').value.trim(),location:el('evplace').value.trim(),all_day:all};
    const fail=m=>{el('eventerror').textContent=m};
    if(!data.title)return fail('Enter a title.');
    const first=parse(el('evstart').value),last=parse(el('evend').value);
    const start=all?first:new Date(el('evstart').value+'T'+el('evstarttime').value),end=all?last:new Date(el('evend').value+'T'+el('evendtime').value);
    if(end<start)return fail('The end must be after the start.');
    if(all){data.start_date=key(first);data.end_date=key(day(last,1))}else{data.start_time=start.toISOString();data.end_time=end.toISOString()}
    try{const r=await api('calendar'+(editing?'/'+editing.id:''),editing?'PUT':'POST',data);el('eventbox').close();say(r.message);go(first)}catch(x){fail(x.message)}
  }

  function setup(){
    for(let i=0;i<7;i++)el('calweek').append(make('span','',format(new Date(2023,0,1+i),{weekday:'short'})));
    el('calprev').onclick=()=>move(-1);el('calnext').onclick=()=>move(1);
    el('caltoday').onclick=()=>go(new Date());
    el('calview').onclick=()=>{view=view==='month'?'week':'month';go(selected)};
    el('caladd').onclick=()=>open();
    el('evallday').onchange=allDay;
    // Moving the start date past the end date moves the end date too.
    el('evstart').onchange=()=>{if(el('evend').value<el('evstart').value)el('evend').value=el('evstart').value};
    el('eventform').onsubmit=submit;el('evcancel').onclick=()=>el('eventbox').close();
    el('evdelete').onclick=async()=>{try{const r=await api('calendar/'+editing.id,'DELETE');el('eventbox').close();say(r.message);await load()}catch(x){el('eventerror').textContent=x.message}};
    const grid=el('calgrid');
    grid.onkeydown=e=>{
      const step={ArrowLeft:-1,ArrowRight:1,ArrowUp:-7,ArrowDown:7}[e.key],from=e.target.dataset.day;
      if(!step||!from)return;
      e.preventDefault();const to=day(parse(from),step);go(to);grid.querySelector('[data-day="'+key(to)+'"]').focus();
    };
    let x=0,y=0;
    grid.addEventListener('touchstart',e=>{x=e.touches[0].clientX;y=e.touches[0].clientY},{passive:true});
    grid.addEventListener('touchend',e=>{const dx=e.changedTouches[0].clientX-x,dy=e.changedTouches[0].clientY-y;if(Math.abs(dx)>50&&Math.abs(dx)>2*Math.abs(dy))move(dx<0?1:-1)});
    for(const b of el('tabs').children)b.onclick=()=>{for(const t of el('tabs').children){const active=t===b;if(active)t.setAttribute('aria-current','page');else t.removeAttribute('aria-current');el(t.dataset.panel).hidden=!active}};
  }
  return {load,setup};
})();
