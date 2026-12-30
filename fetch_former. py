"""Collect the Former Ministries tables from every parish website listed in parishes.json."""
import json, sys, time
from datetime import date
from playwright.sync_api import sync_playwright

parishes = json.load(open("parishes.json", encoding="utf-8"))["data"]
try:
    old = json.load(open("former.json", encoding="utf-8"))["parishes"]
except (FileNotFoundError, ValueError, KeyError):
    old = {}

result, failed, empty = dict(old), [], []
sites = [r for r in parishes if (r.get("domain_name") or "").strip()]
if len(sys.argv) > 1:
    sites = sites[: int(sys.argv[1])]

with sync_playwright() as p:
    browser = p.chromium.launch()
    for i, r in enumerate(sites, 1):
        domain = r["domain_name"].strip().removeprefix("https://").removeprefix("http://").strip("/")
        url = f"https://{domain}/FormerMinistries"
        page = browser.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if resp and resp.status >= 400:
                raise RuntimeError(f"HTTP {resp.status}")
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception:
                pass
            try:
                page.wait_for_selector("table td", timeout=5000)
            except Exception:
                pass
            tables = page.eval_on_selector_all(
                "table",
                "ts => ts.map(t => [...t.rows].map(r => [...r.cells].map(c => c.innerText.trim())))"
                ".filter(t => t.length > 1)")
            if tables:
                result[r["parish_id"]] = {"name": r["parish_name"], "place": r["parish_place"],
                                          "url": url, "fetched": date.today().isoformat(), "tables": tables}
            else:
                empty.append(domain)   # any earlier copy is kept
        except Exception as e:
            failed.append(f"{domain}: {str(e).splitlines()[0]}")
        finally:
            page.close()
        print(f"{i}/{len(sites)} {domain}", flush=True)
        time.sleep(1)   # go gently on the parish servers
    browser.close()

with open("former.json", "w", encoding="utf-8") as f:
    json.dump({"updated": date.today().isoformat(), "parishes": result}, f, ensure_ascii=False, indent=1)

print(f"\nSaved: {len(result)} | no table found: {len(empty)} | failed: {len(failed)}")
print("No table:", *empty, sep="\n  ")
print("Failed:", *failed, sep="\n  ")
