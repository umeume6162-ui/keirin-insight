#!/usr/bin/env python3
"""Read-only V96–V99 -> public snapshots. No changes to the Google spreadsheet."""
import argparse
import csv
import io
import json
import os
import re
import sys
import tempfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

SHEET_ID = '1gCe5q5STYH0T8XKqxJbVawB0Cl8TPsCISFJiRUdA02M'
SHEET_NAMES = ['V96複数開催テスト','V97自動収集テスト01','V98自動収集テスト01','V99選手結果蓄積']
SHEET_NAME = 'V96–V99統合'
HEADERS = ['開催日','競輪場','場コード','グレード','R','レース級','着順原文','車番','選手名','年齢','府県','期別','選手級班','着差','上り','決まり手','S/B','個人状況','結果分類','正式選手ID','照合状態','出典URL','取得日時']
RIDER_COLUMNS = ['name','prefecture','period','date','track','trackCode','race','finishRaw','number','riderClass','winningMethod','sourceUrl','startBackRaw','lastLapRaw']


def fetch_sheet(credentials_json, *, raw_tables=False):
    """Google Sheets API read-only; never uses public/anonymous sheet publication."""
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    try:
        info = json.loads(credentials_json)
    except json.JSONDecodeError as e:
        raise ValueError(f'Google credential JSON format error: {e.msg} (line {e.lineno}, column {e.colno}). Check GitHub Secret GOOGLE_SERVICE_ACCOUNT_JSON; do not print its contents.') from None
    creds = service_account.Credentials.from_service_account_info(
        info, scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    session = AuthorizedSession(creds)
    url = 'https://sheets.googleapis.com/v4/spreadsheets/' + SHEET_ID + '/values:batchGet'
    response = session.get(url, params=[('ranges', "'"+name+"'!A1:W") for name in SHEET_NAMES], timeout=45)
    response.raise_for_status()
    ranges = response.json()['valueRanges']
    if len(ranges) != len(SHEET_NAMES):
        raise ValueError('Missing source tab; abort publishing')
    if raw_tables:
        # Preserve displayed values before normalization; validate the returned
        # source tab names, not merely the number of ranges.
        return legacy_audit_tables(ranges)
    merged = [HEADERS]
    for name, item in zip(SHEET_NAMES, ranges):
        values = item.get('values', [])
        validated = normalize(values)
        print(f'SOURCE_TAB {name}: {len(validated)} rider rows')
        merged.extend([[d[k] for k in HEADERS] for d in validated])
    # normalize(merged) rejects every cross-tab duplicate key; no silent deduplication.
    return merged


def cleaned(x):
    return str(x or '').strip()


def normalize(rows):
    if not rows or [cleaned(v) for v in rows[0]] != HEADERS:
        raise ValueError('Source header mismatch: abort without publishing')
    # An exact row key prevents accidentally double-counting script retries.
    candidates=[]
    seen=set()
    for i, values in enumerate(rows[1:], 2):
        values = list(values) + [''] * (len(HEADERS)-len(values))
        if not any(cleaned(v) for v in values):
            continue
        if len(values) > len(HEADERS):
            raise ValueError(f'Unexpected extra columns on row {i}')
        d = dict(zip(HEADERS, (cleaned(x) for x in values)))
        date=d['開催日']; track=d['競輪場']; code=d['場コード']; race=d['R']; num=d['車番']
        if not re.fullmatch(r'20\d\d-\d\d-\d\d',date):
            raise ValueError(f'Bad date row {i}: {date}')
        if not (track and code.isdigit() and race.isdigit() and num.isdigit() and d['選手名']):
            raise ValueError(f'Missing required race/rider data on row {i}')
        if not (1 <= int(race) <= 12 and 1 <= int(num) <= 9):
            raise ValueError(f'Out-of-bounds race or number row {i}')
        rowkey=(date,code,int(race),int(num))
        if rowkey in seen:
            raise ValueError(f'Duplicate rider number in race: {rowkey}')
        seen.add(rowkey)
        candidates.append(d)
    if not candidates: raise ValueError('No rider results')
    return candidates


# A migration preview is not a daily intake payload. Preserve the original
# raw record (including empty trailing cells and original scalar types).
LEGACY_DIRECT_FIELDS = ('開催日','競輪場','場コード','R','車番','選手名',
                        '府県','期別','着順原文','決まり手')


def preview_legacy_result_mapping(tables):
    """Lossless in-memory staging only; no writes, publication or PASS.

    Input: existing legacy tab names mapped to rows including their headers.
    Never infer pre-start entries, daily class, exception vocabulary or JST.
    Reject key collisions across supplied tabs rather than deduplicating.
    """
    if not tables or not set(tables).issubset(SHEET_NAMES):
        raise ValueError('Unexpected legacy migration source')
    records, seen = [], set()
    for tab, rows in tables.items():
        if not rows or rows[0] != HEADERS:
            raise ValueError('Legacy migration header mismatch')
        for index, row in enumerate(rows[1:], 2):
            if len(row) > len(HEADERS):
                raise ValueError('Unexpected legacy migration row width')
            if not any(v is not None and str(v).strip() for v in row):
                continue
            raw = tuple(row)
            cells = dict(zip(HEADERS, list(raw) + [''] * (len(HEADERS)-len(raw))))
            day, code, race, car = (str(cells[x]) for x in ('開催日','場コード','R','車番'))
            if (not re.fullmatch(r'20\d\d-\d\d-\d\d', day)
                    or not re.fullmatch(r'\d{2}', code)
                    or not re.fullmatch(r'(?:[1-9]|1[0-2])', race)
                    or not re.fullmatch(r'[1-9]', car)
                    or not str(cells['選手名'] or '').strip()
                    or not str(cells['競輪場'] or '').strip()):
                raise ValueError('Invalid legacy migration key or identity')
            datetime.strptime(day, '%Y-%m-%d')
            key = (day + '|' + code + '|' + race, car)
            if key in seen:
                raise ValueError('Duplicate legacy migration key')
            seen.add(key)
            records.append(dict(sourceTab=tab, sourceRow=index, raw=raw, key=key,
                                directFields={x: cells[x] for x in LEGACY_DIRECT_FIELDS},
                                heldFields=('級班','個人状況・例外','元URL','取得日時JST'),
                                status='HOLD_LEGACY_MAPPING_REVIEW',
                                formalPass=False, writes=0))
    return records


def legacy_audit_tables(ranges):
    tables = {}
    if len(ranges) != len(SHEET_NAMES):
        raise ValueError('Missing legacy audit range')
    for name, item in zip(SHEET_NAMES, ranges):
        source, sep, extent = item.get('range', '').rpartition('!')
        if (not sep or source.strip("'") != name
                or not re.fullmatch(r'A1:W(?:[1-9]\d*)?', extent)):
            raise ValueError('Unexpected legacy audit range')
        values = item.get('values')
        if not isinstance(values, list) or not values or values[0] != HEADERS:
            raise ValueError('Missing legacy audit header')
        tables[name] = values
    return tables


def summarize_legacy_migration(tables):
    if set(tables) != set(SHEET_NAMES):
        raise ValueError('Incomplete legacy audit scope')
    records = preview_legacy_result_mapping(tables)
    if not records:
        raise ValueError('Empty legacy audit')
    fields = ('グレード','年齢','選手級班','着差','上り','S/B','結果分類','正式選手ID','照合状態')
    counts = {name: 0 for name in SHEET_NAMES}
    populated = dict.fromkeys(fields, 0)
    timestamp = Counter()
    for record in records:
        counts[record['sourceTab']] += 1
        raw = record['raw']
        values = dict(zip(HEADERS, list(raw) + [''] * (len(HEADERS)-len(raw))))
        for field in fields:
            if values[field] is not None and str(values[field]).strip():
                populated[field] += 1
        ts = str(values['取得日時'] or '')
        if not ts:
            timestamp['missing'] += 1
        elif re.search(r'(?:JST|\+09:00)$', ts):
            timestamp['explicitJstMarker'] += 1
        else:
            timestamp['jstUnproven'] += 1
    return dict(status='HOLD_LEGACY_MAPPING_REVIEW', sourceRows=counts,
                rows=len(records), uniqueKeys=len({r['key'] for r in records}),
                raceKeys=len({r['key'][0] for r in records}),
                populated=populated, timestamp=dict(timestamp),
                formalPass=False, writes=0, publication=False,
                representation='DISPLAYED_VALUES', transactionalSnapshot=False)


def summarize_legacy_cell_grid(tables, grids, chunks):
    """Check typed cell metadata, not a persistent backup or restoration.

    Compare formattedValue with the prior values batch, preserving the
    distinction between literal strings, numbers, booleans and formulas.
    Chunked reads are non-transactional. No raw cells are logged or written.
    """
    import hashlib
    if set(grids) != set(SHEET_NAMES) or set(tables) != set(SHEET_NAMES):
        raise ValueError('Incomplete typed grid scope')
    digest = hashlib.sha256()
    counts = Counter()
    next_row = dict.fromkeys(SHEET_NAMES, 0)
    types = ('stringValue','numberValue','boolValue','formulaValue')
    for tab, start, stop, block in chunks:
        height, width = grids[tab]
        if (start != next_row[tab] or not start < stop <= height
                or width != 26 or block.get('startRow', 0) != start
                or block.get('startColumn', 0) != 0):
            raise ValueError('Unexpected typed grid extent')
        rows = block.get('rowData', [])
        if len(rows) > stop-start:
            raise ValueError('Excess typed grid rows')
        for offset in range(stop-start):
            index = start+offset
            cells = rows[offset].get('values', []) if offset < len(rows) else []
            if len(cells) > width:
                raise ValueError('Excess typed grid columns')
            expected = tables[tab][index] if index < len(tables[tab]) else []
            actual = [c.get('formattedValue', '') for c in cells[:23]]
            def padded(values):
                return [str(v) if v is not None else '' for v in values] + ['']*(23-len(values))
            if len(expected) > 23 or padded(actual) != padded(expected):
                raise ValueError('Displayed values changed between audit reads')
            # JSON round-trip of selected raw cell metadata in memory.
            canonical = json.dumps([tab,index,cells], ensure_ascii=False, sort_keys=True,
                                   separators=(',',':'), allow_nan=False)
            if json.dumps(json.loads(canonical), ensure_ascii=False, sort_keys=True,
                          separators=(',',':'), allow_nan=False) != canonical:
                raise ValueError('Typed cell serialization mismatch')
            digest.update(canonical.encode('utf-8') + b'\n')
            for col, cell in enumerate(cells):
                entered = cell.get('userEnteredValue', {})
                if entered:
                    if len(entered) != 1 or next(iter(entered)) not in types:
                        raise ValueError('Unexpected entered cell type')
                    counts[next(iter(entered))] += 1
                    if col >= 23:
                        counts['extraColumnEnteredCells'] += 1
                effective = cell.get('effectiveValue', {})
                if 'errorValue' in effective:
                    counts['effectiveErrors'] += 1
                if col >= 23 and (effective or cell.get('formattedValue')):
                    counts['extraColumnEffectiveCells'] += 1
            counts['gridRowsRead'] += 1
        next_row[tab] = stop
    if any(next_row[n] != grids[n][0] or len(tables[n]) > grids[n][0] for n in SHEET_NAMES):
        raise ValueError('Incomplete typed grid coverage')
    return dict(status='HOLD_LEGACY_MAPPING_REVIEW', counts=dict(counts),
                selectedMetadataSha256=digest.hexdigest(), displayedValuesMatch=True,
                representation='ENTERED_EFFECTIVE_FORMATTED_NUMBER_FORMAT',
                inMemoryRoundTrip=True, persistentBackup=False,
                transactionalSnapshot=False, formalPass=False, writes=0,
                publication=False)


def fetch_legacy_cell_grid(secret, tables):
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    creds = service_account.Credentials.from_service_account_info(
        json.loads(secret), scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    url = 'https://sheets.googleapis.com/v4/spreadsheets/' + SHEET_ID
    with AuthorizedSession(creds) as session:
        def metadata():
            response = session.get(url, params={
                'fields':'sheets(properties(title,sheetId,gridProperties(rowCount,columnCount)))'},
                timeout=45)
            response.raise_for_status()
            return {p['title']:(p['sheetId'],p['gridProperties']['rowCount'],
                                p['gridProperties']['columnCount'])
                    for sheet in response.json()['sheets']
                    for p in [sheet['properties']] if p['title'] in SHEET_NAMES}
        before = metadata()
        if set(before) != set(SHEET_NAMES) or any(x[2] != 26 for x in before.values()):
            raise ValueError('Legacy grid layout changed')
        def chunks():
            for tab in SHEET_NAMES:
                sid, height, width = before[tab]
                for start in range(0,height,4000):
                    stop = min(start+4000,height)
                    response = session.get(url, params={
                        'ranges': "'" + tab + "'!A" + str(start+1) + ':Z' + str(stop),
                        'fields': 'sheets(properties(title,sheetId),data(startRow,startColumn,rowData(values(userEnteredValue,effectiveValue,formattedValue,userEnteredFormat(numberFormat)))) )'.replace(' ', ''),
                        'includeGridData': 'true'}, timeout=45)
                    response.raise_for_status()
                    sheets = response.json()['sheets']
                    if (len(sheets) != 1 or sheets[0]['properties']['title'] != tab
                            or sheets[0]['properties']['sheetId'] != sid
                            or len(sheets[0].get('data', [])) != 1):
                        raise ValueError('Unexpected typed grid response')
                    yield tab,start,stop,sheets[0]['data'][0]
        result = summarize_legacy_cell_grid(tables, {n:(v[1],v[2]) for n,v in before.items()}, chunks())
        if metadata() != before:
            raise ValueError('Legacy grid dimensions changed during read')
        return result


def test_legacy_cell_grid():
    from copy import deepcopy
    tables = {n:[HEADERS] for n in SHEET_NAMES}
    tables[SHEET_NAMES[0]].append(['2026-12-12','0','=literal',''])
    grids = {n:(len(tables[n]),26) for n in SHEET_NAMES}
    chunks = []
    for n in SHEET_NAMES:
        rows = [{'values':[{'userEnteredValue':{'stringValue':v},'formattedValue':v}
                          for v in r]} for r in tables[n]]
        if n == SHEET_NAMES[0]:
            rows[1]['values'][1]['userEnteredValue'] = {'numberValue':0}
            rows[1]['values'][3]['userEnteredValue'] = {'formulaValue':'=""'}
            rows[1]['values'].extend([{}]*19 + [{'userEnteredValue':{'boolValue':True},
                                                 'formattedValue':'TRUE'}])
        chunks.append((n,0,grids[n][0],{'rowData':rows}))
    report = summarize_legacy_cell_grid(tables,grids,chunks)
    assert report['counts']['numberValue'] == report['counts']['formulaValue'] == 1
    assert report['counts']['extraColumnEnteredCells'] == 1
    assert report['displayedValuesMatch'] and report['inMemoryRoundTrip']
    assert not report['persistentBackup'] and not report['publication'] and report['writes'] == 0
    for invalid in (chunks[:-1], [chunks[0],chunks[0],*chunks[1:]]):
        try:
            summarize_legacy_cell_grid(tables,grids,invalid)
        except ValueError:
            continue
        raise AssertionError('Incomplete or duplicated typed grid accepted')
    altered = deepcopy(chunks)
    altered[0][3]['rowData'][1]['values'][1]['formattedValue'] = '1'
    try:
        summarize_legacy_cell_grid(tables,grids,altered)
    except ValueError:
        pass
    else:
        raise AssertionError('Changed displayed cell accepted')
    print('P0_LEGACY_TYPED_GRID_SELF_TEST_OK')


def run_legacy_migration_audit(secret):
    try:
        tables = fetch_sheet(secret, raw_tables=True)
        summary = summarize_legacy_migration(tables)
        typed = fetch_legacy_cell_grid(secret, tables)
    except Exception as exc:
        # Never emit raw data, credentials, response body, or keys to Actions.
        print('P0_LEGACY_FULL_AUDIT_HELD', type(exc).__name__, file=sys.stderr)
        raise SystemExit(1) from None
    print('P0_LEGACY_FULL_AUDIT', json.dumps(summary, ensure_ascii=False, sort_keys=True))
    print('P0_LEGACY_TYPED_GRID_AUDIT', json.dumps(typed, ensure_ascii=False, sort_keys=True))


def test_legacy_migration_audit():
    row = ['2026-12-12','合成','26','F2','1','A','失','1','合成選手',29,
           '埼玉','93','A3','',0,'','B','失','失格','','未照合',
           'https://example.test/result','2026-12-12 21:05:43']
    ranges = [{'range': "'" + n + "'!A1:W1000",
               'values': [HEADERS, row] if i == 0 else [HEADERS]}
              for i, n in enumerate(SHEET_NAMES)]
    tables = legacy_audit_tables(ranges)
    summary = summarize_legacy_migration(tables)
    assert summary['rows'] == summary['uniqueKeys'] == summary['raceKeys'] == 1
    assert summary['populated']['上り'] == 1 and summary['populated']['着差'] == 0
    assert summary['timestamp'] == {'jstUnproven': 1}
    assert summary['writes'] == 0 and not summary['formalPass'] and not summary['publication']
    assert '合成選手' not in json.dumps(summary, ensure_ascii=False)
    assert 'example.test' not in json.dumps(summary)
    for invalid in (ranges[:-1], [ranges[1], ranges[0], *ranges[2:]],
                    [dict(ranges[0], range="'wrong'!A1:W1000"), *ranges[1:]],
                    [dict(ranges[0], values=[]), *ranges[1:]]):
        try:
            legacy_audit_tables(invalid)
        except ValueError:
            continue
        raise AssertionError('Incomplete or mismatched range accepted')
    for invalid in ({SHEET_NAMES[0]: [HEADERS, row]},
                    dict(tables, **{SHEET_NAMES[1]: [HEADERS, row]})):
        try:
            summarize_legacy_migration(invalid)
        except ValueError:
            continue
        raise AssertionError('Incomplete or duplicate audit accepted')
    from unittest.mock import patch
    with patch(__name__ + '.fetch_sheet', return_value=tables) as fetch, \
         patch(__name__ + '.fetch_legacy_cell_grid', return_value={'writes':0}) as typed:
        run_legacy_migration_audit('synthetic')
        fetch.assert_called_once_with('synthetic', raw_tables=True)
        typed.assert_called_once_with('synthetic', tables)
    print('P0_LEGACY_FULL_AUDIT_SELF_TEST_OK')


def test_legacy_result_mapping():
    row = ['2026-12-12','合成','26','F2','1','A','失','1','合成選手',29,
           '埼玉','93','A3','',0,'','B','失','失格','','未照合',
           'https://example.test/result','2026-12-12 21:05:43']
    records = preview_legacy_result_mapping({SHEET_NAMES[0]: [HEADERS,row]})
    result = records[0]
    assert result['raw'] == tuple(row) and len(result['raw']) == 23
    assert result['raw'][14] == 0 and type(result['raw'][14]) is int
    assert result['key'] == ('2026-12-12|26|1','1')
    assert result['directFields']['着順原文'] == '失'
    assert set(result['directFields']) == set(LEGACY_DIRECT_FIELDS)
    assert len(result['directFields']) == 10 and len(result['heldFields']) == 4
    assert '級班' not in result['directFields'] and '取得日時JST' not in result['directFields']
    assert result['formalPass'] is False and result['writes'] == 0
    assert result['status'] == 'HOLD_LEGACY_MAPPING_REVIEW'
    short = row[:-1]
    assert preview_legacy_result_mapping({SHEET_NAMES[0]:[HEADERS,short]})[0]['raw'] == tuple(short)
    for invalid in ({SHEET_NAMES[0]:[HEADERS,row,row]},
                    {SHEET_NAMES[0]:[HEADERS,row],SHEET_NAMES[1]:[HEADERS,row]},
                    {SHEET_NAMES[0]:[list(reversed(HEADERS)),row]},
                    {SHEET_NAMES[0]:[HEADERS,row+['extra']]},
                    {SHEET_NAMES[0]:[HEADERS,['2026-02-30',*row[1:]]]},
                    {SHEET_NAMES[0]:[HEADERS,[*row[:2],'6',*row[3:]]]},
                    {'KI｜日次結果':[HEADERS,row]}):
        try:
            preview_legacy_result_mapping(invalid)
        except ValueError:
            continue
        raise AssertionError('Unsafe legacy mapping accepted')
    print('P0_LEGACY_LOSSLESS_MAPPING_PREVIEW_OK')


def grade_of(records):
    rider_classes={x['選手級班'].upper() for x in records if x['選手級班']}
    grade_raw={x['レース級'].upper() for x in records}
    if any(x.startswith('L') for x in rider_classes) or 'L' in grade_raw:
        return 'ガールズ'
    if any(x.startswith('S') for x in rider_classes) or 'S' in grade_raw:
        return 'S級'
    if rider_classes and all(x=='A3' for x in rider_classes):
        return 'A3'
    if rider_classes and all(x in ('A1','A2') for x in rider_classes):
        return 'A1/A2'
    raise ValueError(f'A grade classification ambiguous: {sorted(rider_classes)}')


def construct(data, date):
    grouped={}
    for d in data:
        k=(d['開催日'],d['場コード'],int(d['R']))
        grouped.setdefault(k,[]).append(d)
    races=[]
    for k, rr in grouped.items():
        if len(rr)>9 or len(rr)<4: raise ValueError(f'Unexpected race size {k}: {len(rr)}')
        g=grade_of(rr)
        if len({x['競輪場'] for x in rr})!=1: raise ValueError(f'Track mismatch for {k}')
        sources={x['出典URL'] for x in rr if x['出典URL']}
        if len(sources)>1: raise ValueError(f'Conflicting result source for {k}')
        races.append(dict(key='|'.join(map(str,k)),date=k[0],track=rr[0]['競輪場'],track_code=k[1],race=k[2],grade=g,size=len(rr),source=next(iter(sources),''),non_numeric=sum(not re.fullmatch(r'\d+',x['着順原文']) for x in rr)))
    races.sort(key=lambda x:(x['date'],int(x['track_code']),x['race']),reverse=True)
    summary=Counter(x['grade'] for x in races)
    latest=max(x['date'] for x in races)
    result={'schema':'ki-public-results-index-v1','origin_sheet':SHEET_NAME,'source_snapshot_date':date,'latest_race_date':latest,'official_result_independent_audit':'incomplete','notes':'Read-only Google Sheets V96–V99 combined snapshot. Not live prediction data or proof of official validation.','summary':{'races':len(races),'rider_rows':len(data),'by_grade':dict(summary)},'races':races}
    # Preserve legacy column positions; append raw source fields only.
    rider_rows=[[x[k] for k in ['選手名','府県','期別','開催日','競輪場','場コード','R','着順原文','車番','選手級班','決まり手','出典URL','S/B','上り']] for x in data]
    ident={(x[0].replace(' ', '').replace('　',''),x[1],x[2]) for x in rider_rows}
    rider={'schema':'ki-rider-results-v1','snapshotDate':date,'latestEventDate':latest,'sourceTab':SHEET_NAME,'verificationNote':'収録データの集計。公式結果との全件独立照合未完了。公式選手IDは公開データに含めていない。','columns':RIDER_COLUMNS,'summary':{'rows':len(rider_rows),'riders':len(ident),'races':len(races)},'rows':rider_rows}
    return result,rider


def research_results_unchanged(index, rider, old_index, old_rider):
    """Treat a timestamp-only refresh as no content change, for both feeds together."""
    if (old_index.get('schema') != 'ki-public-results-index-v1'
            or old_rider.get('schema') != 'ki-rider-results-v1'
            or not old_index.get('source_snapshot_date')
            or not old_rider.get('snapshotDate')):
        return False
    return (dict(index, source_snapshot_date=old_index['source_snapshot_date']) == old_index
            and dict(rider, snapshotDate=old_rider['snapshotDate']) == old_rider)


def validate_against_existing(result,rider,root,allow_drop=False):
    if result['summary']['races'] != rider['summary']['races'] or result['summary']['rider_rows'] != rider['summary']['rows']:
        raise ValueError('Public feed cross-check mismatch')
    for path,newcount in [('results-feed-v1.json',result['summary']['races']),('rider-results-feed-v1.json',rider['summary']['rows'])]:
        p=root/path
        if not p.is_file():
            raise ValueError(f'No baseline feed {path}: refuse first write without baseline')
        old=json.loads(p.read_text(encoding='utf-8'))
        oldcount = old['summary']['races'] if path == 'results-feed-v1.json' else old['summary']['rows']
        if not allow_drop and newcount<oldcount:
            raise ValueError(f'Count decreased for {path}: {oldcount} -> {newcount}. Review source, not auto-overwrite.')
        if result['latest_race_date'] < (old.get('latest_race_date') or old.get('latestEventDate') or ''):
            raise ValueError('Newest race date regressed')
    # Existing row identities must remain: append-only auto-publishing.
    prev=json.loads((root/'rider-results-feed-v1.json').read_text(encoding='utf-8'))
    old_columns=prev['columns']
    if len(set(old_columns)) != len(old_columns) or any(c not in rider['columns'] for c in old_columns):
        raise ValueError('Previous feed columns missing or ambiguous')
    projection=[rider['columns'].index(c) for c in old_columns]
    if any(len(x)!=len(old_columns) for x in prev['rows']) or any(len(x)!=len(rider['columns']) for x in rider['rows']):
        raise ValueError('Feed column count mismatch')
    previous={tuple(x) for x in prev['rows']}
    now={tuple(x[i] for i in projection) for x in rider['rows']}
    if not allow_drop and not previous.issubset(now):
        raise ValueError(f'{len(previous-now)} prior rows changed/disappeared: manual review required')
    # Do not publish invalid or empty track/date or unverified official ID.
    if len(now) != len(rider['rows']): raise ValueError('Duplicate full rider rows')


LINE_HEADERS=['レースID','開催日','競輪場','R','級班','車番','選手名','府県','期別','事前ライン','事前位置','結果着順','結果照合状態','取得時刻(JST)','参照URL']

def fetch_line_sheet(secret):
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    creds=service_account.Credentials.from_service_account_info(json.loads(secret),scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    session=AuthorizedSession(creds)
    url='https://sheets.googleapis.com/v4/spreadsheets/'+SHEET_ID+'/values:batchGet'
    response=session.get(url,params={'ranges':"'AI事前出走スナップ'!A1:O"},timeout=45)
    response.raise_for_status()
    return response.json()['valueRanges'][0]['values']

def construct_lines(values, date):
    if not values or [cleaned(x) for x in values[0]]!=LINE_HEADERS:
        raise ValueError('Line snapshot header mismatch')
    grouped={}
    for raw in values[1:]:
        if not any(cleaned(x) for x in raw): continue
        if len(raw)>15: raise ValueError('Unexpected line snapshot columns')
        v=[cleaned(x) for x in raw]+['']*(15-len(raw))
        rid,day,track,race,grade,num,name,pref,period,line,role,finish,status,captured,source=v
        if not re.fullmatch(r'20\d{6}\d{4}',rid) or not re.fullmatch(r'20\d\d-\d\d-\d\d',day) or not race.isdigit() or not 1<=int(race)<=12 or not num.isdigit() or not 1<=int(num)<=7 or not all([track,grade,name,line,role,captured,source]):
            raise ValueError('Invalid line snapshot row '+rid)
        if not source.startswith('https://'): raise ValueError('Invalid line source '+rid)
        if captured[:10]>day: raise ValueError('Snapshot captured after race date '+rid)
        if line=='単騎': members=[int(num)]
        elif re.fullmatch(r'[1-7](?:-[1-7])*',line): members=list(map(int,line.split('-')))
        else: raise ValueError('Unknown lineup format '+rid)
        if int(num) not in members or len(set(members))!=len(members): raise ValueError('Invalid lineup members '+rid)
        expected='単騎' if len(members)==1 else ('先頭' if members[0]==int(num) else '番手' if members[1]==int(num) else str(members.index(int(num))+1)+'番手')
        if role!=expected: raise ValueError('Line position mismatch '+rid)
        r=grouped.setdefault(rid,dict(id=rid,date=day,track=track,race=int(race),grade=grade,captured=captured,source=source,riders=[]))
        if (r['date'],r['track'],r['race'],r['grade'],r['captured'],r['source'])!=(day,track,int(race),grade,captured,source): raise ValueError('Snapshot metadata conflict '+rid)
        r['riders'].append(dict(number=int(num),name=name,prefecture=pref,period=period,line=members,position=role,identityComplete=bool(pref and period),finishRaw=finish,resultStatus=status))
    for rid,r in grouped.items():
        rr=r['riders']
        if sorted(x['number'] for x in rr)!=list(range(1,8)): raise ValueError('Incomplete or duplicate seven-rider snapshot '+rid)
        by={x['number']:x for x in rr}
        for x in rr:
            if any(by[n]['line']!=x['line'] for n in x['line']): raise ValueError('Inconsistent line membership '+rid)
        r['riders'].sort(key=lambda x:x['number'])
    return dict(schema='ki-line-snapshots-v1',snapshotDate=date,sourceTab='AI事前出走スナップ',verificationNote='台帳由来の事前並び。発走前取得の独立確認・公式結果との独立照合は未完了。実際の隊列ではない。',summary=dict(races=len(grouped),rider_rows=sum(len(r['riders']) for r in grouped.values())),races=sorted(grouped.values(),key=lambda x:x['id'],reverse=True))


ID_HEADERS=['選手名（原文）','府県（原文）','期別','結果行数','最初の記録日','最後の記録日','公式登録番号（文字列）','照合状態','公式照合URL','照合日','照合メモ']

def fetch_id_sheet(secret):
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    creds=service_account.Credentials.from_service_account_info(json.loads(secret),scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    response=AuthorizedSession(creds).get('https://sheets.googleapis.com/v4/spreadsheets/'+SHEET_ID+'/values:batchGet',params={'ranges':"'選手ID照合台帳'!A1:K",'valueRenderOption':'FORMATTED_VALUE'},timeout=45)
    response.raise_for_status()
    return response.json()['valueRanges'][0]['values']

def id_key(r):
    norm=lambda x: re.sub(r'\s+','',cleaned(x))
    p=norm(r['prefecture'])
    p={'神奈川':'神奈','北海道':'北海','和歌山':'和歌'}.get(p,p)
    return (norm(r['name']), p, re.sub(r'期$', '', norm(r['period'])))

def research_id_official_source(source, rid):
    """Extract the single exact official URL from legacy two-source ledger cells."""
    parts = [part.strip() for part in source.split(';')]
    if len(parts) not in (1, 2) or len(set(parts)) != len(parts):
        raise ValueError('Invalid research ID source list')
    official = []
    for part in parts:
        match = re.fullmatch(r'https://([A-Za-z0-9.-]+)/[^\s]+', part)
        if not match:
            raise ValueError('Invalid research ID source URL')
        host = match.group(1).lower()
        if host in ('keirin.jp', 'www.keirin.jp'):
            if not re.fullmatch(r'https://(?:www\.)?keirin\.jp/(?:pc|sp)/racerprofile\?snum='+rid, part):
                raise ValueError('Mismatched official research ID URL')
            official.append(part)
    if len(official) != 1:
        raise ValueError('Exactly one matching official research ID URL required')
    return official[0]


def legacy_research_id_hold(record, source, formal):
    """Hold only already-published legacy identities; never invent official URLs."""
    parts = [part.strip() for part in source.split(';')]
    if len(parts) != 2 or len(set(parts)) != 2:
        return False
    hosts = []
    for part in parts:
        match = re.fullmatch(r'https://([A-Za-z0-9.-]+)/[^\s]+', part)
        if not match:
            return False
        host = match.group(1).lower().removeprefix('www.')
        if host == 'keirin.jp' or host.endswith('.keirin.jp'):
            return False
        hosts.append(host)
    if len(set(hosts)) != 2 or not formal:
        return False
    proof = formal.get('officialVerification', {})
    return (formal.get('id') == record['id']
            and id_key(formal) == id_key(record)
            and formal.get('verifiedDate') == record['verifiedDate']
            and proof.get('status') == 'verified'
            and proof.get('method') == 'two_distinct_sites_agree'
            and set(proof.get('fields', [])) == {'name','prefecture','period','id'}
            and sorted(proof.get('matchingSources', [])) == sorted(parts)
            and formal.get('source') == proof.get('source')
            and formal.get('source') in parts)


def construct_ids(values,date,formal_ids=None):
    if not values or [cleaned(x) for x in values[0]]!=ID_HEADERS:
        raise ValueError('ID ledger header mismatch')
    records=[]; ids=set(); keys=set()
    held=[]
    formal_by_id={}
    for formal in (formal_ids or []):
        if formal['id'] in formal_by_id:
            raise ValueError('Duplicate formal ID baseline')
        formal_by_id[formal['id']]=formal
    for raw in values[1:]:
        v=[cleaned(x) for x in raw]+['']*max(0,11-len(raw))
        if v[7]!='公式照合済': continue
        if len(v)!=11: raise ValueError('Unexpected ID ledger columns')
        name,pref,period,_,_,_,rid,status,source,verified,_=v
        if not name or not pref or not re.fullmatch(r'\d+期?',period) or not re.fullmatch(r'\d{6}',rid):
            raise ValueError('Invalid official ID row: '+name)
        if not re.fullmatch(r'20\d\d-\d\d-\d\d',verified): raise ValueError('Invalid ID verification date: '+name)
        r=dict(name=name,prefecture=pref,period=period,id=rid,source=source,verifiedDate=verified)
        key=id_key(r)
        if rid in ids or key in keys: raise ValueError('Duplicate official ID or identity: '+name)
        ids.add(rid);keys.add(key)
        try:
            r['source'] = research_id_official_source(source, rid)
        except ValueError as exc:
            if legacy_research_id_hold(r, source, formal_by_id.get(rid)):
                held.append(rid)
                continue
            raise ValueError('Invalid official ID row: '+name+': '+str(exc)) from exc
        records.append(r)
    if not records: raise ValueError('Empty official ID feed')
    note='台帳記録で公式照合済の行のみ。プロフィールの独立再照合は今回未実施。'
    if held:
        note += ' 旧2媒体の正式IDは保持し、公式URL未記載の'+str(len(held))+'件は研究用配信から保留。'
        print('RESEARCH_ID_LEGACY_HOLD '+','.join(held))
    return dict(schema='ki-official-rider-ids-v1',snapshotDate=date,sourceTab='選手ID照合台帳',verificationNote=note,summary=dict(rows=len(records)),riders=records)

def validate_id_baseline(old,new):
    current={r['id']:id_key(r) for r in new['riders']}
    for r in old['riders']:
        if current.get(r['id'])!=id_key(r):
            raise ValueError('Previously published ID missing or identity changed: '+r['id'])


def refresh_research_lines(secret, root, stamp, *, read_lines=fetch_line_sheet):
    """Existing legacy research line scope only; no result ledger or source acquisition."""
    baseline=root/'line-snapshots-feed-v1.json'
    if not baseline.is_file():
        raise ValueError('Missing research line baseline')
    old=json.loads(baseline.read_text(encoding='utf-8'))
    if old.get('schema') != 'ki-line-snapshots-v1':
        raise ValueError('Research line baseline schema mismatch')
    feed=construct_lines(read_lines(secret),stamp)
    if not {r['id'] for r in old['races']}.issubset({r['id'] for r in feed['races']}):
        raise ValueError('Previously published line snapshot missing')
    if dict(feed,snapshotDate=old['snapshotDate']) == old:
        print('LINE_FEED_UNCHANGED')
        return
    write_atomic(baseline,feed)
    print(f'LINE_FEED {feed["summary"]}')


def refresh_research_ids(secret, root, stamp, *, read_ids=fetch_id_sheet):
    """Publish only the existing research ID scope, independent of result tabs."""
    formal_ids=json.loads((root/'verified-rider-ids-feed-v1.json').read_text(encoding='utf-8'))['riders']
    baseline=root/'rider-ids-feed-v1.json'
    if not baseline.is_file():
        raise ValueError('Missing research ID baseline')
    old=json.loads(baseline.read_text(encoding='utf-8'))
    if old.get('schema') != 'ki-official-rider-ids-v1':
        raise ValueError('Research ID baseline schema mismatch')
    feed=construct_ids(read_ids(secret),stamp,formal_ids)
    validate_id_baseline(old,feed)
    if dict(feed,snapshotDate=old['snapshotDate']) == old:
        print('ID_FEED_UNCHANGED')
        return
    write_atomic(baseline,feed)
    print(f'ID_FEED {feed["summary"]}')


def write_atomic(path, payload):
    data=json.dumps(payload,ensure_ascii=False,separators=(',',':'))+'\n'
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',dir=path.parent,delete=False) as f:
        f.write(data); temp=f.name
    os.replace(temp,path)



def status_source_ranges(scope):
    legacy = [('V100収集状態台帳', 'A1:L'), ('AIレース品質監査', 'G1:H7'),
              ('AIライン接続監査', 'A5:B7')]
    identity = [('選手ID照合台帳', 'A1:H')]
    if scope == 'legacy':
        return legacy
    if scope == 'identity':
        return identity
    if scope == 'all':
        return legacy + identity
    raise ValueError('Unknown status snapshot scope')


def identity_status_fields(ledger):
    if not ledger or ledger[0] != ID_HEADERS[:8]:
        raise ValueError('ID ledger status header mismatch')
    people = [r for r in ledger[1:] if r and r[0]]
    labels = ['公式照合済','照合済','未照合']
    if not people or any(len(r) < 8 or r[7] not in labels for r in people):
        raise ValueError('Unknown ID ledger state')
    counts = Counter(r[7] for r in people)
    return dict(total=len(people), states=[dict(label=k,count=counts[k]) for k in labels])


def refresh_status_snapshots(secret, root, *, scope='all'):
    """Independent read-only source scopes; retain the existing combined CLI."""
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    from zoneinfo import ZoneInfo
    creds = service_account.Credentials.from_service_account_info(
        json.loads(secret), scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    names = status_source_ranges(scope)
    response = AuthorizedSession(creds).get(
        'https://sheets.googleapis.com/v4/spreadsheets/' + SHEET_ID + '/values:batchGet',
        params=[('ranges', "'" + n + "'!" + span) for n, span in names] +
               [('valueRenderOption', 'FORMATTED_VALUE')], timeout=45)
    response.raise_for_status()
    ranges = response.json()['valueRanges']
    if len(ranges) != len(names):
        raise ValueError('Status source ranges missing')
    updates = status_fields(scope, [x['values'] for x in ranges])
    write_status_snapshots(root, updates, datetime.now(ZoneInfo('Asia/Tokyo')).strftime('%Y-%m-%d'))


def status_fields(scope, values):
    if len(values) != len(status_source_ranges(scope)):
        raise ValueError('Status source ranges missing')
    if scope == 'identity':
        return {'ledger-status-snapshot-v1.json': identity_status_fields(values[0])}
    v100, quality, line = values[:3]
    def number(v):
        raw = str(v).replace(',', '').strip()
        if not re.fullmatch(r'\d+', raw):
            raise ValueError('Invalid aggregate number')
        return int(raw)
    def labelled(rows, labels):
        pairs = {}
        for row in rows:
            if not row or row[0] not in labels:
                continue
            if len(row) < 2 or row[0] in pairs:
                raise ValueError('Missing value or duplicate status summary label')
            pairs[row[0]] = number(row[1])
        if set(pairs) != set(labels):
            raise ValueError('Status summary label mismatch')
        return [pairs[k] for k in labels]
    if v100[0] != ['開催キー','開催日','競輪場','場コード','グレード','通常結果R','中止R','選手行','最終保存R','途中欠落R','収集状態','独立照合状態']:
        raise ValueError('V100 header mismatch')
    meetings = [r for r in v100[1:] if r and r[0]]
    if not meetings or any(len(r) < 12 for r in meetings) or len({r[0] for r in meetings}) != len(meetings):
        raise ValueError('Incomplete or duplicate V100 meeting')
    q = labelled(quality, ['レースキー数','7車・着順整合（暫定）','勝者数または着順に要確認','出走人数が7人以外（追加確認）'])
    l = labelled(line, ['監査対象数','並び記録あり・V99未接続','V99にレース行あり'])
    if q[0] != sum(q[1:]) or l[1] + l[2] > l[0]:
        raise ValueError('Status totals inconsistent')
    collection = dict(source='V100収集状態台帳', meetings=len(meetings),
                      regularRaces=sum(number(r[5]) for r in meetings),
                      cancelledRaces=sum(number(r[6]) for r in meetings),
                      riderRows=sum(number(r[7]) for r in meetings),
                      independentReviewNotPerformed=sum(r[11]=='未実施' for r in meetings))
    updates = {
        'collection-status-snapshot-v1.json': dict(collection=collection,
            quality=dict(source='AIレース品質監査',scope='V99',races=q[0],provisional=q[1],needsFinishReview=q[2],otherFieldSize=q[3]),
            line=dict(source='AIライン接続監査',targets=l[0],unconnectedWithFormation=l[1],matchedV99=l[2]))
    }
    if scope == 'all':
        updates['ledger-status-snapshot-v1.json'] = identity_status_fields(values[3])
    return updates


def write_status_snapshots(root, updates, stamp):
    staged = []
    for name, fields in updates.items():
        path = root/name
        old = json.loads(path.read_text(encoding='utf-8'))
        if not set(fields).issubset(old) or 'snapshotDate' not in old or 'mode' not in old:
            raise ValueError('Status baseline schema mismatch')
        new = dict(old, **fields, mode='automated-read-only-snapshot')
        if new != old:
            new['snapshotDate'] = stamp
            staged.append((path, new))
    for path, payload in staged:
        write_atomic(path, payload)
        print('STATUS_UPDATED', path.name)
    print('STATUS_CHANGED_FILES', len(staged))



def jra_master_status_counts(horses):
    """Classify recorded evidence status, not independently verified truth."""
    counts = dict(officialRecorded=0, workRecorded=0, hold=0, unknown=0)
    official = {
        'JRA競走馬情報確認・父母母父照合済み',
        'JRA競走馬情報・出馬表照合済み',
        'JRA公式競走馬情報・公式ID・父母母父確認済み／生産者ID・調教師ID未取得',
    }
    work = {
        'Work照合記録：JRA公式結果・プロフィール照合済み／原本ID・馬名再照合済み',
        'Work照合記録：JRA公式出馬表・プロフィール照合済み／近走原本ID・馬名再照合済み。独立再取得なし。',
    }
    for row in horses:
        status = row.get('検証状態', '')
        if status.startswith('再照合保留'):
            key = 'hold'
        elif status in official:
            key = 'officialRecorded'
        elif status in work:
            key = 'workRecorded'
        else:
            key = 'unknown'
        counts[key] += 1
    return dict(counts, total=len(horses), independentlyVerified=None)


def preview_jra_volume(secret):
    """Read-only aggregate preview; never writes a file or logs source rows."""
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    specs = [
        ('全レース台帳', 'Z', ['レースID','開催日','競馬場','開催回','日次','R','レース名','競走区分','年齢条件','クラス','芝ダート障害','距離m','コース','馬場状態','天候','頭数','ペース','前半3F','後半3F','勝ち時計','1着馬ID','2着馬ID','3着馬ID','取得日','出典URL','検証状態']),
        ('全出走馬成績', 'AA', ['レースID','馬ID','馬番','枠番','馬名','年齢','性別','斤量','騎手','調教師','着順','走破時計','着差','1角','2角','3角','4角','上がり3F','人気','馬体重','増減','父','母','母父','取得日','出典URL','検証状態']),
        ('馬マスター', 'M', ['公式馬ID','馬名','性別','生年月日','父','母','母父','生産者ID','調教師ID','現役状態','出典URL','取得日','検証状態']),
        ('コースマスター', 'O', ['コースID','競馬場','コース','種別','回り','一周m','直線m','高低差m','幅最小m','幅最大m','距離原文','諸元原文','出典URL','取得日','検証状態'])
    ]
    creds = service_account.Credentials.from_service_account_info(
        json.loads(secret), scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    with AuthorizedSession(creds) as session:
        response = session.get('https://sheets.googleapis.com/v4/spreadsheets/1pOure7IU_kS9EL1wmg4yDQaJGBw40YBagO3yfsxpcq4/values:batchGet',
            params=[('ranges', "'" + name + "'!A1:" + end) for name,end,_ in specs], timeout=60)
        if response.status_code != 200:
            raise ValueError('JRA preview HTTP ' + str(response.status_code))
        ranges = response.json()['valueRanges']
    if len(ranges) != len(specs):
        raise ValueError('JRA preview missing range')
    tables = []
    for (name, _, headers), item in zip(specs, ranges):
        values = item.get('values', [])
        if not values or values[0] != headers:
            raise ValueError('JRA preview header mismatch: ' + name)
        tables.append([dict(zip(headers, [cleaned(x) for x in row] + [''] * (len(headers)-len(row))))
                       for row in values[1:] if any(cleaned(x) for x in row)])
    race_ledger, results, horses, tracks = tables
    def unique(rows, fields):
        keys = [tuple(row[k] for k in fields) for row in rows]
        if any(not all(k) for k in keys) or len(keys) != len(set(keys)):
            raise ValueError('JRA preview missing or duplicate key')
        return len(keys)
    totals = dict(results=unique(results, ['レースID','馬番']),
                  horses=unique(horses, ['公式馬ID']),
                  tracks=unique(tracks, ['コースID']))
    unique(race_ledger, ['レースID'])
    race_counts = Counter(row['レースID'] for row in results)
    if any(not row['頭数'].isdigit() for row in race_ledger):
        raise ValueError('JRA race headcount missing or invalid')
    simple = sum(race_counts[row['レースID']] == int(row['頭数']) for row in race_ledger)
    print('JRA_HEADCOUNT_PREVIEW', json.dumps(dict(numerator=simple,denominator=len(race_ledger)),ensure_ascii=False))
    # Only explicit non-starters, never race interruptions or disqualifications.
    nonstarters = Counter(row['レースID'] for row in results if row['着順'] in ('取消','除外'))
    adjusted = sum(race_counts[row['レースID']] - nonstarters[row['レースID']] == int(row['頭数']) for row in race_ledger)
    print('JRA_ADJUSTED_HEADCOUNT_PREVIEW', json.dumps(dict(numerator=adjusted,denominator=len(race_ledger),explicitNonstarters=sum(nonstarters.values())),ensure_ascii=False))

    master_status = jra_master_status_counts(horses)
    print('JRA_MASTER_STATUS_PREVIEW', json.dumps(master_status, ensure_ascii=False))
    totals['pedigree'] = sum(all(row[k] for k in ('父','母','母父')) for row in horses)
    race_dates = {row['レースID']: row['開催日'] for row in race_ledger}
    if any(row['レースID'] not in race_dates for row in results):
        raise ValueError('JRA result missing race ledger key')
    from datetime import date
    days = {date.fromisoformat(race_dates[row['レースID']]).isoformat() for row in results}
    period = dict(first=min(days) if days else None, last=max(days) if days else None, days=len(days))
    print('JRA_VOLUME_PREVIEW', json.dumps(totals, ensure_ascii=False))
    master = {row['公式馬ID']: row for row in horses}
    denominator = len(results)
    quality = {field: {'numerator': sum(bool(row[field]) for row in results), 'denominator': denominator}
               for field in ('騎手','調教師','走破時計','上がり3F','馬ID')}
    matched = [row for row in results if row['馬ID'] and row['馬ID'] in master]
    quality['馬マスター結合'] = {'numerator': len(matched), 'denominator': denominator}
    quality['血統充足'] = {'numerator': sum(all(row[k] for k in ('父','母','母父')) for row in results), 'denominator': denominator}
    print('JRA_QUALITY_PREVIEW', json.dumps(quality, ensure_ascii=False))

    print('JRA_VOLUME_PREVIEW_ONLY; no files written; full quality and save-date definitions pending')
    return dict(totals=totals,quality=quality,masterStatus=master_status,period=period,headcount=dict(numerator=simple,denominator=len(race_ledger)),adjusted=dict(numerator=adjusted,denominator=len(race_ledger)))



def formal_event_day(key):
    from datetime import date
    parts = key.split('|')
    if len(parts) != 3 or not re.fullmatch(r'\d{2}', parts[1]) or not re.fullmatch(r'[1-9]|1[0-2]', parts[2]):
        raise ValueError('invalid formal race key format')
    return date.fromisoformat(parts[0]).isoformat()


def preview_ki_verified_volume(root):
    """Count actual formal feed arrays independently; no publication."""
    def load(name):
        return json.loads((root / name).read_text(encoding='utf-8'))
    races = load('verified-results-feed-v1.json')
    lines = load('verified-line-snapshots-feed-v1.json')
    ids = load('verified-rider-ids-feed-v1.json')
    riders = load('verified-rider-results-feed-v1.json')
    def unique(records, field):
        keys = [r[field] for r in records]
        if not all(keys) or len(keys) != len(set(keys)):
            raise ValueError('Formal feed key missing or duplicated')
        return set(keys)
    rk = unique(races['races'], 'key')
    lk = unique(lines['races'], 'key')
    ik = unique(ids['riders'], 'id')
    columns = riders['columns']
    if len(columns) != len(set(columns)) or any(len(row) != len(columns) for row in riders['rows']):
        raise ValueError('Formal rider column mismatch')
    rr = [dict(zip(columns,row)) for row in riders['rows']]
    keys = [(r['date'],r['trackCode'],r['race'],r['number']) for r in rr]
    if len(keys) != len(set(keys)) or any(not all(k) for k in keys):
        raise ValueError('Formal rider key missing or duplicated')
    # Preserve the published quantity metric: whitespace only, no prefecture aliases.
    def volume_identity(r):
        return tuple(re.sub(r'\s+', '', str(r[k])) for k in ('name','prefecture','period'))
    identity = {volume_identity(r) for r in ids['riders']}
    if len(identity) != len(ik):
        raise ValueError('Formal ID identity duplicate')
    people = {volume_identity(r) for r in rr}
    counts = dict(races=len(rk), lines=len(lk), identity=len(ik), riderRows=len(rr),
                  lineJoin={'numerator':len(rk & lk),'denominator':len(rk)},
                  idRowJoin={'numerator':sum(volume_identity(r) in identity for r in rr),'denominator':len(rr)},
                  idPersonJoin={'numerator':len(people & identity),'denominator':len(people)})
    if (len(rk),len(lk),len(ik),len(rr)) != (races['summary']['races'],lines['summary']['races'],ids['summary']['rows'],riders['summary']['rows']):
        raise ValueError('Formal feed summary mismatch')
    from datetime import date
    days = {formal_event_day(key) for key in rk}
    counts['period'] = dict(first=min(days) if days else None,
                            last=max(days) if days else None, days=len(days))
    print('KI_VERIFIED_VOLUME_PREVIEW', json.dumps(counts, ensure_ascii=False))
    return counts



def ki_ledger_names(include_legacy=True):
    """The independent path never requests legacy GAS-backed tabs."""
    return ['KI｜日次出走表','KI｜日次結果'] + (['V99選手結果蓄積'] if include_legacy else [])


def preview_ki_ledger_volume(secret, *, include_legacy=True):
    """Read existing daily ledgers, optionally retaining the legacy diagnostic."""
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession
    names = ki_ledger_names(include_legacy)
    creds = service_account.Credentials.from_service_account_info(
        json.loads(secret), scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    with AuthorizedSession(creds) as session:
        response = session.get('https://sheets.googleapis.com/v4/spreadsheets/'+SHEET_ID+'/values:batchGet',
            params=[('ranges', "'"+name+"'!A1:AZ") for name in names], timeout=60)
        if response.status_code != 200:
            raise ValueError('KI ledger preview HTTP '+str(response.status_code))
        ranges = response.json()['valueRanges']
    return summarize_ki_ledgers(names, ranges)


def daily_collection_observation(entries, results):
    """Observe stored daily coverage without V100 or an external schedule.

    Inputs are already validated unique daily key -> identity tuples.
    Observed meetings and complete-looking car sets are NOT official
    schedules, cancellations, successful collection or formal PASS.
    """
    def grouped(records):
        races = {}
        for key, identity in records.items():
            races.setdefault(key[:3], {})[key[3]] = identity
        return races

    a, b = grouped(entries), grouped(results)
    shared = a.keys() & b.keys()
    buckets = dict(entryOnly=len(a.keys()-b.keys()), resultOnly=len(b.keys()-a.keys()),
                   sharedCarSetMismatch=0, sharedFieldShapeReview=0,
                   sharedIdentityMismatch=0, sharedIdentityUnproven=0,
                   sharedCompleteShapeAndIdentityMatch=0)
    for key in shared:
        left, right = a[key], b[key]
        if left.keys() != right.keys():
            buckets['sharedCarSetMismatch'] += 1
        elif len(left) not in (7,9) or set(left) != set(range(1,len(left)+1)):
            buckets['sharedFieldShapeReview'] += 1
        elif any(all(left[c]) and all(right[c]) and left[c] != right[c] for c in left):
            buckets['sharedIdentityMismatch'] += 1
        elif any(not all(left[c]) or not all(right[c]) for c in left):
            buckets['sharedIdentityUnproven'] += 1
        else:
            buckets['sharedCompleteShapeAndIdentityMatch'] += 1
    union = a.keys() | b.keys()
    if sum(buckets.values()) != len(union):
        raise ValueError('Daily collection observation partition mismatch')
    return dict(observedMeetings=len({k[:2] for k in union}),
                entryMeetings=len({k[:2] for k in a}),
                resultMeetings=len({k[:2] for k in b}),
                entryRaces=len(a), resultRaces=len(b), sharedRaces=len(shared),
                observedRaces=len(union), entryRows=len(entries), resultRows=len(results),
                buckets=buckets, expectedRaces=None, cancelledRaces=None,
                collectionComplete=None, formalPass=False, writes=0,
                legacyReadRequired=False, publication=False)


def test_daily_collection_observation():
    def records(race, cars, name='合成', region='静岡', term='115'):
        return {('2026-12-12',38,race,c):(name+str(c),region,term) for c in cars}
    seven = range(1,8)
    a = {**records(1,seven), **records(2,seven), **records(4,seven),
         **records(5,range(1,7)), **records(6,seven), **records(7,seven)}
    b = {**records(1,seven), **records(3,seven), **records(4,range(1,7)),
         **records(5,range(1,7)), **records(6,seven,'別人'),
         **records(7,seven,region='')}
    s = daily_collection_observation(a,b)
    assert s['observedMeetings'] == 1 and s['observedRaces'] == 7
    assert s['entryRaces'] == s['resultRaces'] == 6 and s['sharedRaces'] == 5
    assert all(v == 1 for v in s['buckets'].values())
    assert s['expectedRaces'] is s['cancelledRaces'] is s['collectionComplete'] is None
    assert s['formalPass'] is False and s['writes'] == 0 and not s['publication']
    assert '合成' not in json.dumps(s,ensure_ascii=False)
    empty = daily_collection_observation({}, {})
    assert empty['observedRaces'] == 0 and empty['collectionComplete'] is None
    other_day = {('2026-12-13',38,1,c):v for (_,_,_,c),v in records(1,seven).items()}
    assert daily_collection_observation(records(1,seven),other_day)['observedMeetings'] == 2
    print('P0_INDEPENDENT_DAILY_COLLECTION_OBSERVATION_OK')


def summarize_ki_ledgers(names, ranges):
    """Pure validation and counting; no network or output file writes."""
    if names not in (ki_ledger_names(True), ki_ledger_names(False)) or len(ranges) != len(names):
        raise ValueError('KI ledger preview missing or unexpected range')
    identities = {}
    summaries = {}
    line_count = 0
    for name,item in zip(names,ranges):
        values = item.get('values',[])
        if not values or not any(values[0]):
            raise ValueError('KI ledger missing header')
        rows = [r for r in values[1:] if any(cleaned(x) for x in r)]
        print('KI_LEDGER_RAW_PREVIEW', json.dumps({'tab':name,'nonblankRows':len(rows)},ensure_ascii=False))
        headers = values[0]
        expected = {
            'KI｜日次出走表': ['開催日','場コード','競輪場','R','級班','車番','選手名','府県','期別','発走前ライン','元URL','取得日時JST','収集状態','レースキー','ソースID'],
            'KI｜日次結果': ['開催日','場コード','競輪場','R','級班','車番','選手名','府県','期別','着順原文','決まり手','個人状況・例外','元URL','取得日時JST','レースキー'],
            'V99選手結果蓄積': HEADERS
        }[name]
        if headers != expected:
            raise ValueError('KI ledger header mismatch: '+name)
        keys = Counter()
        invalid = 0
        identity_rows = {}
        dates = set()
        for row in rows:
            d = dict(zip(headers,[cleaned(x) for x in row]+['']*max(0,len(headers)-len(row))))
            day,code,race,num = (d[k] for k in ('開催日','場コード','R','車番'))
            if not (re.fullmatch(r'20[0-9]{2}-[0-9]{2}-[0-9]{2}',day) and code.isdigit() and race.isdigit() and num.isdigit() and 1<=int(race)<=12 and 1<=int(num)<=9 and d['選手名']):
                invalid += 1
                continue
            # Daily ledgers already carry the canonical race key. Do not count
            # a row or join identities by reconstructed columns if it disagrees.
            # Keep the legacy V99 diagnostic definition unchanged.
            if name in ki_ledger_names(False):
                try:
                    valid_day = datetime.strptime(day, '%Y-%m-%d').strftime('%Y-%m-%d') == day
                except ValueError:
                    valid_day = False
                if (not valid_day or not re.fullmatch(r'[0-9]{1,2}', code)
                        or not 1 <= int(code) <= 99 or not d['競輪場']
                        or d['レースキー'] != f'{day}|{int(code):02d}|{int(race)}'
                        or any(cleaned(x) for x in row[len(headers):])):
                    invalid += 1
                    continue
            key = (day,int(code),int(race),int(num))
            keys[key] += 1
            dates.add(day)
            identity_rows[key] = tuple(re.sub(r'\s+', '', d[k]) for k in ('選手名','府県','期別'))
            if name == names[0] and d['発走前ライン']:
                line_count += 1
        if rows and not keys:
            raise ValueError('KI ledger has no valid keys: '+name)
        print('KI_LEDGER_KEY_PREVIEW',json.dumps(dict(tab=name,uniqueKeys=len(keys),duplicateRows=sum(keys.values())-len(keys),invalidRows=invalid,races=len({k[:3] for k in keys})),ensure_ascii=False))

        if invalid or sum(keys.values()) != len(keys):
            raise ValueError('KI ledger invalid or duplicate keys: '+name)
        if name == 'V99選手結果蓄積':
            legacy = normalize(values)
            legacy_keys = {(d['開催日'], int(d['場コード']), int(d['R']), int(d['車番'])) for d in legacy}
            print('V99_SAME_SNAPSHOT_COMPARISON', json.dumps(dict(
                legacyRows=len(legacy), keyValidRows=len(keys),
                legacyOnly=len(legacy_keys-set(keys)), keyValidOnly=len(set(keys)-legacy_keys),
                normalizedLegacyDuplicates=len(legacy)-len(legacy_keys),
                historicalBaselineComparable=False), ensure_ascii=False))
        identities[name] = identity_rows
        summaries[name] = dict(rows=len(keys),races=len({k[:3] for k in keys}),first=min(dates) if dates else None,last=max(dates) if dates else None,days=len(dates))
        print('KI_LEDGER_PERIOD_PREVIEW',json.dumps(dict(tab=name,first=min(dates) if dates else None,last=max(dates) if dates else None,days=len(dates)),ensure_ascii=False))
    entries, results = identities[names[0]], identities[names[1]]
    joined = sum(1 for k,v in results.items() if all(v) and entries.get(k)==v)
    print('KI_DAILY_QUALITY_PREVIEW',json.dumps(dict(lineField=dict(numerator=line_count,denominator=len(entries)),identityJoin=dict(numerator=joined,denominator=len(results))),ensure_ascii=False))
    observation = daily_collection_observation(entries,results)
    print('KI_DAILY_COLLECTION_OBSERVATION',json.dumps(observation,ensure_ascii=False,sort_keys=True))
    print('KI_LEDGER_RAW_PREVIEW_ONLY; key-valid counts are provisional; no writes')
    return dict(ledgers=summaries,lineField=dict(numerator=line_count,denominator=len(entries)),
                identityJoin=dict(numerator=joined,denominator=len(results)),
                collectionObservation=observation)


def validate_integrated_sources(old, candidate, ledger, formal, jra):
    entries = ledger['ledgers']['KI｜日次出走表']
    results = ledger['ledgers']['KI｜日次結果']
    ki = candidate['ki']
    jr = candidate['jra']['results']
    expected = {'ki': {'cards': entries['races'], 'results': results['rows'],
                       **{name: formal[name] for name in ('races','lines','identity')},
                       'verifiedRiderResults': formal['riderRows']},
                'jra': jra['totals']}
    for sport, fields in expected.items():
        for name, value in fields.items():
            if candidate[sport][name]['total'] != value:
                raise ValueError('source total mismatch: '+sport+'/'+name)
    # The missing count must be derived from the same source, not retained from a legacy snapshot.
    if ki['cards']['missing'][0]['count'] != ledger['lineField']['denominator'] - ledger['lineField']['numerator']:
        raise ValueError('daily line missing count differs from source')
    for item, source in ((ki['cards']['coverage'][0], ledger['lineField']),
                         (ki['results']['joinRate'][0], ledger['identityJoin']),
                         (ki['races']['joinRate'][0], formal['lineJoin']),
                         (ki['identity']['joinRate'][0], formal['idRowJoin']),
                         (ki['identity']['joinRate'][1], formal['idPersonJoin'])):
        if any(item[k] != source[k] for k in ('numerator','denominator')):
            raise ValueError('source ratio mismatch: '+item['label'])
    for item, field in zip(jr['coverage'], ('騎手','調教師','走破時計','上がり3F','馬ID','血統充足'), strict=True):
        if any(item[k] != jra['quality'][field][k] for k in ('numerator','denominator')):
            raise ValueError('JRA source ratio mismatch: '+item['label'])
    for item, source in ((jr['joinRate'][0], jra['quality']['馬マスター結合']),
                         (candidate['quality']['jra'][0], jra['headcount']),
                         (candidate['quality']['jra'][1], jra['adjusted'])):
        if any(item[k] != source[k] for k in ('numerator','denominator')):
            raise ValueError('JRA source ratio mismatch: '+item['label'])
    if candidate['ki']['form'] != old['ki']['form']:
        raise ValueError('unresolved V99 baseline changed')


def v99_baseline_diagnostic(published, observed):
    if any(type(n) is not int or n < 0 for n in (published, observed)):
        raise ValueError('invalid V99 count')
    return dict(publishedRows=published, keyValidRows=observed,
                definitionGap=observed-published, dailyNewSaved=None,
                comparable=False, status='DEFINITION_UNRESOLVED')


def volume_summary_rate(n, d):
    """Format aggregate coverage without interpreting unknown as zero."""
    for value in (n, d):
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError('invalid summary count')
    if n is not None and d is not None and n > d:
        raise ValueError('summary numerator exceeds denominator')
    return f'{100*n/d:.2f}%' if n is not None and d else '不明'


def jra_master_status_summary(status):
    labels = (('officialRecorded', '公式照合記載あり'), ('workRecorded', 'Work照合記録あり'),
              ('hold', '再照合保留'), ('unknown', 'その他・不明'))
    total = status['total']
    if any(type(status[k]) is not int or status[k] < 0 for k, _ in labels) or type(total) is not int or total < 0 or sum(status[k] for k, _ in labels) != total:
        raise ValueError('JRA master status partition mismatch')
    if status['independentlyVerified'] is not None:
        raise ValueError('independent verification count not established')
    lines = ['\n### JRA馬マスター検証記録（独立原典照合率ではない）\n',
             '| 区分 | 頭数 / 総数 | 割合 |', '|---|---:|---:|']
    for key, label in labels:
        count = status[key]
        lines.append(f'| {label} | {count} / {total} | {volume_summary_rate(count, total)} |')
    lines.append('| 独立原典照合済み | 不明 | 不明 |')
    return '\n'.join(lines) + '\n\n'


def quantity_candidate_fingerprint(baseline_path, baseline_bytes, candidate):
    """Read-only preflight; not a lock, a remote compare-and-swap, or publish permission."""
    import hashlib
    # A strict serialization round trip prevents non-JSON candidate values.
    candidate_bytes = (json.dumps(candidate, ensure_ascii=False, indent=2,
                                  allow_nan=False) + '\n').encode('utf-8')
    if json.loads(candidate_bytes) != candidate:
        raise ValueError('quantity candidate serialization mismatch')
    # Even formatting-only changes indicate a different baseline version.
    if baseline_path.read_bytes() != baseline_bytes:
        raise ValueError('quantity baseline changed during preview; discard candidate')
    return dict(baselineSha256=hashlib.sha256(baseline_bytes).hexdigest(),
                candidateSha256=hashlib.sha256(candidate_bytes).hexdigest(),
                baselineUnchanged=True)


def preview_integrated_volume(secret, root, *, include_legacy=True):
    """Read-only integration preview; optionally retain legacy baseline without reading GAS-backed tabs."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
    from data_volume_history_guard import daily_quality_candidate, preserve
    from datetime import timedelta
    baseline_path = root / 'data-volume.json'
    baseline_bytes = baseline_path.read_bytes()
    old = json.loads(baseline_bytes)
    if old.get('schema') != 'race-data-volume-v1':
        raise ValueError('unexpected quantity schema')
    ledger = preview_ki_ledger_volume(secret, include_legacy=include_legacy)
    formal = preview_ki_verified_volume(root)
    jra = preview_jra_volume(secret)
    entries = ledger['ledgers']['KI｜日次出走表']
    results = ledger['ledgers']['KI｜日次結果']
    if ledger['lineField']['denominator'] != entries['rows'] or ledger['identityJoin']['denominator'] != results['rows']:
        raise ValueError('daily denominator mismatch')
    day = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
    candidate = daily_quality_candidate(old, day, entries['rows'], entries['races'],
                                        results['rows'], results['races'],
                                        ledger['lineField']['numerator'], ledger['identityJoin']['numerator'])
    from data_volume_history_guard import append_observation
    def total(item, value):
        if type(value) is not int or value < 0:
            raise ValueError('invalid aggregate total')
        if item['total'] != value:
            item['change'] = value - item['total']
        item['total'] = value
        item['daily'] = None
        item['acquiredToday'] = None
        item['period'] = None
        item['history'] = append_observation(item['history'], day, {'total': value})
        item['measuredOn'] = day
    def ratio(items, label, value):
        matches = [item for item in items if item['label'] == label]
        if len(matches) != 1:
            raise ValueError('metric label mismatch: ' + label)
        item = matches[0]
        if set(value) != {'numerator', 'denominator'}:
            raise ValueError('invalid ratio fields')
        item['history'] = append_observation(item.get('history', []), day, value)
        item.update(value)
    ki = candidate['ki']
    for name in ('races', 'lines', 'identity'):
        total(ki[name], formal[name])
    total(ki['verifiedRiderResults'], formal['riderRows'])
    # Daily metrics were independently read above; do not date the retained V99 baseline.
    for name in ('cards', 'results'):
        ki[name]['measuredOn'] = day
    ratio(ki['races']['joinRate'], '正式結果とラインのレースキー結合率', formal['lineJoin'])
    ratio(ki['identity']['joinRate'], '正式選手IDと正式出走結果の行単位結合率', formal['idRowJoin'])
    ratio(ki['identity']['joinRate'], '正式結果収録選手のID結合率', formal['idPersonJoin'])
    ki['races']['notes'] = '正式選手結果{}行。日次・V99とは合算禁止。'.format(formal['riderRows'])
    ki['lines']['notes'] = '結果のみ{}R、ラインのみ{}R。'.format(formal['races']-formal['lineJoin']['numerator'], formal['lines']-formal['lineJoin']['numerator'])
    for name in ('results', 'horses', 'pedigree', 'tracks'):
        total(candidate['jra'][name], jra['totals'][name])
    jr = candidate['jra']['results']
    for field, label in [('騎手','騎手名記載率'), ('調教師','調教師名記載率'), ('走破時計','走破時計記載率'), ('上がり3F','上がり3F記載率'), ('馬ID','馬ID記載率'), ('血統充足','血統充足率')]:
        ratio(jr['coverage'], label, jra['quality'][field])
    ratio(jr['joinRate'], '馬マスター結合率', jra['quality']['馬マスター結合'])
    ratio(candidate['quality']['jra'], 'レース収録頭数一致率（正式照合とは別）', jra['headcount'])
    ratio(candidate['quality']['jra'], '取消・除外考慮後の頭数整合率（正式照合とは別）', jra['adjusted'])
    jr['notes'] = '頭数整合は正式照合率とは別。当日取得件数・収録期間は未確認。'
    # Daily ledger dates are event dates, not acquisition or save dates.
    def event_period(summary):
        first, last = summary['first'], summary['last']
        return '{}～{}（{}開催日）'.format(first, last, summary['days']) if first and last else None
    jr['period'] = event_period(jra['period'])
    ki['races']['period'] = event_period(formal['period'])
    jr['notes'] = '頭数整合は正式照合率とは別。当日取得件数は未確認。'
    ki['cards']['period'] = event_period(entries)
    ki['results']['period'] = event_period(results)
    # V99 definition remains unresolved; retain its published section unchanged.
    legacy = ledger['ledgers'].get('V99選手結果蓄積')
    if include_legacy:
        v99_diagnostic = v99_baseline_diagnostic(old['ki']['form']['total'], legacy['rows'])
    else:
        v99_diagnostic = dict(publishedRows=old['ki']['form']['total'], keyValidRows=None,
                              definitionGap=None, dailyNewSaved=None, comparable=False,
                              status='RETAINED_NOT_READ')
    print('V99_BASELINE_DIAGNOSTIC', json.dumps(v99_diagnostic, ensure_ascii=False))
    # A repeated observation must not invent a new delta.
    for sport, names in [('ki', ('cards','results','races','lines','identity','verifiedRiderResults')), ('jra', ('results','horses','pedigree','tracks'))]:
        for name in names:
            item = candidate[sport][name]
            previous = old[sport][name]
            if item['total'] == previous['total'] and item['history'] != previous['history']:
                item['change'] = 0
    # asOf is the historical fallback for unmeasured sections, including V99.
    # Update only the latest measured date and its explanatory display text.
    # Never label the retained baseline as a fresh observation.
    if old.get('latestVerifiedAt') and day < old['latestVerifiedAt']:
        raise ValueError('latest quantity verification date regressed')
    candidate['latestVerifiedAt'] = day
    note_prefix = '件数を再集計した項目だけに'
    note_matches = [i for i, note in enumerate(candidate['notes']) if note.startswith(note_prefix)]
    if len(note_matches) != 1:
        raise ValueError('quantity observation note missing or ambiguous')
    candidate['notes'][note_matches[0]] = (
        '件数を再集計した項目だけに個別の確認日を表示しています。'
        '日付のない項目は旧基準日（'+old['asOf']+'）です。'
        '品質指標の観測日は各履歴を参照してください。')
    if candidate['asOf'] != old['asOf']:
        raise ValueError('historical fallback date changed')
    from data_volume_history_guard import validate_candidate
    validate_candidate(old, candidate)
    validate_integrated_sources(old, candidate, ledger, formal, jra)
    fingerprint = quantity_candidate_fingerprint(baseline_path, baseline_bytes, candidate)
    print('QUANTITY_BASELINE_PREFLIGHT', json.dumps(fingerprint, sort_keys=True))
    # Other sections remain provisional until their full metric mapping is validated.
    print('INTEGRATED_VOLUME_PREVIEW', json.dumps(dict(
        dailyCandidateValidated=True, structuralPreflightPassed=True, formal=formal, jra=jra,
        v99KeyValid=legacy, legacyRead=include_legacy,
        publishable=False), ensure_ascii=False))
    # GitHub job summary contains aggregate counts only, never source rows.
    summary_path = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary_path:
        rows = [
            ('競輪日次出走表', entries['races'], 'R'),
            ('競輪日次出走行', entries['rows'], '行'),
            ('競輪日次結果', results['races'], 'R'),
            ('競輪日次結果行', results['rows'], '行'),
            ('競輪正式選手結果', formal['riderRows'], '行'),
            ('競輪正式結果', formal['races'], 'R'),
            ('競輪正式ライン', formal['lines'], 'R'),
            ('競輪正式選手ID', formal['identity'], '人'),
            ('競馬全レース台帳', jra['headcount']['denominator'], 'R'),
            ('競馬出走馬成績', jra['totals']['results'], '行'),
            ('競馬馬マスター', jra['totals']['horses'], '頭'),
            ('競馬血統', jra['totals']['pedigree'], '頭'),
            ('競馬コースマスター', jra['totals']['tracks'], '件'),
            ('V99公開基準', v99_diagnostic['publishedRows'], '行'),
            ('V99原本有効', v99_diagnostic['keyValidRows'], '行'),
            ('V99基準差（当日増分ではない）', v99_diagnostic['definitionGap'], '行'),
        ]
        with open(summary_path, 'a', encoding='utf-8') as out:
            out.write('## 競輪・競馬 数量ドライラン\\n\\n'.replace('\\n', '\n'))
            out.write(f'観測日（日本時間）：{day}／原本読取時点の累計。取得日・保存日とは別。\n\n')
            out.write('| 項目 | 件数 | 単位 |\n|---|---:|---|\n')
            for label, value, unit in rows:
                rendered = f'{value:,}' if value is not None else '未読取'
                out.write(f'| {label} | {rendered} | {unit} |\n')
            out.write('\n### 収録開催期間（取得・保存期間ではない）\n\n')
            out.write('| 対象 | 開催期間 |\n|---|---|\n')
            for label, period in [('競輪日次出走表', ki['cards']['period']),
                                  ('競輪日次結果', ki['results']['period']),
                                  ('競輪正式結果', ki['races']['period']),
                                  ('V99原本有効', event_period(legacy) if legacy is not None else None),
                                  ('競馬出走馬成績', jr['period'])]:
                out.write(f"| {label} | {period or '不明'} |\n")
            out.write('\n各集計は重複する可能性があり、合算不可。\n')
            out.write('\n### データ品質（正式照合率とは別）\n\n')
            out.write('| 指標 | 分子 / 分母 | 割合 |\n|---|---:|---:|\n')
            metrics = [
                *ki['cards']['coverage'], *ki['results']['joinRate'],
                *ki['races']['joinRate'], *ki['identity']['joinRate'],
                *jr['coverage'], *jr['joinRate'], *candidate['quality']['jra'],
            ]
            for metric in metrics:
                n, d = metric['numerator'], metric['denominator']
                rate = volume_summary_rate(n, d)
                out.write(f"| {metric['label']} | {n if n is not None else '不明'} / {d if d is not None else '不明'} | {rate} |\n")
            out.write(jra_master_status_summary(jra['masterStatus']))
            out.write('\n- 保存前構造・原本照合検査：合格\n')
            out.write('- V99過去基準：未確定／当日新規保存数：不明\n' if include_legacy else
                      '- V99は未読取・既存公開基準をそのまま保持。新規観測に含めない。\n')
            out.write('- 正式公開書込：無効（読み取り専用）\n')
    return candidate


def integrated_source_self_test(root):
    test_legacy_result_mapping()
    test_legacy_migration_audit()
    test_legacy_cell_grid()
    test_daily_collection_observation()
    # Scheduled legacy result pair: only observation timestamps may differ.
    old_index = dict(schema='ki-public-results-index-v1', source_snapshot_date='2026-12-12',
                     races=[{'key':'fixture'}], summary={'races':1})
    old_rider = dict(schema='ki-rider-results-v1', snapshotDate='2026-12-12',
                     rows=[['fixture','1']], columns=['name','finishRaw'])
    new_index = dict(old_index, source_snapshot_date='2026-12-13')
    new_rider = dict(old_rider, snapshotDate='2026-12-13')
    assert research_results_unchanged(new_index, new_rider, old_index, old_rider)
    assert not research_results_unchanged(dict(new_index,races=[]), new_rider, old_index, old_rider)
    assert not research_results_unchanged(new_index, dict(new_rider,rows=[['fixture','2']]), old_index, old_rider)
    assert not research_results_unchanged(new_index, new_rider, dict(old_index,schema='other'), old_rider)
    assert not research_results_unchanged(new_index, new_rider, old_index, dict(old_rider,snapshotDate=''))
    print('P0_LEGACY_RESULT_PAIR_NOOP_OK: both contents equal except snapshot dates')
    official = 'https://keirin.jp/sp/racerprofile?snum=013705'
    secondary = 'https://www.chariloto.com/keirin_athletes/13705'
    assert research_id_official_source(official, '013705') == official
    assert research_id_official_source(official+' ; '+secondary, '013705') == official
    assert research_id_official_source(secondary+' ; '+official, '013705') == official
    for invalid in (secondary, secondary+' ; https://www.winticket.jp/keirin/cyclist/013705',
                    official+' ; '+official, official+' ; https://keirin.jp/pc/racerprofile?snum=000001',
                    official+' ; ', official+' ; http://example.com/profile',
                    'https://keirin.jp.evil.example/sp/racerprofile?snum=013705',
                    'https://keirin.jp/sp/racerprofile?snum=000001'):
        try:
            research_id_official_source(invalid, '013705')
        except ValueError:
            continue
        raise AssertionError('Invalid research ID source accepted')
    row = ['佐藤 有輝','神奈','85','1','2026-11-01','2026-11-01','013705','公式照合済',official+' ; '+secondary,'2026-11-24','fixture']
    fixture = construct_ids([ID_HEADERS, row], '2026-12-10')
    assert fixture['riders'][0]['source'] == official
    validate_id_baseline(fixture, fixture)
    try:
        validate_id_baseline(fixture, {'riders': []})
    except ValueError:
        pass
    else:
        raise AssertionError('Missing published research ID accepted')
    legacy_sources=['https://www.chariloto.com/keirin_athletes/14261','https://www.winticket.jp/keirin/cyclist/014261']
    legacy=['作田 悦章','徳島','92','1','2026-11-04','2026-11-04','014261','公式照合済',' ; '.join(legacy_sources),'2026-11-24','fixture']
    proof=dict(status='verified',method='two_distinct_sites_agree',fields=['name','prefecture','period','id'],source=legacy_sources[0],matchingSources=legacy_sources)
    formal=dict(id='014261',name='作田 悦章',prefecture='徳島',period='92',source=legacy_sources[0],verifiedDate='2026-11-24',officialVerification=proof)
    assert construct_ids([ID_HEADERS,row,legacy], '2026-12-10', [formal])['riders'] == fixture['riders']
    for wrong in ([], [dict(formal,period='93')], [dict(formal,officialVerification=dict(proof,matchingSources=[legacy_sources[0]]))], [dict(formal,officialVerification=dict(proof,method='keirin_jp_direct_verified'))]):
        try:
            construct_ids([ID_HEADERS,row,legacy], '2026-12-10', wrong)
        except ValueError:
            continue
        raise AssertionError('Unproven legacy exclusion accepted')
    try:
        construct_ids([ID_HEADERS,row,legacy,legacy], '2026-12-10', [formal])
    except ValueError:
        pass
    else:
        raise AssertionError('Duplicate held ID accepted')
    try:
        validate_id_baseline({'riders':[formal]}, construct_ids([ID_HEADERS,row,legacy], '2026-12-10', [formal]))
    except ValueError:
        pass
    else:
        raise AssertionError('Previously published held research ID lost')
    statuses = ['JRA競走馬情報確認・父母母父照合済み', 'Work照合記録：JRA公式結果・プロフィール照合済み／原本ID・馬名再照合済み', '再照合保留：旧記載：確認済み', '', '確認済み']
    assert jra_master_status_counts([{'検証状態': x} for x in statuses]) == dict(officialRecorded=1, workRecorded=1, hold=1, unknown=2, total=5, independentlyVerified=None)
    assert jra_master_status_counts([])['total'] == 0
    status = jra_master_status_counts([{'検証状態': x} for x in statuses])
    assert '| 再照合保留 | 1 / 5 | 20.00% |' in jra_master_status_summary(status)
    assert '| 独立原典照合済み | 不明 | 不明 |' in jra_master_status_summary(status)
    assert '0 / 0 | 不明' in jra_master_status_summary(jra_master_status_counts([]))
    for bad in (dict(status, total=6), dict(status, hold=-1), dict(status, independentlyVerified=1)):
        try:
            jra_master_status_summary(bad)
        except ValueError:
            continue
        raise AssertionError('invalid master status accepted')
    for n, d, expected in ((0, 10, '0.00%'), (10, 10, '100.00%'),
                           (1, 3, '33.33%'), (None, 10, '不明'),
                           (0, 0, '不明'), (None, None, '不明'),
                           (1, None, '不明')):
        assert volume_summary_rate(n, d) == expected
    for n, d in ((2, 1), (-1, 10), (1, -1), (True, 10), (1.5, 10)):
        try:
            volume_summary_rate(n, d)
        except ValueError:
            continue
        raise AssertionError('invalid summary ratio accepted')

    # The new source path must not depend on a legacy table or request.
    daily_names = ki_ledger_names(False)
    assert daily_names == ['KI｜日次出走表','KI｜日次結果']
    eh = ['開催日','場コード','競輪場','R','級班','車番','選手名','府県','期別','発走前ライン','元URL','取得日時JST','収集状態','レースキー','ソースID']
    rh = ['開催日','場コード','競輪場','R','級班','車番','選手名','府県','期別','着順原文','決まり手','個人状況・例外','元URL','取得日時JST','レースキー']
    prefix = ['2026-12-12','38','静岡','8','A1/A2','1','合成選手','静岡','115']
    er = prefix + ['1','https://example.org/entry','2026-12-12 08:00 JST','取得済','2026-12-12|38|8','fixture']
    rr = prefix + ['1','差','','https://example.org/result','2026-12-13 08:00 JST','2026-12-12|38|8']
    ranges = [{'values':[eh,er]}, {'values':[rh,rr]}]
    result = summarize_ki_ledgers(daily_names, ranges)
    assert set(result['ledgers']) == set(daily_names)
    assert result['identityJoin'] == {'numerator':1,'denominator':1}
    assert result['collectionObservation']['buckets']['sharedFieldShapeReview'] == 1
    assert result['lineField'] == {'numerator':1,'denominator':1}
    for bad in (ranges[:1], ranges+[{'values':[HEADERS]}],
                [ranges[0], {'values':[rh,rr,rr]}],
                [{'values':[eh[:-1],er]}, ranges[1]]):
        try:
            summarize_ki_ledgers(daily_names, bad)
        except ValueError:
            continue
        raise AssertionError('invalid independent ledger accepted')
    # Both daily tabs must reject impossible dates, contradictory keys,
    # absent venues, out-of-range codes and nonblank trailing columns.
    for index, header, row in ((0, eh, er), (1, rh, rr)):
        variants = []
        for field, value in (('開催日','2026-02-30'), ('場コード','000'),
                             ('場コード','100'), ('競輪場',''),
                             ('レースキー','2026-12-12|38|9'),
                             ('レースキー','')):
            broken = row.copy()
            broken[header.index(field)] = value
            if field == '開催日':
                broken[header.index('レースキー')] = '2026-02-30|38|8'
            variants.append(broken)
        variants.append(row + ['unexpected'])
        for broken in variants:
            bad = list(ranges)
            bad[index] = {'values':[header,broken]}
            try:
                summarize_ki_ledgers(daily_names, bad)
            except ValueError:
                continue
            raise AssertionError('invalid daily race identity accepted')
    print('P0_INDEPENDENT_DAILY_KEYS_OK: both tabs; date, canonical race key, venue, extra values')
    print('P0_INDEPENDENT_DAILY_SOURCES_OK: two daily tabs; legacy not required')

    # Legacy monitor summary: duplicate or incomplete labels must not silently
    # overwrite a valid aggregate. Keep unknown notes outside the required labels.
    v100 = [['開催キー','開催日','競輪場','場コード','グレード','通常結果R','中止R','選手行','最終保存R','途中欠落R','収集状態','独立照合状態'],
            ['fixture','2026-12-13','合成','31','F2','1','0','7','1','0','完了','未実施']]
    quality = [['レースキー数','1'],['7車・着順整合（暫定）','1'],
               ['勝者数または着順に要確認','0'],['出走人数が7人以外（追加確認）','0']]
    line = [['監査対象数','1'],['並び記録あり・V99未接続','0'],['V99にレース行あり','1']]
    summary = status_fields('legacy', [v100, quality, line])
    assert summary['collection-status-snapshot-v1.json']['collection']['riderRows'] == 7
    assert status_fields('legacy', [v100, quality+[['注意','任意']], line]) == summary
    for bad_quality, bad_line in ((quality+[quality[0]],line),
                                  (quality+[['レースキー数','99']],line),
                                  ([['レースキー数']]+quality[1:],line),
                                  (quality,line+[line[0]]),
                                  (quality,line+[line[0][:1]]),
                                  (quality[:-1],line)):
        try:
            status_fields('legacy', [v100,bad_quality,bad_line])
        except ValueError:
            continue
        raise AssertionError('Ambiguous legacy monitor summary accepted')
    print('P0_LEGACY_MONITOR_SUMMARY_LABEL_GUARD_OK')
    # Independent ID status generation must neither read nor replace legacy status.
    assert status_source_ranges('identity') == [('選手ID照合台帳', 'A1:H')]
    ledger = [ID_HEADERS[:8], ['合成','静岡','115','1','','','','未照合']]
    fields = status_fields('identity', [ledger])
    assert fields == {'ledger-status-snapshot-v1.json': {'total':1,'states':[
        {'label':'公式照合済','count':0},{'label':'照合済','count':0},{'label':'未照合','count':1}]}}
    for bad in ([], [ledger,ledger], [[ID_HEADERS[:8], ['合成']]], [[ID_HEADERS[:7]]]):
        try:
            status_fields('identity', bad)
        except ValueError:
            continue
        raise AssertionError('invalid independent status accepted')
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as directory:
        path = Path(directory)
        baseline = json.loads((root/'ledger-status-snapshot-v1.json').read_text(encoding='utf-8'))
        write_atomic(path/'ledger-status-snapshot-v1.json', baseline)
        # Legacy snapshot is absent. An independent update must still work.
        write_status_snapshots(path, fields, '2026-12-13')
        assert not (path/'collection-status-snapshot-v1.json').exists()
        observed = json.loads((path/'ledger-status-snapshot-v1.json').read_text(encoding='utf-8'))
        assert observed['total'] == 1 and observed['snapshotDate'] == '2026-12-13'
        assert observed['mode'] == 'automated-read-only-snapshot'
        before = (path/'ledger-status-snapshot-v1.json').read_bytes()
        write_status_snapshots(path, fields, '2026-12-14')
        assert (path/'ledger-status-snapshot-v1.json').read_bytes() == before
        legacy = path/'collection-status-snapshot-v1.json'
        legacy.write_bytes(b'unchanged legacy fixture')
        write_status_snapshots(path, fields, '2026-12-14')
        assert legacy.read_bytes() == b'unchanged legacy fixture'
    print('P0_INDEPENDENT_ID_STATUS_OK: isolated source, invalid input rejection, no legacy writes, idempotence')
    # The real research ID writer requires only its own baseline and formal IDs.
    # Synthetic ledger has an official URL; no profile request is made.
    with TemporaryDirectory() as directory:
        path = Path(directory)
        write_atomic(path/'verified-rider-ids-feed-v1.json', {'riders': []})
        fixture_id = ['合成選手','静岡','115','1','','','123456','公式照合済',
                      'https://keirin.jp/pc/racerprofile?snum=123456','2026-12-13','']
        fixture_values = [ID_HEADERS, fixture_id]
        fixture_feed = construct_ids(fixture_values,'2026-12-13',[])
        write_atomic(path/'rider-ids-feed-v1.json', fixture_feed)
        baseline = path/'rider-ids-feed-v1.json'
        before = baseline.read_bytes()
        refresh_research_ids('fixture',path,'2026-12-14',read_ids=lambda _:fixture_values)
        assert baseline.read_bytes() == before
        invalid = list(fixture_id)
        invalid[8] = 'https://example.org/invalid'
        try:
            refresh_research_ids('fixture',path,'2026-12-14',read_ids=lambda _:[ID_HEADERS,invalid])
        except ValueError:
            pass
        else:
            raise AssertionError('Invalid research ID source accepted')
        assert baseline.read_bytes() == before
        assert sorted(x.name for x in path.iterdir()) == ['rider-ids-feed-v1.json','verified-rider-ids-feed-v1.json']
    print('P0_INDEPENDENT_RESEARCH_ID_FEED_OK: no result tabs or files, invalid source rejected, stable replay')
    with TemporaryDirectory() as directory:
        path = Path(directory)
        def line_fixture(rid, day):
            return [[rid,day,'福井','4','A3',str(n),'合成選手'+str(n),'福井','115','単騎','単騎','','発走前・結果未登録',day+' 07:00 JST','https://example.org/fixture'] for n in range(1,8)]
        rows = line_fixture('202612125104','2026-12-12')
        values = [LINE_HEADERS,*rows]
        baseline = path/'line-snapshots-feed-v1.json'
        write_atomic(baseline,construct_lines(values,'2026-12-13'))
        before = baseline.read_bytes()
        refresh_research_lines('fixture',path,'2026-12-14',read_lines=lambda _:values)
        assert baseline.read_bytes() == before
        for invalid in ([LINE_HEADERS,*rows[:-1]], [LINE_HEADERS,*rows,rows[0]],
                        [LINE_HEADERS,*line_fixture('202612135104','2026-12-13')]):
            try:
                refresh_research_lines('fixture',path,'2026-12-14',read_lines=lambda _:invalid)
            except ValueError:
                pass
            else:
                raise AssertionError('Invalid or disappearing line snapshot accepted')
            assert baseline.read_bytes() == before
        extended = [*values,*line_fixture('202612135104','2026-12-13')]
        refresh_research_lines('fixture',path,'2026-12-14',read_lines=lambda _:extended)
        assert json.loads(baseline.read_text(encoding='utf-8'))['summary'] == {'races':2,'rider_rows':14}
        assert sorted(x.name for x in path.iterdir()) == ['line-snapshots-feed-v1.json']
    print('P0_INDEPENDENT_RESEARCH_LINE_FEED_OK: no result tabs or files, incomplete/duplicate/disappearing races rejected, stable replay')

    gap = v99_baseline_diagnostic(20244, 20929)
    assert gap['definitionGap'] == 685 and gap['dailyNewSaved'] is None and not gap['comparable']
    assert v99_baseline_diagnostic(10, 8)['definitionGap'] == -2
    assert formal_event_day('2026-11-01|31|4') == '2026-11-01'
    for key in ('2026-11-01｜31｜4','2026-02-30|31|4','2026-11-01|31|13'):
        try:
            formal_event_day(key)
        except ValueError:
            continue
        raise AssertionError('invalid formal race key accepted')
    from copy import deepcopy
    old = json.loads((root / 'data-volume.json').read_text(encoding='utf-8'))
    ki, jra = old['ki'], old['jra']
    def ratio(item):
        return {k: item[k] for k in ('numerator','denominator')}
    ledger = {'ledgers': {'KI｜日次出走表': {'races': ki['cards']['total']},
                          'KI｜日次結果': {'rows': ki['results']['total']}},
              'lineField': ratio(ki['cards']['coverage'][0]),
              'identityJoin': ratio(ki['results']['joinRate'][0])}
    formal = {name: ki[name]['total'] for name in ('races','lines','identity')}
    formal.update(riderRows=ki['verifiedRiderResults']['total'],
                  lineJoin=ratio(ki['races']['joinRate'][0]),
                  idRowJoin=ratio(ki['identity']['joinRate'][0]),
                  idPersonJoin=ratio(ki['identity']['joinRate'][1]))
    jr = jra['results']
    source = {'totals': {name: jra[name]['total'] for name in ('results','horses','pedigree','tracks')},
              'quality': {field: ratio(item) for field,item in zip(('騎手','調教師','走破時計','上がり3F','馬ID','血統充足'),jr['coverage'],strict=True)},
              'headcount': ratio(old['quality']['jra'][0]),
              'adjusted': ratio(old['quality']['jra'][1])}
    source['quality']['馬マスター結合'] = ratio(jr['joinRate'][0])
    validate_integrated_sources(old, old, ledger, formal, source)
    for kind in ('ki','riderRows','jra','ratio','missing','v99'):
        bad = deepcopy(old)
        if kind == 'ki':
            bad['ki']['races']['total'] += 1
        elif kind == 'riderRows':
            bad['ki']['verifiedRiderResults']['total'] += 1
        elif kind == 'jra':
            bad['jra']['horses']['total'] += 1
        elif kind == 'ratio':
            bad['jra']['results']['coverage'][0]['numerator'] += 1
        elif kind == 'missing':
            bad['ki']['cards']['missing'][0]['count'] += 1
        else:
            bad['ki']['form']['total'] += 1
        try:
            validate_integrated_sources(old, bad, ledger, formal, source)
        except ValueError:
            continue
        raise AssertionError('source mismatch accepted: '+kind)
    # Replay the recorded 2026-12-14 aggregate observation (PR200 comment
    # 7697470627), not a live Sheets read or a new publication observation.
    # Exercise the complete candidate builder, rather than validating old
    # published totals against a source fixture derived from those same totals.
    from unittest.mock import patch
    from tempfile import TemporaryDirectory
    def counts(n, d):
        return dict(numerator=n, denominator=d)
    observed_ledger = dict(
        ledgers={'KI｜日次出走表': dict(rows=8955, races=1265, first='2026-11-23', last='2026-12-15', days=23),
                 'KI｜日次結果': dict(rows=5123, races=725, first='2026-11-23', last='2026-12-14', days=22)},
        lineField=counts(3924,8955), identityJoin=counts(5123,5123))
    observed_formal = dict(races=355, lines=307, identity=432, riderRows=2487,
                           lineJoin=counts(279,355), idRowJoin=counts(695,2487),
                           idPersonJoin=counts(334,1525),
                           period=preview_ki_verified_volume(root)['period'])
    observed_jra = dict(totals=dict(results=3837,horses=727,pedigree=726,tracks=60),
                        quality={field: counts(n,3837) for field,n in
                                 [('騎手',3837),('調教師',3837),('走破時計',3815),('上がり3F',3751),
                                  ('馬ID',1422),('血統充足',78),('馬マスター結合',672)]},
                        headcount=counts(266,277), adjusted=counts(277,277),
                        # Synthetic status partition; these are not observed status totals.
                        masterStatus=dict(officialRecorded=44, workRecorded=61, hold=100,
                                          unknown=522, total=727, independentlyVerified=None),
                        period=dict(first='2026-11-07',last='2026-12-12',days=13))
    # The JRA period above is only a fixture for the observed race ledger range;
    # production calculates the result-linked event dates independently.
    from datetime import timedelta
    observation_day = max(datetime.now(timezone(timedelta(hours=9))).date().isoformat(),
                          old['asOf'], '2026-12-14')
    # Freeze the observation date across both passes, including at JST midnight.
    real_datetime = datetime
    class ReplayClock(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return real_datetime.fromisoformat(observation_day+'T12:00:00+09:00').astimezone(tz)
    with TemporaryDirectory() as directory:
        scratch = Path(directory)
        baseline_path = scratch/'data-volume.json'
        original_bytes = (root/'data-volume.json').read_bytes()
        baseline_path.write_bytes(original_bytes)
        summary_file = scratch/'actions-summary.md'
        with patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': str(summary_file)}), \
             patch(__name__+'.datetime', ReplayClock), \
             patch(__name__+'.preview_ki_ledger_volume', return_value=observed_ledger) as read_ki, \
             patch(__name__+'.preview_ki_verified_volume', return_value=observed_formal), \
             patch(__name__+'.preview_jra_volume', return_value=observed_jra):
            candidate = preview_integrated_volume('offline-fixture',scratch,include_legacy=False)
            read_ki.assert_called_once_with('offline-fixture',include_legacy=False)
            assert baseline_path.read_bytes() == original_bytes
            assert candidate['ki']['cards']['total'] == 1265
            assert candidate['ki']['results']['total'] == 5123
            assert candidate['ki']['cards']['missing'][0]['count'] == 5031
            assert candidate['ki']['form'] == old['ki']['form']
            assert candidate['jra']['results']['total'] == 3837
            assert candidate['jra']['pedigree']['total'] == 726
            assert candidate['ki']['results']['joinRate'][0]['history'][-1]['numerator'] == 5123
            assert candidate['quality']['jra'][1]['numerator'] == 277
            assert candidate['latestVerifiedAt'] == observation_day
            assert candidate['asOf'] == old['asOf']
            assert candidate['ki']['form'] == old['ki']['form']
            assert candidate['notes'][1:] == old['notes'][1:]
            assert old['asOf'] in candidate['notes'][0]
            assert '確認日：2026-12-05' not in candidate['notes'][0]
            for sport, names in (('ki', ('cards','results','races','lines','identity','verifiedRiderResults')),
                                 ('jra', ('results','horses','pedigree','tracks'))):
                assert all(candidate[sport][name]['measuredOn'] == observation_day for name in names)
            rendered = summary_file.read_text(encoding='utf-8')
            for expected in ('| 競輪日次出走表 | 1,265 | R |',
                             '| 競輪日次出走行 | 8,955 | 行 |',
                             '| 競輪日次結果 | 725 | R |',
                             '| 競輪日次結果行 | 5,123 | 行 |',
                             '| 競馬全レース台帳 | 277 | R |',
                             '| 競馬出走馬成績 | 3,837 | 行 |',
                             '| V99原本有効 | 未読取 | 行 |',
                             '| 独立原典照合済み | 不明 | 不明 |',
                             '| 再照合保留 | 100 / 727 |',
                             '正式公開書込：無効（読み取り専用）'):
                assert expected in rendered, expected
            assert 'offline-fixture' not in rendered
            from data_volume_history_guard import preserve, validate_candidate
            preserve(old,candidate)
            validate_candidate(old,candidate)
            # Only the temporary fixture baseline is replaced, never the repository.
            baseline_path.write_text(json.dumps(candidate,ensure_ascii=False),encoding='utf-8')
            fixture_bytes = baseline_path.read_bytes()
            repeated = preview_integrated_volume('offline-fixture',scratch,include_legacy=False)
            assert repeated == candidate
            assert baseline_path.read_bytes() == fixture_bytes
            assert summary_file.read_text(encoding='utf-8') == rendered + rendered
            fingerprint = quantity_candidate_fingerprint(baseline_path, fixture_bytes, repeated)
            assert fingerprint == quantity_candidate_fingerprint(baseline_path, fixture_bytes, candidate)
            assert fingerprint['baselineUnchanged']
            # Simulate a concurrent formatting-only update during source reads.
            # It must be left untouched, with no success summary for the stale candidate.
            concurrent_bytes = fixture_bytes + b'\n'
            def concurrent_read(_secret):
                baseline_path.write_bytes(concurrent_bytes)
                return observed_jra
            with patch(__name__+'.preview_jra_volume', side_effect=concurrent_read):
                try:
                    preview_integrated_volume('offline-fixture',scratch,include_legacy=False)
                except ValueError as exc:
                    assert 'quantity baseline changed during preview' in str(exc)
                else:
                    raise AssertionError('concurrent baseline accepted')
            assert baseline_path.read_bytes() == concurrent_bytes
            assert summary_file.read_text(encoding='utf-8') == rendered + rendered
            # Restore only this temporary fixture and verify byte-identical recovery.
            baseline_path.write_bytes(fixture_bytes)
            assert baseline_path.read_bytes() == fixture_bytes
            assert quantity_candidate_fingerprint(baseline_path, fixture_bytes, candidate) == fingerprint
            try:
                quantity_candidate_fingerprint(baseline_path, fixture_bytes, {'invalid':float('nan')})
            except ValueError:
                pass
            else:
                raise AssertionError('non-JSON candidate accepted')
            assert sorted(x.name for x in scratch.iterdir()) == ['actions-summary.md','data-volume.json']
        assert (root/'data-volume.json').read_bytes() == original_bytes
    print('P0_QUANTITY_BASELINE_CONFLICT_REPLAY_OK; stale candidate rejected, fixture bytes preserved and restored')
    print('P0_INDEPENDENT_SUMMARY_REPLAY_OK; aggregate-only job summary, unknown status retained, repeat stable')
    print('P0_INDEPENDENT_FULL_CANDIDATE_REPLAY_OK; recorded aggregates, history preserved, stable repeat, no publication')

    print('INTEGRATED_SOURCE_SELF_TEST_OK')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--fixtures',help='Local CSV test file (not for scheduled publishing)')
    parser.add_argument('--root',default='.')
    parser.add_argument('--research-ids-only', action='store_true', help='Refresh existing research ID feed without legacy result tabs')
    parser.add_argument('--research-lines-only', action='store_true', help='Refresh existing research line feed without result or ID tabs')
    parser.add_argument('--results-only', action='store_true', help='Legacy result feeds only; do not read line or ID ledger')
    parser.add_argument('--status-only', action='store_true', help='Refresh existing ledger aggregates only')
    parser.add_argument('--legacy-status-only', action='store_true', help='Refresh only existing V100/quality/line aggregates')
    parser.add_argument('--identity-status-only', action='store_true', help='Refresh only existing rider ID ledger aggregates without GAS tabs')
    parser.add_argument('--allow-rebuild',action='store_true',help='Manual repair only, not used by automation')
    parser.add_argument('--jra-volume-preview', action='store_true', help='Read-only JRA aggregate preview; no file writes')
    parser.add_argument('--ki-verified-volume-preview', action='store_true', help='Read-only formal feed aggregate preview')
    parser.add_argument('--ki-ledger-volume-preview', action='store_true', help='Read-only daily and V99 ledger row preview')
    parser.add_argument('--integrated-volume-preview', action='store_true', help='Read-only integrated quantity preview; never publishes')
    parser.add_argument('--independent-volume-preview', action='store_true', help='Read-only V2 quantity candidate without legacy GAS tab requests; retain legacy section')
    parser.add_argument('--integrated-source-self-test', action='store_true')
    parser.add_argument('--legacy-migration-audit', action='store_true', help='Read-only full legacy mapping aggregate; never publishes')
    args=parser.parse_args()
    if args.legacy_migration_audit:
        if len(sys.argv) != 2:
            parser.error('--legacy-migration-audit must run alone')
        run_legacy_migration_audit(os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON', ''))
        return
    if args.research_ids_only or args.research_lines_only or args.results_only:
        if len(sys.argv) != 2 or sum((args.research_ids_only,args.research_lines_only,args.results_only)) != 1:
            parser.error('Independent feed scope must run alone')
    if args.research_lines_only:
        refresh_research_lines(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'], Path(args.root),
                               datetime.now(timezone.utc).strftime('%Y-%m-%d'))
        return
    if args.research_ids_only:
        refresh_research_ids(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'], Path(args.root),
                             datetime.now(timezone.utc).strftime('%Y-%m-%d'))
        return
    if args.integrated_source_self_test:
        integrated_source_self_test(Path(args.root))
        return
    if args.independent_volume_preview:
        if len(sys.argv) != 2:
            parser.error('--independent-volume-preview must run alone')
        preview_integrated_volume(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'], Path(args.root), include_legacy=False)
        return
    if args.integrated_volume_preview:
        preview_integrated_volume(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'], Path(args.root))
        return
    if args.ki_ledger_volume_preview:
        preview_ki_ledger_volume(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'])
        return
    if args.jra_volume_preview:
        preview_jra_volume(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'])
        return
    root=Path(args.root)
    if args.ki_verified_volume_preview:
        preview_ki_verified_volume(root)
        return
    if args.legacy_status_only or args.identity_status_only:
        if len(sys.argv) != 2 or args.legacy_status_only == args.identity_status_only:
            parser.error('Independent status scope must run alone')
        refresh_status_snapshots(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'], root,
                                 scope='legacy' if args.legacy_status_only else 'identity')
        return
    if args.status_only:
        refresh_status_snapshots(os.environ['GOOGLE_SERVICE_ACCOUNT_JSON'], root)
        return
    if args.fixtures:
        with open(args.fixtures,encoding='utf-8-sig',newline='') as f: values=list(csv.reader(f))
    else:
        secret=os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON','')
        if not secret: raise ValueError('GOOGLE_SERVICE_ACCOUNT_JSON is missing; no writes performed')
        values=fetch_sheet(secret)
    data=normalize(values)
    stamp=datetime.now(timezone.utc).strftime('%Y-%m-%d')
    index,rider=construct(data,stamp)
    validate_against_existing(index,rider,root,allow_drop=args.allow_rebuild)
    # Operational diagnostics: distinguish a healthy publish from stale upstream V99 data.
    previous_path=root/'rider-results-feed-v1.json'
    if previous_path.exists():
        previous=json.loads(previous_path.read_text(encoding='utf-8'))
        old_rows=len(previous.get('rows',[]))
        old_latest=previous.get('latestEventDate','')
        delta=len(rider['rows'])-old_rows
        print(f'FEED_AUDIT rows_previous={old_rows} rows_current={len(rider["rows"])} delta={delta} latest_previous={old_latest} latest_current={index["latest_race_date"]}')
        if delta == 0:
            print('WARNING: V96–V99 have no new rider rows relative to the published feed. Check upstream GAS collection and V99 append logs; JSON publishing alone cannot add missing results.',file=sys.stderr)
        if index['latest_race_date']==old_latest:
            print('WARNING: Latest race date has not advanced. Verify source collection settings and trigger executions.',file=sys.stderr)
    latest_date=datetime.strptime(index['latest_race_date'],'%Y-%m-%d').date()
    lag=(datetime.now(timezone.utc).date()-latest_date).days
    print(f'FEED_AUDIT latest_race_lag_days={lag}')
    if lag>7:
        print(f'WARNING: Latest combined race is {lag} days old; collection freshness needs investigation.',file=sys.stderr)
    # Compatibility mode retains the optional snapshot; scheduled scopes are independent.
    if not args.fixtures and not args.results_only:
        try:
            refresh_research_lines(secret, root, stamp)
        except Exception as e:
            print(f'WARNING: Line feed unchanged: {type(e).__name__}',file=sys.stderr)
    if not args.fixtures and not args.results_only:
        try:
            refresh_research_ids(secret, root, stamp)
        except Exception as e:
            print(f'WARNING: ID feed unchanged: {type(e).__name__}',file=sys.stderr)
    # After validation and freshness diagnostics, avoid publishing a date-only
    # change in the scheduled legacy result scope. Retain both old files exactly.
    if args.results_only:
        old_index=json.loads((root/'results-feed-v1.json').read_text(encoding='utf-8'))
        old_rider=json.loads((root/'rider-results-feed-v1.json').read_text(encoding='utf-8'))
        if research_results_unchanged(index,rider,old_index,old_rider):
            print('RESULT_FEED_PAIR_UNCHANGED: retained last published content snapshot; read completed')
            return
    # Stage both serialized feeds before replacing either baseline.
    # GitHub Actions will only commit if this entire step succeeds.
    index_json=json.dumps(index,ensure_ascii=False,separators=(',',':'))+'\n'
    rider_json=json.dumps(rider,ensure_ascii=False,separators=(',',':'))+'\n'
    json.loads(index_json); json.loads(rider_json)
    write_atomic(root/'results-feed-v1.json',index)
    write_atomic(root/'rider-results-feed-v1.json',rider)
    print(f'Validated: {index["summary"]["races"]} races, {rider["summary"]["rows"]} rows, {rider["summary"]["riders"]} riders; latest {index["latest_race_date"]}')


if __name__=='__main__':
    try: main()
    except Exception as e:
        print(f'ABORT (public JSON unchanged): {e}',file=sys.stderr)
        sys.exit(1)
