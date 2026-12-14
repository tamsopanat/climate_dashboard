/* Explicit demo data, with no asserted probability coverage. Real bounds must come from a model. */
(() => {
  'use strict';
  const day=(iso,delta)=>{const d=new Date(`${iso}T12:00:00Z`);d.setUTCDate(d.getUTCDate()+delta);return d.toISOString().slice(0,10);};
  const today=()=>new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Bangkok',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
  function triple(mean,lower,upper){if(![mean,lower,upper].every(Number.isFinite)||lower>mean||mean>upper)throw Error('Forecast requires lower <= mean <= upper');return {mean,lower,upper};}
  const thresholds=Object.freeze({pm25:37.5,temp:34.1});
  function createDemoSource(issueDate=today()){
    const obs=[
      [71.3,32.6],[78.5,33.1],[67.9,32.9],[84.1,34],[92.6,34.4],[106.8,34.2],[98.4,35.1],
      [112.7,35.5],[124.5,34.9],[138.2,36],[146.3,35.6],[132.6,35],[121.9,34.7],[117.4,35.4],
    ];
    const prediction=[
      [[128,112,146],[35.8,34.9,36.9]],[[147,127,169],[36.9,35.7,38.3]],
      [[163,138,192],[38.5,36.8,40.2]],[[155,127,186],[39,37.1,40.9]],
      [[126,96,159],[37.3,35,39.6]],[[98,66,133],[35.9,33.2,38.4]],[[76,41,114],[34.8,31.8,37.8]],
    ];
    const historyDays=180;
    let seed=0x51c1a7,pmCarry=38,tempCarry=30.4;
    const random=()=>{seed^=seed<<13;seed^=seed>>>17;seed^=seed<<5;return (seed>>>0)/4294967296;};
    const episodes=[[22,32,4],[54,57,5],[87,84,3.8],[119,48,5.5],[149,66,4.2]];
    const observed=Array.from({length:historyDays},(_,i)=>{
      const episode=episodes.reduce((total,[center,height,width])=>total+height*Math.exp(-.5*((i-center)/width)**2),0);
      const pmTarget=32+9*Math.sin(i/18)+episode;
      pmCarry=Math.max(8,pmCarry*.63+pmTarget*.37+(random()-.5)*19);
      tempCarry=tempCarry*.72+(30.6+1.7*Math.sin(i/27)+episode*.018)*.28+(random()-.5)*1.6;
      let pm25=Math.round(pmCarry*10)/10,temp=Math.round(tempCarry*10)/10;
      if(i>=historyDays-obs.length)[pm25,temp]=obs[i-(historyDays-obs.length)];
      return {date:day(issueDate,i-historyDays+1),kind:'observed',pm25,temp};
    });
    return {source:'prototype-demo',isDemo:true,issueDate,timezone:'Asia/Bangkok',coverage:null,historyDays,
      observed,
      forecasts:prediction.map(([pm,temp],i)=>({date:day(issueDate,i+1),kind:'forecast',horizon:i+1,pm25:triple(...pm),temp:triple(...temp)})),
    };
  }
  const siteCache=new Map();
  function round1(v){return Math.round(v*10)/10;}
  function createLiveSource(snapshot,siteId){
    const issueDate=snapshot?.issueDate||today();
    const base=createDemoSource(issueDate);
    const feed=snapshot?.siteFeeds?.[siteId];
    if(!feed)return base;
    const obsByDate=new Map((feed.observed||[]).map(r=>[r.date,r]));
    const observed=base.observed.map(row=>{
      const real=obsByDate.get(row.date);
      if(!real)return row;
      return {
        date:row.date,kind:'observed',
        pm25:Number.isFinite(real.pm25)?round1(real.pm25):row.pm25,
        temp:Number.isFinite(real.temp)&&real.temp>0?round1(real.temp):row.temp,
      };
    });
    const ciTriple=(mean,horizon,scale=1)=>{
      const half=round1(mean*scale*(0.20+Math.sqrt(horizon)/100));
      return triple(mean,Math.max(0,round1(mean-half)),round1(mean+half));
    };
    const fcByDate=new Map((feed.forecastPm25||[]).map(f=>[f.date,f]));
    const fcTempByDate=new Map((feed.forecastTemp||[]).map(f=>[f.date,f]));
    const forecasts=base.forecasts.map((row,i)=>{
      const n=row.horizon||(i+1);
      const realPm=fcByDate.get(row.date)||feed.forecastPm25?.[i];
      const realTemp=fcTempByDate.get(row.date)||feed.forecastTemp?.[i];
      const pm25=(realPm&&Number.isFinite(realPm.pm25))?ciTriple(round1(Math.max(0,realPm.pm25)),n,1):row.pm25;
      const temp=(realTemp&&Number.isFinite(realTemp.temp))?ciTriple(round1(realTemp.temp),n,0.2):row.temp;
      return {...row,pm25,temp};
    });
    const hasRealObserved=(feed.observed||[]).length>0;
    const hasRealTemp=(feed.observed||[]).some(r=>Number.isFinite(r.temp)&&r.temp>0);
    return {
      source:'cmuccdc-live',isDemo:false,siteId,issueDate,timezone:'Asia/Bangkok',coverage:null,historyDays:base.historyDays,
      hasRealObserved,hasRealTemp,hasRealForecastPm25:(feed.forecastPm25||[]).length>0,
      hasRealForecastTemp:(feed.forecastTemp||[]).length>0,
      primaryStationName:feed.primaryStationName||'',forecastStationName:feed.forecastStationName||'',
      forecastTempStationName:feed.forecastTempStationName||'',
      observed,forecasts,
    };
  }
  function forSite(siteId){
    const snapshot=globalThis.LHS_CLIMATE_DATA;
    if(!snapshot?.siteFeeds?.[siteId])return createDemoSource(snapshot?.issueDate||today());
    const key=`${snapshot.issueDate}:${siteId}`;
    if(!siteCache.has(key))siteCache.set(key,createLiveSource(snapshot,siteId));
    return siteCache.get(key);
  }
  function series(source,metric,start,end,offset=0){
    if(!['pm25','temp'].includes(metric))throw Error('Unknown metric');
    if(!/^\d{4}-\d{2}-\d{2}$/.test(start)||!/^\d{4}-\d{2}-\d{2}$/.test(end)||start>end)return [];
    const clamp=v=>Math.round((metric==='pm25'?Math.max(0,v):v)*10)/10;
    const sourceRows=new Map([...source.observed,...source.forecasts].map(r=>[r.date,r]));
    const duration=(Date.parse(end)-Date.parse(start))/86400000;
    if(!Number.isFinite(duration)||duration>=400)return [];
    const result=[];
    for(let date=start;date<=end;date=day(date,1)){
      const row=sourceRows.get(date);
      if(!row){result.push({date,kind:'missing',mean:null,lower:null,upper:null});continue;}
      if(row.kind==='observed')result.push({date,kind:'observed',mean:clamp(row[metric]+offset),lower:null,upper:null});
      else {const v=row[metric];triple(v.mean,v.lower,v.upper);result.push({date,kind:'forecast',mean:clamp(v.mean+offset),lower:clamp(v.lower+offset),upper:clamp(v.upper+offset)});}
    }
    return result;
  }
  function alertLevel(row,threshold){
    if(!row||row.kind!=='forecast'||![row.mean,row.lower,row.upper].every(Number.isFinite)||row.lower>row.mean||row.mean>row.upper)return 'missing';
    if(row.mean>=threshold)return 'exceed';
    return row.upper>=threshold?'watch':'below';
  }
  function summarize(rows,threshold){
    const valid=rows.filter(r=>alertLevel(r,threshold)!=='missing').sort((a,b)=>a.date.localeCompare(b.date));
    const exceeded=valid.filter(r=>alertLevel(r,threshold)==='exceed');
    const upperOnly=valid.filter(r=>alertLevel(r,threshold)==='watch');
    const peak=valid.reduce((p,r)=>!p||r.mean>p.mean?r:p,null);
    return {exceeded,upperOnly,peak,readyDays:valid.length,complete:rows.length===7&&valid.length===7,
      firstExceed:exceeded[0] || null,firstWatch:upperOnly[0] || null,
      level:exceeded.length?'exceed':upperOnly.length?'watch':rows.length===7&&valid.length===7?'below':'missing'};
  }
  globalThis.LhsForecast=Object.freeze({day,today,triple,createDemoSource,createLiveSource,forSite,series,thresholds,alertLevel,summarize});
})();
