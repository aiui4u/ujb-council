"""공식 회의록이 아직 없는 회의를 '교정 스크립트' 기준으로 사이트에 넣는다.

입력: data/manual/<번호>.json (회의 정보 + 4줄 요약), data/manual/<번호>_script.json (교정 스크립트 줄 목록)
출력: ../data/script/<번호>.json, ../data/cards/<번호>.json, 요약·색인·검색에 추가
근거 발언 링크는 script.html?m=<번호>#L<줄번호> 로 연결된다.
공식 회의록이 게시되면 data/manual 의 두 파일을 지우고 update.sh 를 다시 실행한다.
build_site.py 끝에서 자동으로 실행된다.
"""
import json, glob, os

SITE = '../data'


def run():
    files = [f for f in glob.glob('data/manual/*.json') if not f.endswith(('_script.json', '_ts.json'))]
    if not files:
        return
    idx = json.load(open(f'{SITE}/index.json'))
    summ = json.load(open(f'{SITE}/summaries.json'))
    search = json.load(open(f'{SITE}/search.json'))
    os.makedirs(f'{SITE}/script', exist_ok=True)
    for f in files:
        D = json.load(open(f))
        m = D['meeting']
        mid, cat = m['mid'], m['cat']
        lines = json.load(open(f.replace('.json', '_script.json')))
        doc = {'title': m['title'], 'committee': m['committee'], 'date': m['date'], 'source': m['source']}
        tsf = f.replace('.json', '_ts.json')
        if os.path.exists(tsf):  # 영상 자막 시각(유튜브 기준)을 줄마다 함께 표시
            doc['timestamps'] = json.load(open(tsf))
            doc['corrected'] = True
        if m.get('sourceUrl'):
            doc['sourceUrl'] = m['sourceUrl']
        doc['lines'] = lines
        json.dump(doc, open(f'{SITE}/script/{mid}.json', 'w'), ensure_ascii=False, separators=(',', ':'))
        url = lambda n: f'script.html?m={mid}#L{n}'
        again = idx['meetings'].get(str(mid), {}).get('src') == 'script'
        cards = []
        for i, it in enumerate(D['items'], 1):
            bid = f'{mid}-{i}'
            cards.append({'id': bid, 'mid': mid, 'cat': cat, 'guk': it['guk'], 'dept': it['dept'], 'then': '',
                          'asker': it['asker'], 'title': it['title'], 'url': url(it['start']), 'src': 'script', 'turns': []})
            summ[bid] = {'title': it['title'], 'lines': [[l[0], l[1], [[w, q, url(n)] for w, q, n in l[2]]] for l in it['lines']]}
            search = [r for r in search if r[0] != bid]
            search.append([bid, cat, it['guk'], it['dept'], it['asker'], m['date'], it['title']])
        json.dump(cards, open(f'{SITE}/cards/{mid}.json', 'w'), ensure_ascii=False, separators=(',', ':'))
        idx['meetings'][str(mid)] = {'date': m['date'], 'session': m['session'], 'order': m['order'],
                                     'committee': m['committee'], 'title': m['title'], 'src': 'script',
                                     **({'sourceUrl': m['sourceUrl']} if m.get('sourceUrl') else {})}
        lst = idx['index'].setdefault(cat, [])
        for c in ([] if again else cards):
            g = next((x for x in lst if x['guk'] == c['guk']), None)
            if not g:
                g = {'guk': c['guk'], 'n': 0, 'depts': []}
                lst.append(g)
            g['n'] += 1
            d = next((x for x in g['depts'] if x[0] == c['dept']), None)
            if d:
                d[1] += 1
            else:
                g['depts'].append([c['dept'], 1])
            key = f"{cat}|{c['guk']}"
            idx['mids'].setdefault(key, [])
            if mid not in idx['mids'][key]:
                idx['mids'][key].append(mid)
        print('스크립트 기반 회의 추가', mid, len(cards), '건')
    json.dump(idx, open(f'{SITE}/index.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    json.dump(summ, open(f'{SITE}/summaries.json', 'w'), ensure_ascii=False, separators=(',', ':'))
    json.dump(search, open(f'{SITE}/search.json', 'w'), ensure_ascii=False, separators=(',', ':'))


run()
