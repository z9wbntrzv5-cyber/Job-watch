"""Writes the dashboard (docs/index.html), JOBS.md and data/jobs.csv."""
from __future__ import annotations

import csv
import json
from pathlib import Path


def _md_escape(s: str) -> str:
    return (s or "").replace("|", "/").replace("\n", " ")


def write_markdown(path: Path, jobs: list[dict], health: list[dict], last_run: str,
                   max_h: float) -> None:
    active = [j for j in jobs if j["active"]]
    active.sort(key=lambda j: (not j["geo"].get("ski_friendly", False), -_ts(j["first_seen"])))
    lines = [f"# Control-room job watch\n",
             f"Last run: {last_run} UTC. {len(active)} open jobs, "
             f"{sum(1 for j in active if j['geo'].get('ski_friendly'))} within {max_h:g} h of a "
             f"ski area. Ski-friendly jobs are listed first.\n",
             "| Ski | Job | Employer | Location | Pay | NERC cert | Nearest ski area | First seen |",
             "|---|---|---|---|---|---|---|---|"]
    for j in active:
        g = j["geo"]
        ski = f"~{g['ski_hours']} h" if "ski_hours" in g else "?"
        mark = "⛷️ " if g.get("ski_friendly") else ""
        lines.append(f"| {mark}{ski} | [{_md_escape(j['title'])}]({j['url']}) | "
                     f"{_md_escape(j['employer'])} | {_md_escape(j.get('location', ''))} | "
                     f"{_md_escape(j.get('pay') or '')} | "
                     f"{_md_escape((j.get('cert') or {}).get('label', ''))} | "
                     f"{_md_escape(g.get('nearest_ski', ''))}"
                     f"{' (' + g['nearest_size'] + ')' if g.get('nearest_size') else ''} | "
                     f"{j['first_seen'][:10]} |")
    bad = [h for h in health if h["status"] == "error"]
    if bad:
        lines += ["\n## Sources that need a look\n", "| Source | Status | Detail |", "|---|---|---|"]
        lines += [f"| {_md_escape(h['name'])} | {h['status']} | {_md_escape(h.get('error', ''))[:160]} |"
                  for h in bad]
    path.write_text("\n".join(lines) + "\n")


def _ts(s: str) -> float:
    from datetime import datetime
    try:
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def write_csv(path: Path, jobs: list[dict]) -> None:
    cols = ["active", "first_seen", "last_seen", "employer", "title", "location", "pay",
            "pay_min_per_year", "pay_max_per_year", "nerc_cert", "ski_friendly", "ski_hours",
            "nearest_ski", "hours_to_medium_plus", "hours_to_large_plus", "hours_to_xl",
            "url", "posted", "source"]
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for j in sorted(jobs, key=lambda j: j["first_seen"], reverse=True):
            g = j["geo"]
            w.writerow([j["active"], j["first_seen"][:16], j["last_seen"][:16], j["employer"],
                        j["title"], j.get("location", ""), j.get("pay", ""), j.get("pay_min") or "",
                        j.get("pay_max") or "", (j.get("cert") or {}).get("label", ""),
                        g.get("ski_friendly", ""), g.get("ski_hours", ""), g.get("nearest_ski", ""),
                        *[(g.get("by_size") or {}).get(t, {}).get("hours", "") for t in ("M", "L", "XL")],
                        j["url"],
                        j.get("posted", ""), j.get("source", "")])


def write_dashboard(path: Path, jobs: list[dict], health: list[dict], last_run: str,
                    max_h: float, min_size: str = "S") -> None:
    slim = [{k: j.get(k) for k in ("id", "title", "employer", "location", "url", "posted",
                                   "first_seen", "last_seen", "active", "geo", "matched",
                                   "pay", "pay_min", "pay_max", "cert")}
            for j in jobs]
    payload = json.dumps({"jobs": slim, "health": health, "last_run": last_run,
                          "max_h": max_h, "min_size": min_size}).replace("</", "<\\/")
    path.write_text(TEMPLATE.replace("__DATA__", payload))


TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>Control-room job watch</title>
<style>
:root{--bg:#f6f7f9;--card:#fff;--ink:#1b1f24;--muted:#5b6470;--line:#e3e6ea;--ski:#1d6fb8;--skibg:#e6f0fa;
--new:#127a3e;--newbg:#e5f5ec;--warn:#9a5b00;--warnbg:#fff3df;--bad:#b42318;--badbg:#fde8e7}
@media (prefers-color-scheme:dark){:root{--bg:#121417;--card:#1b1e22;--ink:#e8eaed;--muted:#9aa3ad;--line:#2c3137;
--skibg:#16304a;--ski:#7db8f0;--newbg:#123222;--new:#6fd39a;--warnbg:#3a2a10;--warn:#f0b35a;--badbg:#3d1614;--bad:#f39b93}}
*{box-sizing:border-box}body{margin:0;font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;background:var(--bg);color:var(--ink)}
header{padding:20px 20px 8px;max-width:1100px;margin:auto}h1{font-size:22px;margin:0 0 4px}
.sub{color:var(--muted);font-size:13px}main{max-width:1100px;margin:auto;padding:0 20px 40px}
.stats{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 14px;min-width:130px}
.stat b{display:block;font-size:22px}.stat span{color:var(--muted);font-size:12px}
.tabs{display:flex;gap:4px;border-bottom:1px solid var(--line);margin:14px 0}
.tabs button{background:none;border:0;padding:8px 14px;font:inherit;color:var(--muted);cursor:pointer;border-bottom:2px solid transparent}
.tabs button.on{color:var(--ink);border-color:var(--ski);font-weight:600}
.filters{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center;background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:12px}
.filters label{font-size:13px;color:var(--muted);display:flex;align-items:center;gap:6px}
input[type=search],select{font:inherit;padding:6px 8px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--ink)}
input[type=search]{min-width:220px}
.job{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-bottom:8px;display:grid;grid-template-columns:1fr auto;gap:4px 14px}
.job a{color:inherit;font-weight:600;text-decoration:none}.job a:hover{text-decoration:underline}
.meta{color:var(--muted);font-size:13px}.right{text-align:right;font-size:13px;color:var(--muted);white-space:nowrap}
.pill{display:inline-block;font-size:12px;padding:1px 8px;border-radius:10px;margin-right:6px;font-weight:600}
.ski{background:var(--skibg);color:var(--ski)}.new{background:var(--newbg);color:var(--new)}
.closed{background:var(--badbg);color:var(--bad)}.pay{background:var(--newbg);color:var(--new);font-weight:600}.unk{background:var(--warnbg);color:var(--warn)}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden;font-size:13px}
th,td{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}th{color:var(--muted);font-weight:600}
.empty{color:var(--muted);padding:30px;text-align:center}
@media (max-width:640px){.job{grid-template-columns:1fr}.right{text-align:left}}
</style></head><body>
<header><h1>Control-room job watch</h1>
<div class="sub" id="sub"></div></header>
<main>
<div class="stats" id="stats"></div>
<div class="tabs"><button class="on" data-t="jobs">Jobs</button><button data-t="health">Source health</button></div>
<section id="jobs">
<div class="filters">
<input type="search" id="q" placeholder="Search title, employer, place…">
<label><input type="checkbox" id="skiOnly"> Ski-friendly only</label>
<label>Mountain size <select id="size"><option value="S">Any (S+)</option><option value="M">Medium+</option><option value="L">Large+</option><option value="XL">XL only</option></select></label>
<label>Max drive <input type="range" id="hrs" min="0.5" max="6" step="0.5"> <span id="hrsv"></span> h</label>
<label>Seen in <select id="age"><option value="0">any time</option><option value="1">last 24 h</option><option value="7">last 7 days</option><option value="30">last 30 days</option></select></label>
<label><input type="checkbox" id="showClosed"> Show closed</label>
<label>Min pay <select id="minPay"><option value="0">any</option><option value="60000">$60k/yr</option><option value="80000">$80k/yr</option><option value="100000">$100k/yr</option><option value="120000">$120k/yr</option><option value="140000">$140k/yr</option></select></label>
<label><input type="checkbox" id="payKnown"> Pay listed only</label>
<label>NERC cert <select id="cert"><option value="any">any</option><option value="nocert">No cert needed to apply</option><option value="required">Cert required</option><option value="unknown">Not mentioned</option></select></label>
<label>Sort <select id="sort"><option value="new">Newest first</option><option value="ski">Closest to skiing</option><option value="pay">Highest pay</option><option value="emp">Employer</option></select></label>
</div>
<div id="list"></div></section>
<section id="health" hidden><p class="sub">Each employer board checked on the last run. "error" or a long run of zero jobs usually means the board moved: fix its entry in <code>config/employers.yml</code>.</p><div id="htable"></div></section>
</main>
<script>
const D=__DATA__;
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const now=Date.now(), day=864e5;
let st={q:"",skiOnly:false,hrs:D.max_h,age:0,showClosed:false,sort:"new",minPay:0,payKnown:false,size:D.min_size||"S",cert:"any"};
const SIZE={S:"Small",M:"Medium",L:"Large",XL:"XL"};
function skiOf(j){const g=j.geo||{};const b=(g.by_size||{})[st.size];
 if(b)return {h:b.hours,name:b.name,size:b.size};
 return st.size==="S"&&g.ski_hours!=null?{h:g.ski_hours,name:g.nearest_ski,size:g.nearest_size||""}:null}
const certOf=j=>((j.cert||{}).status||"");
try{Object.assign(st,JSON.parse(localStorage.getItem("jw")||"{}"))}catch(e){}
function save(){try{localStorage.setItem("jw",JSON.stringify(st))}catch(e){}}
const ago=t=>{const m=(now-new Date(t+"Z"))/6e4;return m<2?"just now":m<60?Math.round(m)+" min ago":m<1440?Math.round(m/60)+" h ago":Math.round(m/1440)+" d ago"};
function render(){
 const act=D.jobs.filter(j=>j.active), ski=act.filter(j=>{const s=skiOf(j);return s&&s.h<=st.hrs}), wk=act.filter(j=>now-new Date(j.first_seen+"Z")<7*day);
 $("stats").innerHTML=`<div class="stat"><b>${act.length}</b><span>open jobs</span></div><div class="stat"><b>${act.filter(j=>j.pay).length}</b><span>with pay listed</span></div><div class="stat"><b>${ski.length}</b><span>within ${st.hrs} h of a ${st.size==="S"?"ski area":SIZE[st.size]+(st.size==="XL"?"":"+")+" mountain"}</span></div><div class="stat"><b>${act.filter(j=>["obtain","trainee","preferred"].includes(certOf(j))).length}</b><span>no NERC cert needed to apply</span></div><div class="stat"><b>${wk.length}</b><span>new this week</span></div><div class="stat"><b>${D.health.filter(h=>h.status==="ok").length}/${D.health.length}</b><span>boards read OK</span></div>`;
 const q=st.q.toLowerCase();
 let L=D.jobs.filter(j=>(st.showClosed||j.active)
  &&(!q||(j.title+" "+j.employer+" "+(j.location||"")+" "+((j.geo||{}).nearest_ski||"")).toLowerCase().includes(q))
  &&(!st.skiOnly||(skiOf(j)&&skiOf(j).h<=st.hrs))
  &&(st.cert==="any"||(st.cert==="nocert"&&["obtain","trainee","preferred"].includes(certOf(j)))||(st.cert==="required"&&certOf(j)==="required")||(st.cert==="unknown"&&!certOf(j)))
  &&(!+st.age||now-new Date(j.first_seen+"Z")<st.age*day)
  &&(!st.payKnown||j.pay)
  &&(!+st.minPay||j.pay_max==null||j.pay_max>=+st.minPay));
 const sk=j=>(skiOf(j)||{h:99}).h;
 L.sort(st.sort==="ski"?(a,b)=>sk(a)-sk(b):st.sort==="emp"?(a,b)=>a.employer.localeCompare(b.employer):st.sort==="pay"?(a,b)=>(b.pay_max||0)-(a.pay_max||0):(a,b)=>b.first_seen.localeCompare(a.first_seen));
 $("list").innerHTML=L.length?L.map(j=>{const g=j.geo||{};const isNew=now-new Date(j.first_seen+"Z")<3*day;
  const s=skiOf(j);
  const skiP=s?`<span class="pill ${s.h<=st.hrs?"ski":"unk"}" title="${esc(["S","M","L","XL"].filter(t=>(g.by_size||{})[t]).map(t=>SIZE[t]+"+: ~"+g.by_size[t].hours+" h, "+g.by_size[t].name).join("\n"))}">~${s.h} h to ${esc(s.name)}${s.size?" · "+SIZE[s.size]:""}</span>`:`<span class="pill unk">location not recognized</span>`;
  const c=j.cert||{};const certP=c.label?`<span class="pill ${c.status==="required"?"unk":"new"}">${esc(c.label)}</span>`:"";
  return `<div class="job"><div>${isNew?'<span class="pill new">new</span>':""}${j.active?"":'<span class="pill closed">closed</span>'}<a href="${esc(j.url)}" target="_blank" rel="noopener">${esc(j.title)}</a>
  <div class="meta">${esc(j.employer)} · ${esc(j.location||"location not listed")}</div>
  ${j.pay||certP?`<div class="meta">${j.pay?`<span class="pill pay">${esc(j.pay)}</span>`:""}${certP}</div>`:""}<div class="meta">${skiP}</div></div>
  <div class="right">first seen ${ago(j.first_seen)}${j.posted?"<br>"+esc(j.posted):""}</div></div>`}).join(""):'<div class="empty">No jobs match these filters.</div>';
 $("htable").innerHTML=`<table><tr><th>Board</th><th>Status</th><th>Jobs read</th><th>Matched</th><th>Last OK</th><th>Detail</th></tr>${D.health.map(h=>`<tr><td>${esc(h.name)}<br><span class="meta">${esc(h.type)}</span></td><td><span class="pill ${h.status==="ok"?"new":(h.status==="skipped"||h.status==="not found")?"unk":"closed"}">${esc(h.status)}</span></td><td>${h.fetched??""}</td><td>${h.matched??""}</td><td>${esc((h.last_ok||"").slice(0,10))}</td><td class="meta">${esc(h.error||h.resolved||"")}</td></tr>`).join("")}</table>`;
}
$("sub").textContent="Last checked "+ago(D.last_run)+" ("+D.last_run.slice(0,16).replace("T"," ")+" UTC)";
for(const [id,k,ev] of [["q","q","input"],["skiOnly","skiOnly","change"],["hrs","hrs","input"],["age","age","change"],["showClosed","showClosed","change"],["sort","sort","change"],["minPay","minPay","change"],["payKnown","payKnown","change"],["size","size","change"],["cert","cert","change"]]){
 const el=$(id); if(el.type==="checkbox")el.checked=st[k];else el.value=st[k];
 el.addEventListener(ev,()=>{st[k]=el.type==="checkbox"?el.checked:(el.type==="range"?+el.value:el.value);$("hrsv").textContent=st.hrs;save();render()});}
$("hrsv").textContent=st.hrs;
document.querySelectorAll(".tabs button").forEach(b=>b.onclick=()=>{document.querySelectorAll(".tabs button").forEach(x=>x.classList.toggle("on",x===b));$("jobs").hidden=b.dataset.t!=="jobs";$("health").hidden=b.dataset.t!=="health"});
render();
</script></body></html>
"""
