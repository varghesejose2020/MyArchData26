#!/usr/bin/env python3
"""Maintain history.json: a log of every posting each priest has held.

Daily:      python3 build_history.py            (uses priests.json in the current folder)
One-time:   python3 build_history.py --backfill (replays old priests.json commits from git)

The source API only lists CURRENT postings. This script compares each day's data with
history.json: a new posting is added, a posting that disappears is marked as ended.
"""
import json, re, subprocess, sys, datetime, os

HIST = 'history.json'
norm = lambda s: re.sub(r'[^a-z0-9]', '', str(s or '').lower())
tidy = lambda s: re.sub(r'\s+', ' ', str(s or '')).strip()

def pkeys(priests):
    """Stable id per priest. The API has no priest id (and older snapshots lack date of birth),
    so use the normalised name; where several priests share a name, add the last 10 digits of mobile."""
    cnt = {}
    for p in priests:
        cnt[norm(p.get('name'))] = cnt.get(norm(p.get('name')), 0) + 1
    out = []
    for p in priests:
        k = norm(p.get('name'))
        if cnt[k] > 1:
            k += '#' + re.sub(r'\D', '', str(p.get('mobile') or ''))[-10:]
        out.append(k)
    return out

def rkey(m):
    # A real transfer changes the join date. Spelling fixes to a parish name must NOT look like a transfer,
    # so the posting is identified by designation + join date (parish spelling is refreshed in place).
    return norm(m.get('ministry_designation_name')) + '|' + str(m.get('join_date') or '')

def mob(p):
    return [d[-10:] for d in (re.sub(r'\D', '', str(p.get(x) or '')) for x in ('mobile', 'mobile2')) if len(d) >= 8]

def load():
    if os.path.exists(HIST):
        with open(HIST, encoding='utf8') as f:
            h = json.load(f)
        h['priests'] = {e['id']: e for e in h['priests'].values()}        # file is keyed for the website; work by id
        for e in h['priests'].values():
            e['records'] = e.pop('postings')
        return h
    return {'updated': None, 'priests': {}}

def tidy_records(hist):
    """Drop 'past' postings that are really the same post as a current one (same parish + designation) whose
    join date was corrected later. A genuine return to a post starts AFTER the earlier spell ended, so it is kept."""
    for ent in hist['priests'].values():
        recs = ent['records']
        cur = [r for r in recs if r['current']]
        def dup(e):
            if e['current']:
                return False
            return any(c is not e and norm(c['designation']) == norm(e['designation'])
                       and norm(c['parish_name'] + c['parish_place']) == norm(e['parish_name'] + e['parish_place'])
                       and str(c['join_date'] or '') <= str(e['ended_seen'] or '9999') for c in cur)
        recs = [r for r in recs if not dup(r)]
        # Same parish + designation, the second record appearing just as the first disappears = the join date
        # was edited in the directory. Merge into one posting that keeps the newest join date.
        def sameposting(a, b):
            return (norm(a['designation']) == norm(b['designation'])
                    and norm(a['parish_name'] + a['parish_place']) == norm(b['parish_name'] + b['parish_place']))
        def days(a, b):
            return (datetime.date.fromisoformat(str(a)[:10]) - datetime.date.fromisoformat(str(b)[:10])).days
        changed = True
        while changed:
            changed = False
            for a in recs:
                if a['current'] or not a.get('ended_seen'):
                    continue
                for b in recs:
                    if b is a or not sameposting(a, b) or b['first_seen'] is None:
                        continue
                    if 0 <= days(b['first_seen'], a['ended_seen']) <= 3 or 0 <= days(a['ended_seen'], b['first_seen']) <= 3:
                        b['first_seen'] = min(a['first_seen'], b['first_seen'])
                        recs.remove(a); changed = True
                        break
                if changed:
                    break
        # two past records of the identical post that were visible on the same days are one post listed twice
        for a in list(recs):
            for b in recs:
                if (b is not a and a in recs and not a['current'] and not b['current'] and sameposting(a, b)
                        and a.get('ended_seen') and b.get('ended_seen')
                        and str(a['first_seen']) <= str(b['ended_seen']) and str(b['first_seen']) <= str(a['ended_seen'])
                        and str(a['join_date'] or '') <= str(b['join_date'] or '')):
                    b['first_seen'] = min(a['first_seen'], b['first_seen'])
                    recs.remove(a)
        ent['records'] = recs

