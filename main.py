import asyncio, json, os, re, time
from datetime import datetime
from typing import Any
import httpx
from fastapi import FastAPI
from fastapi.responses import FileResponse, StreamingResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

BASE = "https://cdn.tsetmc.com/api"
HEADERS = {"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36","Accept":"application/json, text/plain, */*","Referer":"https://www.tsetmc.com/"}
app = FastAPI(title="Shkar Bourse")
_sem = asyncio.Semaphore(8)

@app.get("/")
async def home():
    return FileResponse("index.html")

async def get_json(client, url, params=None):
    async with _sem:
        r = await client.get(url, params=params, timeout=35)
        r.raise_for_status()
        return r.json()

def unwrap(obj, *keys):
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and obj[k] is not None:
                return obj[k]
    return obj if isinstance(obj, list) else []

def pick(d, *keys, default=None):
    if not isinstance(d, dict): return default
    for k in keys:
        if d.get(k) is not None: return d[k]
    return default

def instrument_fields(row):
    if not isinstance(row, dict): return None
    inst = row.get("instrument") if isinstance(row.get("instrument"), dict) else {}
    code = pick(row, "insCode", "inscode", default=pick(inst, "insCode", "inscode"))
    symbol = pick(row, "lVal18AFC", "symbol", "symbolName", default=pick(inst, "lVal18AFC", "symbol", "symbolName"))
    if not code or not symbol: return None
    return {"code":str(code), "symbol":str(symbol).strip(), "raw":row}

async def load_universe(client):
    # Bulk market-watch endpoint; fallback to the instrument search endpoint.
    params = [("market","0"),("withBestLimits","false"),("hEven","0"),("RefID","0")]
    for i in range(9): params.append((f"paperTypes[{i}]", str(i+1)))
    found=[]
    try:
        obj = await get_json(client, f"{BASE}/ClosingPrice/GetMarketWatch", params=params)
        rows = unwrap(obj, "marketwatch", "marketWatch", "data")
        found.extend(x for x in (instrument_fields(r) for r in rows) if x)
    except Exception:
        pass
    # On holidays or when market-watch is empty, try the instrument directory too.
    try:
        obj = await get_json(client, f"{BASE}/Instrument/GetInstrumentSearch/")
        rows = unwrap(obj, "instrumentSearch", "data", "instruments")
        found.extend(x for x in (instrument_fields(r) for r in rows) if x)
    except Exception:
        pass
    found=dedupe(found)
    if not found: raise RuntimeError("فهرست نمادها از TSETMC دریافت نشد؛ سرویس ممکن است محدود یا موقتاً قطع باشد.")
    return found

def dedupe(items):
    seen=set(); out=[]
    for x in items:
        if x["code"] not in seen:
            seen.add(x["code"]); out.append(x)
    return out

async def load_history(client, ins):
    # Request a bounded recent window (0 means all history; 90 daily rows are enough for this scanner).
    obj = await get_json(client, f"{BASE}/ClosingPrice/GetClosingPriceDailyList/{ins['code']}/90")
    rows = unwrap(obj, "closingPriceDaily", "closingPriceDailyList", "data")
    out=[]
    for r in rows if isinstance(rows,list) else []:
        try:
            close=float(pick(r,"pClosing","pclosing","close",default=0) or 0)
            vol=float(pick(r,"qTotTran5J","qTotTran","volume",default=0) or 0)
            date=int(pick(r,"dEven","deven","date",default=0) or 0)
            if close>0: out.append({"d":date,"c":close,"v":vol})
        except (ValueError,TypeError): continue
    out.sort(key=lambda x:x["d"])
    return out

def ema(a, p):
    k=2/(p+1); out=[]
    for i,v in enumerate(a): out.append(v if i==0 else v*k+out[-1]*(1-k))
    return out

def rsi(a, p=14):
    if len(a)<=p: return 50.0
    gains=[]; losses=[]
    for i in range(len(a)-p,len(a)):
        d=a[i]-a[i-1]; gains.append(max(d,0)); losses.append(max(-d,0))
    avg_g=sum(gains)/p; avg_l=sum(losses)/p
    return 100.0 if avg_l==0 else 100-100/(1+avg_g/avg_l)

