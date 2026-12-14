"""Discover new council sources and merge evidence-backed summaries into the Pages data."""
import argparse
from collections import Counter
from datetime import date, datetime
from html import unescape
import json
from pathlib import Path
import re
from urllib.parse import urlparse, parse_qs, urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'data'
KST = ZoneInfo('Asia/Seoul')
COUNCIL = 'https://www.ujbcl.go.kr'
MINUTES_LIST = COUNCIL + '/svc/cms/mnts/MntsLatelyList.do?bbsMnuCd=MNU007300000434'
MINUTES_VIEW = COUNCIL + '/cms/mntsViewer.do?mntsId='
CHANNEL = 'UCB6c_ejYw1BriA8oxWvsQPw'
FEED = 'https://www.youtube.com/feeds/videos.xml?channel_id=' + CHANNEL
LABELS = ['쟁점', '질의', '답변', '후속']
ALIASES = {'행정복지위': '행정복지위원회', '도시환경위': '도시환경위원회',
           '운영위': '운영위원회', '예결위': '예산결산특별위원회'}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path, data):
    content = json.dumps(data, ensure_ascii=False, separators=(',', ':')) + '\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(content, encoding='utf-8')
    temp.replace(path)


def fetch(url):
    with urlopen(Request(url, headers={'User-Agent': 'CouncilMinutesMonitor/1.0'}), timeout=20) as response:
        return response.read(8_000_001).decode(response.headers.get_content_charset() or 'utf-8')


def plain(html):
    return ' '.join(unescape(re.sub(r'<[^>]+>', ' ', html)).split())


def key(meeting):
    committee = re.sub(r'\s+', '', meeting['committee'])
    day = date.fromisoformat(meeting['date'].replace('.', '-')).isoformat()
    if not re.fullmatch(r'제\d+차|개회식', meeting['order']) or not committee or int(meeting['session']) < 345:
        raise ValueError('회의 식별 정보가 올바르지 않습니다.')
    return day, int(meeting['session']), ALIASES.get(committee, committee), meeting['order']


def official_rows(html):
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', html, re.S | re.I):
        cols = [plain(x) for x in re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S | re.I)]
        record = re.search(r'/cms/mntsViewer\.do\?mntsId=(\d+)', row)
        if not record or len(cols) != 5:
            continue
        session = re.fullmatch(r'제(\d+)회', cols[1])
        day = re.match(r'\d{4}\.\d{2}\.\d{2}', cols[4])
        if not session or not day or int(session[1]) < 345 or not re.fullmatch(r'제\d+차', cols[2]):
            continue
        mid = int(record[1])
        yield {'mid': mid, 'date': day[0], 'session': int(session[1]), 'order': cols[2],
               'committee': cols[3], 'title': f'{cols[1]} {cols[2]} {cols[3]}',
               'sourceUrl': MINUTES_VIEW + str(mid), 'type': 'official'}


def discover():
    idx = read(DATA / 'index.json')
    existing = idx['meetings']
    indexed = {key(m): m for m in existing.values() if m.get('order') and m.get('date')}
    errors, official, videos = {}, {}, []
    first = min((m['date'] for m in existing.values() if m.get('src') == 'script'),
                default=max(m['date'] for m in existing.values())).replace('-', '.')
    try:
        for page in range(1, 7):
            rows = list(official_rows(fetch(MINUTES_LIST + '&pageNo=' + str(page))))
            if page == 1 and not rows:
                raise ValueError('최근 회의록 목록에서 회의 행을 찾을 수 없습니다.')
            for row in rows:
                date_key = key(row)
                match = indexed.get(date_key)
                if str(row['mid']) not in existing and (match and match.get('src') == 'script'
                        or not match and (row['mid'] > idx['lastMinutesId'] or row['date'] >= first)):
                    official[row['mid']] = row
            if not rows or min(row['date'] for row in rows) < first:
                break
    except (OSError, ValueError) as exc:
        errors['official'] = str(exc)
    try:
        ns = {'a': 'http://www.w3.org/2005/Atom', 'yt': 'http://www.youtube.com/xml/schemas/2015'}
        entries = ElementTree.fromstring(fetch(FEED)).findall('a:entry', ns)
        seen = {m.get('sourceUrl') for m in existing.values()}
        for entry in entries:
            title = entry.findtext('a:title', '', ns)
            video_id = entry.findtext('yt:videoId', '', ns)
            session = re.search(r'제\s*(\d+)\s*회', title)
            committee = re.search(r'제\s*(\d+)\s*차\s*(행정복지위원회|도시환경위원회|운영위원회|예산결산특별위원회|본회의)', title)
            if not session or not committee or int(session[1]) < 345 or not re.fullmatch(r'[\w-]{11}', video_id):
                continue
            url = 'https://www.youtube.com/watch?v=' + video_id
            if url in seen or any(k[1:] == (int(session[1]), committee[2], f'제{committee[1]}차') for k in indexed):
                continue
            videos.append({'session': int(session[1]), 'committee': committee[2], 'order': f'제{committee[1]}차',
                           'title': title, 'videoId': video_id, 'sourceUrl': url, 'type': 'video',
                           'published': entry.findtext('a:published', '', ns)})
    except (OSError, ValueError, ElementTree.ParseError) as exc:
        errors['video'] = str(exc)
    return {'official': list(official.values()), 'videos': videos, 'errors': errors}


