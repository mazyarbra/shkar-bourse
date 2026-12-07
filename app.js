const $=id=>document.getElementById(id);
let rows=[], active="gold";
const fa=n=>Number(n).toLocaleString("fa-IR",{maximumFractionDigits:1});
function parseCSV(text){
 const lines=text.replace(/^\uFEFF/,"").trim().split(/\r?\n/); if(lines.length<2)throw Error("فایل داده کافی ندارد.");
 const headers=lines[0].split(",").map(x=>x.trim().toLowerCase());
 const required=["symbol","date","close","volume"];
 for(const k of required)if(!headers.includes(k))throw Error("ستون "+k+" در فایل پیدا نشد.");
 return lines.slice(1).map(line=>{const vals=line.split(",");let o={};headers.forEach((h,i)=>o[h]=vals[i]?.trim());["open","high","low","close","volume"].forEach(k=>o[k]=Number(o[k]||o.close));return o;}).filter(x=>x.symbol&&Number.isFinite(x.close)&&x.close>0);
}
function ema(a,p){let k=2/(p+1),out=[];a.forEach((v,i)=>out.push(i? v*k+out[i-1]*(1-k):v));return out}
function rsi(a,p=14){if(a.length<=p)return 50;let up=0,dn=0;for(let i=a.length-p;i<a.length;i++){let d=a[i]-a[i-1];if(d>0)up+=d;else dn-=d}if(!dn)return 100;return 100-100/(1+(up/p)/(dn/p))}
function analyze(symbol,data){
 data.sort((a,b)=>String(a.date).localeCompare(String(b.date)));
 const c=data.map(x=>x.close),v=data.map(x=>x.volume),last=c.at(-1),r=rsi(c);
 if(c.length<25)return null;
 const e12=ema(c,12),e26=ema(c,26),m=e12.map((x,i)=>x-e26[i]),sig=ema(m,9),hist=m.map((x,i)=>x-sig[i]);
 const avg=(a)=>a.reduce((s,x)=>s+x,0)/a.length;
 const v5=avg(v.slice(-5)),v20=avg(v.slice(-20)),range10=(Math.max(...c.slice(-10))-Math.min(...c.slice(-10)))/last*100;
 const priorLow=Math.min(...c.slice(-60,-1)), recentLow=Math.min(...c.slice(-10));
 const compression=range10<7, dry=v5<v20*.8, higherLow=recentLow>priorLow*.99, macdImprove=hist.at(-1)>hist.at(-3), nearLow=last<Math.min(...c.slice(-60))*1.12;
 const breakout=last>Math.max(...c.slice(-20,-1)) && v5>v20*1.25;
 let score=0,why=[];
 if(r<38){score+=18;why.push("RSI پایین")}
 else if(r<48){score+=10;why.push("RSI در محدوده پایین")}
 if(compression){score+=20;why.push("فشردگی قیمت")}
 if(dry){score+=15;why.push("خشک‌شدن حجم")}
 if(higherLow){score+=12;why.push("حفظ کف")}
 if(macdImprove){score+=15;why.push("بهبود MACD")}
 if(nearLow){score+=10;why.push("نزدیک کف ۶۰روزه")}
 if(breakout){score+=25;why.push("شکست همراه حجم")}
 let category=breakout?"breakout":(compression&&dry&&(r<48||macdImprove)?"gold":"early");
 return {symbol,last,r,macd:hist.at(-1),compression:range10,score:Math.min(100,score),why:why.join("، ")||"شرایط کافی دیده نشد",category};
}
function analyzeAll(input){
 const groups={};input.forEach(x=>(groups[x.symbol]??=[]).push(x));
 rows=Object.entries(groups).map(([s,d])=>analyze(s,d)).filter(Boolean).sort((a,b)=>b.score-a.score);
 $("count").textContent=fa(rows.length);$("goldCount").textContent=fa(rows.filter(x=>x.category==="gold").length);$("earlyCount").textContent=fa(rows.filter(x=>x.category==="early").length);$("breakCount").textContent=fa(rows.filter(x=>x.category==="breakout").length);
 render();$("status").textContent=`تحلیل ${fa(rows.length)} نماد تکمیل شد. برای هر نماد حداقل ۲۵ ردیف روزانه لازم است.`;
}
function render(){
 const list=rows.filter(x=>active==="all"||x.category===active);
 $("results").innerHTML=list.length?list.map(x=>`<tr><td><b>${esc(x.symbol)}</b></td><td class="score">${fa(x.score)} از ۱۰۰</td><td>${fa(x.last)}</td><td>${fa(x.r)}</td><td>${x.macd>=0?"مثبت":"منفی"}</td><td>${fa(x.compression)}٪</td><td>${esc(x.why)}</td></tr>`).join(""):`<tr><td colspan="7" class="empty">در این گروه نمادی پیدا نشد.</td></tr>`;
}
function esc(s){return String(s).replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]))}
$("csvFile").addEventListener("change",async e=>{let f=e.target.files[0];if(!f)return;try{analyzeAll(parseCSV(await f.text()))}catch(err){$("status").textContent=err.message}});
document.querySelectorAll(".tab").forEach(b=>b.addEventListener("click",()=>{document.querySelector(".tab.active")?.classList.remove("active");b.classList.add("active");active=b.dataset.tab;render()}));
$("sampleBtn").addEventListener("click",()=>{let sample=[];for(let s=0;s<6;s++){let price=1000+s*300;for(let i=0;i<70;i++){price*=1+(Math.sin(i/5+s)*.004)+(i>45?.0003:-.0002);sample.push({symbol:["نمونه۱","نمونه۲","نمونه۳","نمونه۴","نمونه۵","نمونه۶"][s],date:`2026-${String(1+Math.floor(i/30)).padStart(2,"0")}-${String(1+i%28).padStart(2,"0")}`,open:price,high:price*1.01,low:price*.99,close:price,volume:Math.round(10000+(i>50?3000:10000)*Math.random())})}}analyzeAll(sample);$("status").textContent="داده ساختگی برای آزمایش رابط کاربری است؛ مبنای معامله نیست."});
if("serviceWorker"in navigator)window.addEventListener("load",()=>navigator.serviceWorker.register("./sw.js").catch(()=>{}));