def analyze(symbol, s):
    if len(s)<30: return None
    c=[x["c"] for x in s]; v=[x["v"] for x in s]; last=c[-1]
    R=rsi(c); e12=ema(c,12); e26=ema(c,26); m=[a-b for a,b in zip(e12,e26)]; sig=ema(m,9); h=[a-b for a,b in zip(m,sig)]
    avg=lambda a: sum(a)/len(a) if a else 0
    v5=avg(v[-5:]); v20=avg(v[-20:])
    tight=(max(c[-10:])-min(c[-10:]))/last*100 if last else 100
    low60=min(c[-60:]); recent_low=min(c[-10:]); older_low=min(c[-20:-10])
    compressed=tight<7; dry=v5<v20*.8 if v20 else False; higher=recent_low>=older_low*.995
    improve=h[-1]>h[-3]; near=last<low60*1.12
    breakout=last>max(c[-20:-1]) and v20>0 and v5>v20*1.25
    score=0; why=[]
    if R<38: score+=18; why.append("RSI پایین")
    elif R<48: score+=10; why.append("RSI در محدوده پایین")
    if compressed: score+=20; why.append("فشردگی قیمت")
    if dry: score+=15; why.append("خشک‌شدن حجم")
    if higher: score+=12; why.append("حفظ کف")
    if improve: score+=15; why.append("بهبود MACD")
    if near: score+=10; why.append("نزدیک کف ۶۰روزه")
    if breakout: score+=25; why.append("شکست همراه حجم")
    if score < 25: return None
    cat="breakout" if breakout else ("gold" if compressed and dry and (R<48 or improve) else "early")
    return {"symbol":symbol,"last":last,"rsi":round(R,1),"macd":"مثبت" if h[-1]>0 else "منفی","compression":round(tight,1),"score":min(score,100),"why":"، ".join(why) or "شرایط اولیه محدود","category":cat,"last_date":s[-1]["d"],"rows":len(s)}


@app.get("/style.css")
async def css(): return FileResponse("style.css", media_type="text/css")

@app.get("/app.js")
async def js(): return FileResponse("app.js", media_type="application/javascript")

@app.get("/manifest.json")
async def manifest(): return FileResponse("manifest.json", media_type="application/manifest+json")

@app.get("/sw.js")
async def sw(): return FileResponse("sw.js", media_type="application/javascript")

@app.get("/api/health")
async def health():
    return {"ok":True,"service":"shkar-bourse","source":"TSETMC CDN"}

@app.get("/api/scan")
async def scan():
    async def stream():
        started=time.time()
        yield json.dumps({"type":"status","message":"در حال دریافت فهرست نمادهای بازار از TSETMC…"},ensure_ascii=False)+"\n"
        try:
            async with httpx.AsyncClient(headers=HEADERS, follow_redirects=True) as client:
                universe=await load_universe(client)
                yield json.dumps({"type":"universe","total":len(universe),"message":f"فهرست {len(universe)} نماد دریافت شد؛ تحلیل شروع شد."},ensure_ascii=False)+"\n"
                queue=asyncio.Queue()
                async def worker(ins):
                    try:
                        hist=await load_history(client,ins)
                        result=analyze(ins["symbol"],hist)
                        if result: await queue.put({"type":"result","item":result})
                        else: await queue.put({"type":"skip","symbol":ins["symbol"]})
                    except Exception as e:
                        await queue.put({"type":"error","symbol":ins["symbol"],"message":str(e)[:160]})
                    finally: await queue.put({"type":"done"})
                tasks=[asyncio.create_task(worker(x)) for x in universe]
                done=0; got=0; errors=0
                while done<len(tasks):
                    msg=await queue.get()
                    if msg["type"]=="done": done+=1
                    elif msg["type"]=="result": got+=1
                    elif msg["type"]=="error": errors+=1
                    yield json.dumps({**msg,"completed":done,"total":len(tasks),"analyzed":got,"errors":errors},ensure_ascii=False)+"\n"
                await asyncio.gather(*tasks,return_exceptions=True)
                yield json.dumps({"type":"complete","total":len(universe),"analyzed":got,"errors":errors,"elapsed":round(time.time()-started,1)},ensure_ascii=False)+"\n"
        except Exception as e:
            yield json.dumps({"type":"fatal","message":str(e)},ensure_ascii=False)+"\n"
    return StreamingResponse(stream(),media_type="application/x-ndjson",headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no"})

if __name__=="__main__":
    import uvicorn
    uvicorn.run("main:app",host="0.0.0.0",port=int(os.getenv("PORT","8000")))