def source_turns(meeting):
    html = fetch(MINUTES_VIEW + str(meeting['mid']))
    if not re.search(r'''id=["']mntsId["']\s+value=["']''' + str(meeting['mid']) + r'''["']''', html):
        raise ValueError('공식 원문의 회의록 번호 확인 실패')
    turns = []
    for raw in re.findall(r'<p\b[^>]*>(.*?)</p>', html, re.S | re.I):
        if re.search(r'''class=["']spkrbld["']''', raw):
            turns.append(plain(raw))
        elif turns and plain(raw) and not plain(raw).startswith(('○', '(계속')):
            turns[-1] += ' ' + plain(raw)
    if len(turns) < 3:
        raise ValueError('공식 회의록 본문을 확인할 수 없습니다.')
    return turns


def validate_items(record, categories, dept_groups, corpus):
    items = record['items']
    if not isinstance(items, list) or not items:
        raise ValueError('부서별 질의·답변 요약이 비어 있습니다.')
    for item in items:
        if any(not isinstance(item.get(k), str) or not item[k].strip() for k in ('guk', 'dept', 'asker', 'title')):
            raise ValueError('국·부서·질의자·제목이 필요합니다.')
        group = dept_groups.get(item['dept'], set())
        if group and item['guk'] not in group:
            raise ValueError(f"{item['dept']}의 국 확인 필요: {item['guk']}")
        if item['cat'] not in categories or [line[0] for line in item['lines']] != LABELS:
            raise ValueError('안건 분류 또는 4줄 요약 형식이 올바르지 않습니다.')
        for label, text, evidence in item['lines']:
            if not isinstance(text, str) or not text.strip() or not isinstance(evidence, list) or len(evidence) > 2:
                raise ValueError('요약과 근거 형식을 확인하세요.')
            if not evidence and (label != '후속' or text.strip() != '별도 후속 요청 없음'):
                raise ValueError(f'{label}의 원문 근거가 없습니다.')
            for speaker, excerpt, locator in evidence:
                if not speaker.strip() or not (5 <= len(excerpt.strip()) <= 200):
                    raise ValueError('근거 발언의 화자 또는 인용 범위가 올바르지 않습니다.')
                if record['type'] == 'official' and ' '.join(excerpt.split()) not in corpus:
                    raise ValueError(f'공식 원문에서 근거 발언을 확인할 수 없습니다: {excerpt[:30]}')
                if record['type'] == 'video' and (type(locator) is not int or locator < 0):
                    raise ValueError('영상 근거에 초 단위 재생 위치가 필요합니다.')


