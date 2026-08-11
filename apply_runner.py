#!/usr/bin/env python3
"""Apply runner: reads a python file with BATCH2-style list [{vid,name,ans,letter}], applies sequentially with pauses."""
import asyncio, json, random, sys, importlib.util

from cdp_hh import CDP, get_page_ws
from hh_pipeline import pick_resume

WORK_TAB = "9EE47C7229211B13D6BC81708893D776"


def load_items(path, var="BATCH2"):
    spec = importlib.util.spec_from_file_location("items_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return getattr(mod, var)


async def do_apply(c, item):
    vid, name = item["vid"], item["name"]
    res = {"vid": vid, "name": name}
    await c.nav(f"https://hh.ru/vacancy/{vid}")
    await c.wait_ready(10)
    t = await c.eval("(document.body.innerText||'').replace(/\\u00a0/g,' ')")
    if "Вы откликнулись" in t:
        res["status"] = "already_applied"
        return res
    href = await c.eval("""(function(){const a=[...document.querySelectorAll('a')].find(a=>a.href&&a.href.includes('vacancy_response'));return a?a.href:null;})()""")
    if not href:
        res["status"] = "no_link"
        return res
    await c.nav(href)
    await c.wait_ready(12)
    res["resume"] = await pick_resume(c)

    # employer question textareas (exclude the letter field)
    ans = item.get("ans") or []
    await c.eval("window.__ans=" + json.dumps(ans, ensure_ascii=False))
    await c.eval("window.__letter=" + json.dumps(item["letter"], ensure_ascii=False))
    n_q = await c.eval("""
(function(){
  const setter=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;
  const tas=[...document.querySelectorAll('textarea')].filter(t=>t.getAttribute('data-qa')!=='vacancy-response-popup-form-letter-input');
  tas.slice(0,window.__ans.length).forEach((ta,i)=>{
    setter.call(ta,window.__ans[i]);
    ta.dispatchEvent(new Event('input',{bubbles:true}));
    ta.dispatchEvent(new Event('change',{bubbles:true}));
  });
  return tas.length;
})()""")
    res["q_fields"] = n_q
    res["q_answers"] = len(ans)

    # cover letter
    await c.eval("""
(function(){
  if(document.querySelector('[data-qa="vacancy-response-popup-form-letter-input"]')) return;
  const t=document.querySelector('[data-qa="vacancy-response-letter-toggle"]');
  if(t){ const c=t.querySelector('a,button,[role="button"]')||t; c.click(); }
})()""")
    await asyncio.sleep(2)
    fill = await c.eval("""
(function(){
  const setter=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;
  let ta=document.querySelector('[data-qa="vacancy-response-popup-form-letter-input"]');
  if(!ta){ const tas=[...document.querySelectorAll('textarea')]; ta=tas[tas.length-1]; }
  if(!ta) return {ok:false};
  setter.call(ta, window.__letter);
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  ta.dispatchEvent(new Event('change',{bubbles:true}));
  return {ok:true,len:ta.value.length};
})()""")
    res["letter_ok"] = bool((fill or {}).get("ok"))
    await asyncio.sleep(1)

    res["empty_left"] = await c.eval("""(function(){const tas=[...document.querySelectorAll('textarea')];return tas.filter(t=>!(t.value||'').trim()).length;})()""")

    sub = await c.eval("""
(function(){
  const btn=document.querySelector('[data-qa="vacancy-response-submit-popup"]')
        ||[...document.querySelectorAll('button')].find(b=>(b.textContent||'').trim()==='Откликнуться');
  if(!btn||btn.disabled) return {ok:false};
  btn.click(); return {ok:true};
})()""")
    res["submit"] = bool((sub or {}).get("ok"))
    await asyncio.sleep(6)

    # verify (fresh CDP page read)
    await c.nav(f"https://hh.ru/vacancy/{vid}")
    await c.wait_ready(10)
    t2 = await c.eval("(document.body.innerText||'').replace(/\\u00a0/g,' ')")
    res["applied"] = "Вы откликнулись" in t2
    return res


async def go():
    items = load_items(sys.argv[1])
    only = sys.argv[2].split(",") if len(sys.argv) > 2 else None  # vids filter
    if only:
        items = [i for i in items if i["vid"] in only]
    for idx, item in enumerate(items):
        try:
            page = await get_page_ws(WORK_TAB)
            async with CDP(page["webSocketDebuggerUrl"]) as c:
                r = await do_apply(c, item)
        except Exception as e:
            r = {"vid": item["vid"], "name": item["name"], "status": f"error:{e.__class__.__name__}"}
        print(json.dumps(r, ensure_ascii=False), flush=True)
        if idx < len(items) - 1:
            d = random.randint(75, 110)
            print(f"...human delay {d}s...", flush=True)
            await asyncio.sleep(d)


asyncio.run(go())
