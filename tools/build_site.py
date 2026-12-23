"""data/meetings → site/data : 질의 묶음 카드, 색인, 검색, 요약, History, 의원 노트."""
import json, glob, os, re, collections, sys
import datetime
from jump import jump

SITE = '../data'
# 질의가 아닌 묶음(인사·진행·보고 낭독 등)은 사이트에 싣지 않는다. 목록은 data/skipped.json 에 누적.
try:
    HIDE = set(json.load(open(f'{SITE}/skipped.json')))
except Exception:
    HIDE = set()
hidden = set()
# 없어진 국에 남은 질의를 현재 담당 국·과로 옮긴다 (질의 id: (국, 과))
BLOCK_OVERRIDE = {'5466-32': ('시민안전국', '녹지산림과'), '5423-19': ('도시주택국', '도시경관과')}

os.makedirs(SITE + '/cards', exist_ok=True)
O = json.load(open('data/org_map.json'))
LAB = {'budget': '예산안', 'plan': '주요업무계획보고', 'supp': '추가경정예산안', 'audit': '행정사무감사', 'settle': '결산 승인안', 'yegyeol': '예산결산특별위원회'}
PROC = re.compile(r'착석|실시하겠습니다|부문별 감사|감사를 시작|증인|선서|형사소송법|서류제출|고발|거짓|증언|안내말씀|상정|의사일정|정회|개의|산회|속개|청취|나오셔서|보고하여 주시기|성원이|선포|의결|이의 있|질의하실 위원|자리정돈|질의 답변을 하도록|질의해 주시기')
SKIP = re.compile(r'위원입니다|의원입니다|안녕하십니까|안녕하세요|수고 많으십니다|수고하십니다|수고가 많|고생 많|반갑습니다|질의하겠습니다|질문하겠습니다|질의드리겠습니다|여쭙겠습니다|여쭤보겠습니다|감사합니다|^네[.,]?$')


def now_dept(d):
    n = O['dept'].get(d, d)
    return n[0] if isinstance(n, list) else n


def now_guk(t, dept):
    g = O['guk_by_old'].get(t.get('dept'), None) or O['guk'].get(dept)
    if g:
        return g
    g0 = t.get('guk') or '-'
    m = O['dept'].get(g0, g0)
    return m if isinstance(m, str) else g0


def title_of(text):
    sents = [x.strip() for x in re.split(r'(?<=[.?!])\s+|\n', text) if x.strip()]
    good = [x for x in sents if len(x) >= 14 and not SKIP.search(x) and not re.match(r'(저도|다음 질문|이어서|뒤에서|편하게|잠깐|잠시)', x)]
    for x in good[:6]:
        if x.endswith('?') or re.search(r'(습니까|나요|까요|ㄹ까|죠|는지)[.?]?$', x):
            return x
    for x in good:
        if len(x) >= 22:
            return x
    return good[0] if good else text.strip()[:80]


def short(s, n=70):
    s = re.sub(r'\s+', ' ', s).strip()
    return s if len(s) <= n else s[:n].rstrip() + '…'


blocks_by_mid = {}
index = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(int)))
search = []
meetings = {}
for f in sorted(glob.glob('data/meetings/*.json')):
    d = json.load(open(f))
    meta = d['meta']
    mid = meta['id']
    meetings[mid] = {'date': meta['date'].replace('-', '.'), 'session': meta['session'], 'order': meta['order'],
                     'committee': meta['committee'], 'title': meta['title']}
    blocks, cur = [], None
    for t in d['turns']:
        if not t.get('cat'):
            cur = None
            continue
        role = t['role']
        asker = None
        if role == 'member':
            asker = t['speaker'] + ' 위원'
        elif role == 'chair' and t['pos'] in ('위원장', '부위원장') and len(t['text']) > 30 and not PROC.search(t['text'][:120]):
            asker = t['pos'] + ' ' + t['speaker']
        if role == 'chair' and not asker:
            cur = None
            continue
        if role == 'staff':
            continue
        if asker:
            if not t.get('dept'):
                cur = None
                continue
            dept = now_dept(t['dept'])
            key = (asker, dept, t['cat'])
            guk = now_guk(t, dept)
            guk = {'청소년시설': '문화교육국', '걷고싶은도시국': '걷고싶은도시국(개편 전)'}.get(guk, guk)
            if dept == '걷고싶은도시국':
                dept = '걷고싶은도시국(개편 전)'
            if cur is None or cur['key'] != key:
                cur = {'key': key, 'asker': asker, 'dept': dept, 'then': t['dept'] if t['dept'] != dept else '',
                       'guk': guk, 'cat': t['cat'], 'turns': []}
                blocks.append(cur)
            cur['turns'].append([asker, t['text'], 'm'])
        elif role == 'exec' and cur is not None and t['cat'] == cur['cat']:
            cur['turns'].append([t['pos'] + ' ' + t['speaker'], t['text'], 'e'])
    out = []
    for i, b in enumerate(blocks):
        if re.search(r'심사결과|심사보고|검토보고', b['turns'][0][1][:200]) and not any(x[2] == 'e' for x in b['turns']):
            continue
        if not any(x[2] == 'e' for x in b['turns']) and sum(len(x[1]) for x in b['turns']) < 60:
            continue
        first = next(x[1] for x in b['turns'] if x[2] == 'm')
        ttl = title_of(first)
        bid = '%d-%d' % (mid, i)
        if bid in HIDE:
            hidden.add(bid)
            continue
        if bid in BLOCK_OVERRIDE:
            b['guk'], b['dept'] = BLOCK_OVERRIDE[bid]
        url = jump(mid, ttl[:60]) or ''
        out.append({'id': bid, 'mid': mid, 'cat': b['cat'], 'guk': b['guk'], 'dept': b['dept'], 'then': b['then'],
                    'asker': b['asker'], 'title': short(ttl, 90), 'url': url, 'turns': b['turns']})
        index[b['cat']][b['guk']][b['dept']] += 1
        search.append([bid, b['cat'], b['guk'], b['dept'], b['asker'], meetings[mid]['date'], short(ttl, 90)])
    blocks_by_mid[mid] = out
    json.dump(out, open(f'{SITE}/cards/{mid}.json', 'w'), ensure_ascii=False, separators=(',', ':'))