def apply(record, published):
    idx = read(DATA / 'index.json')
    meetings = idx['meetings']
    meeting = record['meeting'].copy()
    identity = key(meeting)
    matches = [mid for mid, row in meetings.items() if key(row) == identity]
    if len(matches) > 1:
        raise ValueError('같은 회의의 기존 자료가 여러 건이므로 자동 반영을 중지합니다.')
    official = record['type'] == 'official'
    if record['type'] not in ('official', 'video'):
        raise ValueError('출처 종류는 official 또는 video여야 합니다.')
    if matches and (meetings[matches[0]].get('src') != 'script' or not official):
        return {'result': 'already-indexed', 'matchingId': matches[0]}
    previous = matches[0] if matches else None
    if official:
        mid = str(meeting['mid'])
        source = next((m for m in published if str(m['mid']) == mid and key(m) == identity), None)
        if source is None or mid in meetings or not mid.isdigit() or not 0 < int(mid) < 90000:
            raise ValueError('공식 목록에 등재된 동일 회의 ID를 확인해야 합니다.')
        meeting['sourceUrl'] = source['sourceUrl']
        corpus = ' '.join(source_turns(source))
    else:
        url = urlparse(meeting['sourceUrl'])
        video_id = parse_qs(url.query).get('v', [''])[0]
        if url.scheme != 'https' or url.netloc != 'www.youtube.com' or url.path != '/watch' or not re.fullmatch(r'[\w-]{11}', video_id):
            raise ValueError('공식 영상 공개 주소를 확인하세요.')
        if any(key(m) == identity for m in published):
            raise ValueError('공식 회의록이 게시되어 영상 요약 등록을 중지합니다.')
        if any(m.get('sourceUrl') == meeting['sourceUrl'] for m in meetings.values()):
            return {'result': 'already-indexed', 'sourceUrl': meeting['sourceUrl']}
        mid = str(max([90000, *(int(k) for k in meetings if int(k) >= 90000)]) + 1)
        corpus = ''

    search = read(DATA / 'search.json')
    dept_groups = {}
    for row in search:
        dept_groups.setdefault(row[3], set()).add(row[2])
    validate_items(record, idx['labels'], dept_groups, corpus)
    cards, summaries, added = [], {}, []
    for pos, item in enumerate(record['items'], 1):
        bid = f'{mid}-{pos}'
        summary_lines = []
        for label, summary, notes in item['lines']:
            evidence = []
            for speaker, excerpt, locator in notes:
                if official:
                    params = urlencode({'mntsId': mid, 'var07': excerpt[:55]})
                    link = COUNCIL + '/cms/mntsKeywordViewer.do?' + params + '#pos1'
                else:
                    link = meeting['sourceUrl'] + '&t=' + str(locator)
                evidence.append([speaker, excerpt, link])
            summary_lines.append([label, summary, evidence])
        summaries[bid] = {'title': item['title'], 'lines': summary_lines}
        card = {k: item[k] for k in ('guk', 'dept', 'asker', 'title', 'cat')}
        card.update(id=bid, mid=int(mid), then='', url=meeting['sourceUrl'], turns=[])
        if not official:
            card['src'] = 'script'
        cards.append(card)
        added.append([bid, item['cat'], item['guk'], item['dept'], item['asker'], identity[0].replace('-', '.'), item['title']])

    if previous:
        previous_prefix = previous + '-'
        affected = [r for r in search if r[0].startswith(previous_prefix)]
        if not affected:
            raise ValueError('교체할 임시 요약의 기존 검색 색인을 확인할 수 없습니다.')
        if any(i.startswith(previous_prefix) for h in read(DATA / 'history.json') for i in h['ids']):
            raise ValueError('임시 요약을 참조하는 History가 있어 확인이 필요합니다.')
        search = [r for r in search if not r[0].startswith(previous_prefix)]
        meetings.pop(previous)
    else:
        affected = []
    search.extend(added)
    delta = Counter((r[1], r[2], r[3]) for r in added)
    delta.subtract((r[1], r[2], r[3]) for r in affected)
    for (cat, guk, dept), change in delta.items():
        if not change:
            continue
        groups = idx['index'].setdefault(cat, [])
        group = next((g for g in groups if g['guk'] == guk), None)
        if not group:
            group = {'guk': guk, 'n': 0, 'depts': []}
            groups.append(group)
        department = next((d for d in group['depts'] if d[0] == dept), None)
        if not department:
            department = [dept, 0]
            group['depts'].append(department)
        department[1] += change
        group['n'] += change
        if min(department[1], group['n']) < 0:
            raise ValueError('기존 부서별 건수와 검색 색인이 불일치합니다.')
        if not department[1]:
            group['depts'].remove(department)
        if not group['n']:
            groups.remove(group)
    if previous:
        for index_key, ids in list(idx['mids'].items()):
            ids[:] = [n for n in ids if str(n) != previous]
            if not ids:
                idx['mids'].pop(index_key)
    for index_key in {item['cat'] + '|' + item['guk'] for item in record['items']}:
        ids = idx['mids'].setdefault(index_key, [])
        ids.append(int(mid))
        ids.sort()
    meetings[mid] = {'date': identity[0].replace('-', '.'), 'session': identity[1], 'committee': identity[2],
                     'order': identity[3], 'title': meeting['title'], 'sourceUrl': meeting['sourceUrl']}
    if official:
        idx['lastMinutesId'] = max(idx['lastMinutesId'], int(mid))
    else:
        meetings[mid]['src'] = 'script'
    idx['updated'] = datetime.now(KST).date().isoformat()
    write(DATA / 'cards' / f'{mid}.json', cards)
    write(DATA / 'sum' / f'{mid}.json', summaries)
    write(DATA / 'index.json', idx)
    write(DATA / 'search.json', search)
    # Keep the previous per-meeting evidence available for existing direct links.
    return {'result': 'replaced' if previous else 'added', 'mid': mid, 'previous': previous, 'items': len(cards)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('command', choices=['discover', 'official-text', 'apply'])
    parser.add_argument('value', nargs='?')
    args = parser.parse_args()
    result = discover()
    if args.command == 'discover':
        output = result
    elif args.command == 'official-text':
        row = next(row for row in result['official'] if str(row['mid']) == args.value)
        output = {'meeting': row, 'turns': source_turns(row)}
    else:
        record = read(Path(args.value))
        if result['errors'].get('official') or record['type'] == 'video' and result['errors'].get('video'):
            raise SystemExit('공개 출처를 확인할 수 없어 반영하지 않았습니다.')
        if record['type'] == 'video' and not any(
            row['sourceUrl'] == record['meeting'].get('sourceUrl')
            and (row['session'], row['committee'], row['order']) == key(record['meeting'])[1:]
            for row in result['videos']
        ):
            raise SystemExit('공식 채널의 새 회의 영상과 일치하지 않습니다.')
        output = apply(record, result['official'])
    print(json.dumps(output, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
