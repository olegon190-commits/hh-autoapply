#!/usr/bin/env python3
"""HH.ru apply pipeline: harvest remote listings -> screen vacancies -> apply with resume 'Редактор-Копирайтер'."""
import asyncio, json, random, sys, urllib.parse
from cdp_hh import CDP, get_page_ws

SEARCH_TAB = "6DEA8A8AA8A5013E1DCAD5718C71648D"
WORK_TAB = "9EE47C7229211B13D6BC81708893D776"

HARVEST_EXPR = r"""
(function(){
  const seen=new Set(); const out=[];
  const links=[...document.querySelectorAll('a[data-qa="serp-item__title"]')];
  for(const a of links){
    const h=a.href; if(!h.includes('/vacancy/')||seen.has(h)) continue; seen.add(h);
    let el=a, block='';
    for(let i=0;i<12 && el;i++){ el=el.parentElement; if(!el) break; const t=el.innerText||''; if(t.includes('Откликнуться')){ block=t; break; } }
    out.push({t:(a.textContent||'').trim(), h:h.split('?')[0], remote: /удал[её]н/i.test(block), block:block.slice(0,300)});
  }
  return out;
})()
"""

VAC_EXPR = r"""
(function(){
  const lines=(document.body.innerText||'').split('\n').map(s=>s.trim()).filter(s=>s);
  const fmt=(lines.find(l=>l.includes('Формат работы'))||'');
  const sal=(lines.slice(0,25).find(l=>l.includes('₽')||l.includes('$'))||'');
  let s=lines.findIndex(l=>l==='Откликнуться'); if(s<0) s=0;
  const resp=[...document.querySelectorAll('a,button')].map(b=>b.href||'').find(h=>h.includes('vacancy_response'))||'';
  return {title:lines[8]||'', fmt, sal, body:lines.slice(s,s+70).join('\n'), resp, applied: lines.includes('Вы откликнулись')};
})()
"""


async def harvest(cdp, queries, pages=3):
    items, seen = [], set()
    for q in queries:
        for p in range(pages):
            url = (f"https://hh.ru/search/vacancy?text={urllib.parse.quote(q)}"
                   f"&work_format=remote&order_by=publication_time&page={p}")
            await cdp.nav(url)
            await cdp.wait_ready(12)
            r = await cdp.eval(HARVEST_EXPR) or []
            for x in r:
                if x["h"] not in seen:
                    seen.add(x["h"])
                    x["q"] = q
                    items.append(x)
    return items


async def screen(cdp, href):
    await cdp.nav(href)
    await cdp.wait_ready(10)
    return await cdp.eval(VAC_EXPR)


async def pick_resume(cdp):
    """Open resume dropdown, click 'Редактор-Копирайтер'."""
    cur = await cdp.eval("(document.querySelector('[data-qa=\"resume-title\"]')||{}).textContent||''")
    cur = (cur or "").strip()
    if "Редактор-Копирайтер" in cur:
        return cur
    await cdp.eval("""
(function(){
  const el=document.querySelector('[data-qa="resume-title"]');
  const w=el?el.closest('div,button,a'):null; if(w) w.click();
})()""")
    await asyncio.sleep(2)
    await cdp.eval("""
(function(){
  const els=[...document.querySelectorAll('[data-qa="resume-title"]')];
  for(const el of els){ if((el.textContent||'').includes('Редактор-Копирайтер')){ el.click(); break; } }
})()""")
    await asyncio.sleep(2)
    cur = await cdp.eval("(document.querySelector('[data-qa=\"resume-title\"]')||{}).textContent||''")
    return (cur or "").strip()


async def apply(cdp, resp_url, letter):
    for _ in range(3):
        try:
            return await _apply_once(cdp, resp_url, letter)
        except Exception as e:
            if _ == 2:
                raise
            print(f"apply retry ({e.__class__.__name__})")
            await asyncio.sleep(3)


async def _apply_once(cdp, resp_url, letter):
    await cdp.nav(resp_url)
    await cdp.wait_ready(12)
    used_resume = await pick_resume(cdp)
    await cdp.eval("window.__letter = " + json.dumps(letter, ensure_ascii=False))
    # expand letter field if hidden behind toggle
    await cdp.eval("""
(function(){
  if(document.querySelector('[data-qa=\"vacancy-response-popup-form-letter-input\"]')) return;
  if(document.querySelector('textarea')) return;
  const t=document.querySelector('[data-qa=\"vacancy-response-letter-toggle\"]');
  if(t) { const c=t.querySelector('a,button,[role=button]')||t; c.click(); }
})()""")
    await asyncio.sleep(2)
    r = await cdp.eval("""
(function(){
  let ta=document.querySelector('[data-qa=\"vacancy-response-popup-form-letter-input\"]');
  if(!ta){ const tas=[...document.querySelectorAll('textarea')].filter(t=>t.offsetParent!==null||t.getClientRects().length); if(tas.length) ta=tas[tas.length-1]; }
  if(!ta) return {ok:false, err:'no textarea'};
  const setter=Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype,'value').set;
  setter.call(ta, window.__letter);
  ta.dispatchEvent(new Event('input',{bubbles:true}));
  ta.dispatchEvent(new Event('change',{bubbles:true}));
  return {ok:true, len:ta.value.length};
})()""")
    if not (r or {}).get("ok"):
        return {"ok": False, "stage": "letter", "detail": r, "resume": used_resume}
    await asyncio.sleep(1)
    c = await cdp.eval("""
(function(){
  const btn=document.querySelector('[data-qa="vacancy-response-submit-popup"]');
  if(!btn||btn.disabled) return {ok:false};
  btn.click(); return {ok:true};
})()""")
    await asyncio.sleep(5)
    # verify on vacancy page
    txt = await cdp.eval("document.body.innerText||''")
    applied = "Вы откликнулись" in (txt or "")
    return {"ok": bool((c or {}).get("ok")), "applied_marker": applied, "resume": used_resume}


async def main():
    cmd = sys.argv[1]
    if cmd == "harvest":
        queries = sys.argv[2].split("|")
        pages = int(sys.argv[3]) if len(sys.argv) > 3 else 3
        page = await get_page_ws(SEARCH_TAB)
        async with CDP(page["webSocketDebuggerUrl"]) as cdp:
            items = await harvest(cdp, queries, pages)
        print(json.dumps(items, ensure_ascii=False))
    elif cmd == "screen":
        hrefs = sys.argv[2].split("|")
        page = await get_page_ws(WORK_TAB)
        async with CDP(page["webSocketDebuggerUrl"]) as cdp:
            out = []
            for h in hrefs:
                try:
                    v = await screen(cdp, h)
                    v["h"] = h
                except Exception as e:
                    v = {"h": h, "error": str(e)}
                out.append(v)
        print(json.dumps(out, ensure_ascii=False))
    elif cmd == "apply":
        # args: resp_url | letter-file
        resp_url, letter_file = sys.argv[2], sys.argv[3]
        letter = open(letter_file, encoding="utf-8").read()
        page = await get_page_ws(WORK_TAB)
        async with CDP(page["webSocketDebuggerUrl"]) as cdp:
            res = await apply(cdp, resp_url, letter)
        print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