# 요약·History는 사이트 데이터에 누적 보관한다 (예약 작업이 채움). 없어진 질의 id는 빠진다.
alive = {b['id'] for v in blocks_by_mid.values() for b in v} | hidden
def _load(n, d):
    try:
        return json.load(open(f'{SITE}/{n}.json'))
    except Exception:
        return d
summaries = {k: v for k, v in _load('summaries', {}).items() if k in alive}
skipped = [i for i in _load('skipped', []) if i in alive]
history = [h for h in _load('history', []) if all(i in alive for i in h['ids'])]
for s in search:
    if s[0] in summaries:
        s[6] = summaries[s[0]]['title']

# 색인
order = ['기획혁신국', '자치행정국', '복지국', '문화교육국', '경제산업국', '시민안전국', '교통국', '도시주택국', '기후에너지환경국', '보건소', '맑은물사업소',
         '흥선·호원권역국', '신곡·송산권역국', '감사담당관', '청년담당관', '시민주권담당관', '출자·출연기관', '의회사무국', '걷고싶은도시국(개편 전)']
idx = {}
for cat in LAB:
    gs = index.get(cat, {})
    keys = sorted(gs, key=lambda g: (order.index(g) if g in order else 99, g))
    idx[cat] = [{'guk': g, 'n': sum(gs[g].values()), 'depts': sorted([[d, n] for d, n in gs[g].items()], key=lambda x: -x[1])} for g in keys if g != '-']
mids_by = collections.defaultdict(set)
for mid, bl in blocks_by_mid.items():
    for b in bl:
        mids_by['%s|%s' % (b['cat'], b['guk'])].add(mid)
members = json.load(open('data/members.json'))
for m in members:
    m.pop('keywords', None)
    seen, rr = set(), []
    for r in m.get('repeats', []):
        if r['word'] in ('마찬가지',) or r['word'] in seen:
            continue
        seen.add(r['word']); rr.append(r)
    m['repeats'] = rr[:4]
json.dump({'labels': LAB, 'menuOrder': ['budget', 'plan', 'supp', 'audit', 'settle', 'yegyeol'],
           'when': {'budget': '12월', 'plan': '7월', 'supp': '8월', 'audit': '10월', 'settle': '10~11월', 'yegyeol': '12월'},
           'index': idx, 'mids': {k: sorted(v) for k, v in mids_by.items()}, 'meetings': meetings,
           'updated': datetime.date.today().isoformat(), 'lastMinutesId': max(meetings)}, open(f'{SITE}/index.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(search, open(f'{SITE}/search.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(summaries, open(f'{SITE}/summaries.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(skipped, open(f'{SITE}/skipped.json', 'w'), separators=(',', ':'))
json.dump(history, open(f'{SITE}/history.json', 'w'), ensure_ascii=False, separators=(',', ':'))
json.dump(members, open(f'{SITE}/members.json', 'w'), ensure_ascii=False, separators=(',', ':'))
print('blocks', sum(len(v) for v in blocks_by_mid.values()), 'summaries', len(summaries), 'history', len(history))
for cat in LAB:
    print(cat, sum(g['n'] for g in idx[cat]), len(idx[cat]))

import add_transcript  # 회의록 게시 전 회의(교정 스크립트 기준)
import make_sum  # 회의별 요약 파일 갱신
