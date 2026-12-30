"""Collect former ministries from every parish website listed in parishes.json."""
import json, sys, time
from datetime import date
from playwright.sync_api import sync_playwright

def dmy(s):
    try:
        return date.fromisoformat(str(s)[:10]).strftime("%d-%m-%Y")
    except ValueError:
        return ""

def photo_url(path):
    path = (path or "").strip()
    if not path or path.startswith("http"):
        return path
    return "https://myparish.archeparchybookkeeping.org/" + path.removeprefix("./").lstrip("/")

def newest_first(rows):
    return sorted(rows, key=lambda x: str(x.get("join_date") or ""), reverse=True)

def keep_history(old, new):
    """Add back earlier rows that have disappeared from the website, so nothing collected is lost."""
    if not old:
        return new
    seen = {(r[0], r[2]) for r in new["tables"][0][1:]}
    both = list(zip(new["tables"][0][1:], new["photos"]))
    pics = old.get("photos") or []
    both += [(r, pics[i] if i < len(pics) else "") for i, r in enumerate(old["tables"][0][1:]) if (r[0], r[2]) not in seen]
    both.sort(key=lambda b: b[0][2].split("-")[::-1], reverse=True)
    new["tables"] = [[new["tables"][0][0]] + [r for r, _ in both]]
    new["photos"] = [p for _, p in both]
    return new

def table(rows):
    out = [["Name", "Designation", "From", "To"]]
    for x in rows:   # phone numbers and addresses are deliberately not saved
        out.append([(x.get("name") or "").strip(), (x.get("priest_type") or "").strip(),
                    dmy(x.get("join_date")), dmy(x.get("date_of_leaving"))])
    return out

parishes = json.load(open("parishes.json", encoding="utf-8"))["data"]
try:
    old = json.load(open("former.json", encoding="utf-8"))["parishes"]
except (FileNotFoundError, ValueError, KeyError):
    old = {}

result, failed, empty, saved = dict(old), [], [], 0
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
            with page.expect_response(lambda x: x.url.split("?")[0].endswith("/former_priests"), timeout=45000) as info:
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
            rows = info.value.json().get("former_priest") or []
            if rows:
                result[r["parish_id"]] = {"name": r["parish_name"], "place": r["parish_place"], "url": url,
                                          "fetched": date.today().isoformat(), "tables": [table(newest_first(rows))],
                                          "photos": [photo_url(x.get("photo")) for x in newest_first(rows)]}
                result[r["parish_id"]] = keep_history(old.get(r["parish_id"]), result[r["parish_id"]])
                saved += 1
            else:
                empty.append(domain)
            print(f"{i}/{len(sites)} {domain}: {len(rows)}", flush=True)
        except Exception as e:
            failed.append(f"{domain}: {str(e).splitlines()[0]}")
            print(f"{i}/{len(sites)} {domain}: failed", flush=True)
        finally:
            page.close()
        time.sleep(1)   # go gently on the parish servers
    browser.close()

with open("former.json", "w", encoding="utf-8") as f:
    json.dump({"updated": date.today().isoformat(), "parishes": result}, f, ensure_ascii=False, indent=1)

print(f"\nFetched: {saved} | no former priests listed: {len(empty)} | failed: {len(failed)}")
print("Failed:", *failed, sep="\n  ")
if sites and not saved:
    sys.exit("Nothing was collected, so this run is marked as failed.")