def apply(hist, priests, day):
    """Fold one day's snapshot (list of priest dicts) into hist."""
    prev_total = sum(1 for v in hist['priests'].values() if any(r['current'] for r in v['records']))
    # safety: a broken/partial API response must not close everyone's postings
    if prev_total and len(priests) < 0.8 * prev_total:
        print(f'SKIP {day}: only {len(priests)} priests vs {prev_total} before (looks like a bad fetch)')
        return False
    seen = set()
    by_mobile = {}
    for k, e in hist['priests'].items():
        for m in e.get('mobiles', []):
            by_mobile.setdefault(m, []).append(k)
    for p, k in zip(priests, pkeys(priests)):
        if k not in hist['priests']:                      # name spelling changed? match on mobile number
            cands = {c for m in mob(p) for c in by_mobile.get(m, []) if c not in seen}
            if len(cands) == 1:
                k = cands.pop()
        seen.add(k)
        ent = hist['priests'].setdefault(k, {'id': k, 'name': tidy(p.get('name')), 'mobiles': [], 'records': []})
        ent['name'] = tidy(p.get('name'))
        if p.get('date_of_birth'):
            ent['uikey'] = f"{p.get('date_of_birth')}|{p.get('date_of_ordination')}"
        ent['mobiles'] = sorted(set(ent.get('mobiles', [])) | set(mob(p)))
        matched = set()
        now = set()
        for m in p.get('current_ministry') or []:
            rk = rkey(m)
            if rk in now:                                 # two roles, same designation and date
                rk += '|' + norm(m.get('parish_name', '') + m.get('parish_place', ''))
            # Same posting if the join date matches AND either the designation or the parish matches,
            # so renamed designations ("Sp. Director") or corrected parish spellings aren't treated as transfers.
            pn = norm(m.get('parish_name', '') + m.get('parish_place', ''))
            dn = norm(m.get('ministry_designation_name'))
            cand = [x for x in ent['records'] if x['key'] not in matched and str(x['join_date'] or '') == str(m.get('join_date') or '')]
            r = (next((x for x in cand if norm(x['designation']) == dn and norm(x['parish_name'] + x['parish_place']) == pn), None)
                 or next((x for x in cand if norm(x['designation']) == dn or norm(x['parish_name'] + x['parish_place']) == pn), None))
            if r is None:
                # Same designation AND same parish but a different join date = the join date was corrected
                # in the directory, not a new posting. Keep one record and take the new date.
                r = next((x for x in ent['records'] if x['current'] and x['key'] not in matched
                          and norm(x['designation']) == dn and norm(x['parish_name'] + x['parish_place']) == pn), None)
                if r is not None:
                    r['join_date'] = m.get('join_date'); r['start'] = m.get('join_date')
            if r is not None:
                rk = r['key']
            else:
                while rk in {x['key'] for x in ent['records']}:
                    rk += '|' + pn
            now.add(rk); matched.add(rk)
            if r is None:
                r = {'key': rk, 'parish_name': tidy(m.get('parish_name')), 'parish_place': tidy(m.get('parish_place')),
                     'designation': tidy(m.get('ministry_designation_name')), 'join_date': m.get('join_date'),
                     'start': m.get('join_date'), 'primary': int(m.get('is_primary_ministry') or 0), 'first_seen': day, 'last_seen': day,
                     'current': True, 'ended_seen': None}
                ent['records'].append(r)
            else:
                r.update(parish_name=tidy(m.get('parish_name')), parish_place=tidy(m.get('parish_place')),
                         designation=tidy(m.get('ministry_designation_name')),
                         last_seen=day, current=True, ended_seen=None, primary=int(m.get('is_primary_ministry') or 0))
        for r in ent['records']:
            if r['key'] not in now and r['current']:
                r['current'] = False
                r['ended_seen'] = day
    for k, ent in hist['priests'].items():       # priest missing from API today: close everything
        if k not in seen:
            for r in ent['records']:
                if r['current']:
                    r['current'] = False; r['ended_seen'] = day
    tidy_records(hist)
    hist['updated'] = day
    hist.setdefault('since', day)
    return True

def backfill():
    out = subprocess.run(['git', 'log', '--reverse', '--format=%H %cd', '--date=short', '--', 'priests.json'],
                         capture_output=True, text=True, check=True).stdout.split('\n')
    hist = {'updated': None, 'priests': {}}
    for line in out:
        if not line.strip():
            continue
        h, day = line.split()
        try:
            raw = subprocess.run(['git', 'show', f'{h}:priests.json'], capture_output=True, text=True, check=True).stdout
            data = json.loads(raw)['data']
        except Exception:
            continue
        apply(hist, data, day)
    return hist

def main():
    if '--backfill' in sys.argv:
        hist = backfill()
        # the working-tree file may be newer than the last commit
    else:
        hist = load()
    with open('priests.json', encoding='utf8') as f:
        data = json.load(f)['data']
    apply(hist, data, datetime.date.today().isoformat())
    out = {}
    for k, ent in sorted(hist['priests'].items(), key=lambda kv: not any(r['current'] for r in kv[1]['records'])):
        recs = ent['records']
        if not recs:
            continue                                                      # drop shells with no postings
        recs.sort(key=lambda r: (str(r['join_date'] or ''), r['key']))
        posts = []
        for r in recs:
            end = None
            if not r['current']:
                nxt = [x['join_date'] for x in recs if x['primary'] and str(x['join_date'] or '') > str(r['join_date'] or '')]
                end = min(nxt) if nxt and r['primary'] else r['ended_seen']
                if end and r['ended_seen'] and str(end) > str(r['ended_seen']):
                    end = r['ended_seen']
            posts.append({**{kk: r[kk] for kk in ('key', 'parish_name', 'parish_place', 'designation', 'join_date',
                          'first_seen', 'last_seen', 'current', 'ended_seen')},
                          'start': r['join_date'], 'end': end, 'primary': bool(r['primary']),
                          'pk': ''.join(sorted(norm(r['parish_name'] + r['parish_place'])))})
        uk = ent.get('uikey') or 'n:' + k
        if uk in out:                                                       # two priests share birth+ordination date
            uk += '#' + k
        out[uk] = {'id': k, 'name': ent['name'], 'mobiles': ent.get('mobiles', []), 'postings': posts}
        if 'uikey' in ent:
            out[uk]['uikey'] = ent['uikey']
    hist['priests'] = out
    hist['generated'] = hist['updated']
    hist['note'] = ("Postings recorded from daily snapshots of the archdiocese API. 'end' is the next posting's start date, "
                    "or the day the change was first noticed.")
    with open(HIST, 'w', encoding='utf8') as f:
        json.dump(hist, f, ensure_ascii=False, separators=(',', ':'), sort_keys=True)
    n = sum(len(v['postings']) for v in hist['priests'].values())
    ended = sum(1 for v in hist['priests'].values() for r in v['postings'] if not r['current'])
    print(f"history.json: {len(hist['priests'])} priests, {n} postings ({ended} past)")

if __name__ == '__main__':
    main()
