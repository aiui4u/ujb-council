"""History 연결 후보 찾기 (적용은 사람이 확인한 뒤).

같은 부서(국 공통은 같은 국) 카드 가운데, 서로 다른 날 회의에서 제목·쟁점·질의에
같은 사업명·지명·제도명이 나온 카드를 짝지어 후보로 낸다. 질의한 위원은 따지지 않는다.
이미 검토한 짝(tools/data/history_reviewed.json)은 빼고, 새 회의가 들어와 생긴 짝만 낸다.

실행: tools 폴더에서  python3 history_candidates.py
출력: tools/data/history_candidates.json  (신뢰도 높음·보통·낮음, 그룹별 카드 목록)
기존 정리 내용과 data/history.json은 바꾸지 않는다.
"""
import json, re, math, collections, itertools, os

D = '../data/'
REV = 'data/history_reviewed.json'
JOSA = ('으로', '에서', '에게', '까지', '부터', '이나', '하고', '과', '와', '은', '는', '을', '를', '의', '에', '만')
STOP = set('계획 예산 사업 관리 운영 확인 요청 당부 질의 답변 현황 실적 문제 방안 지원 추진 개선 필요 대책 검토 자료 제출 반영 위원 과장 국장 이유 여부 내용 기준 점검 요구 설명 부족 문제점 활용 효과 시민 의정부 의정부시 전년 대비 내년 올해 편성 감액 증액 삭감 증가 감소 규모 대상 계속 지속 향후 제안 지적 우려 마련 강화 개선책 별도 보고 약속 답변함 정도 관련 해당 등 및 중 후 전 시 위해 위한 통해 따른 대한 없음 있음 예정 신규 추가 사항 결과 상황 경우 부분 전체 모든 실제 전망 원인 문제제기 방향 모색 실효성 형평성 필요성 투명성 적정성 구체적 지급 집행 확보 대응'.split())


def toks(t):
    out = []
    for w in re.findall(r'[가-힣A-Za-z0-9·]+', t):
        for j in JOSA:
            if w.endswith(j) and len(w) - len(j) >= 2:
                w = w[:-len(j)]
                break
        if len(w) >= 2 and w not in STOP and not re.search(r'\d', w):
            out.append(w)
    return out


def main():
    S = json.load(open(D + 'search.json'))
    M = json.load(open(D + 'summaries.json'))
    I = json.load(open(D + 'index.json'))
    H = json.load(open(D + 'history.json'))
    reviewed = json.load(open(REV)) if os.path.exists(REV) else {}
    linked = {'|'.join(sorted(p)) for h in H for p in itertools.combinations(h['ids'], 2)}
    info = {}
    for bid, cat, guk, dept, asker, date, title in S:
        sm = M.get(bid, {})
        t = sm.get('title', title)
        txt = ' '.join(l[1] for l in sm.get('lines', []) if l[0] in ('쟁점', '질의'))
        info[bid] = dict(cat=cat, guk=guk, dept=dept, asker=asker, date=date, title=t, mid=bid.split('-')[0],
                         tk=collections.Counter(toks(t) * 2 + toks(txt)), tt=set(toks(t)))
    df = collections.Counter(w for v in info.values() for w in set(v['tk']))
    idf = {w: math.log(len(info) / c) for w, c in df.items()}
    by = collections.defaultdict(list)
    for b, v in info.items():
        by[(v['guk'], v['guk'] if v['dept'].endswith('공통') else v['dept'])].append(b)
    groups = {}
    for (guk, dept), bs in by.items():
        for a, b in itertools.combinations(bs, 2):
            A, B = info[a], info[b]
            pk = '|'.join(sorted((a, b)))
            if A['date'] == B['date'] or pk in reviewed or pk in linked:
                continue
            sh = set(A['tk']) & set(B['tk'])
            sc = sum(idf[w] * (1.5 if (w in A['tt'] or w in B['tt']) else 1) for w in sh if df[w] <= 40)
            ts = A['tt'] & B['tt']
            if not sh or sc < 9 or not (ts or sc >= 14):
                continue
            w = max(sh, key=lambda x: (x in ts, idf[x] * (df[x] > 1)))
            g = groups.setdefault((guk, dept, w), dict(word=w, guk=guk, dept=dept, score=0, pairs=[], ids=set()))
            g['score'] = max(g['score'], round(sc, 1))
            g['pairs'].append(pk)
            g['ids'] |= {a, b}
    out = []
    for g in groups.values():
        g['conf'] = '높음' if g['score'] >= 20 else ('보통' if g['score'] >= 12 else '낮음')
        g['cards'] = [dict(id=i, date=info[i]['date'], menu=I['labels'].get(info[i]['cat'], info[i]['cat']),
                           asker=info[i]['asker'], title=info[i]['title'],
                           src='유튜브 스크립트' if I['meetings'][info[i]['mid']].get('src') == 'script' else '공식 회의록')
                      for i in sorted(g['ids'], key=lambda x: (info[x]['date'], x))]
        del g['ids']
        out.append(g)
    order = {'높음': 0, '보통': 1, '낮음': 2}
    out.sort(key=lambda g: (order[g['conf']], g['guk'], g['dept'], -g['score']))
    json.dump(out, open('data/history_candidates.json', 'w'), ensure_ascii=False, indent=1)
    c = collections.Counter(g['conf'] for g in out)
    print('새 History 후보', len(out), '그룹 (높음', c['높음'], '/ 보통', c['보통'], '/ 낮음', c['낮음'], ')')


if __name__ == '__main__':
    main()
