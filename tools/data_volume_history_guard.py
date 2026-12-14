"""Shared append-only history guard for CI and pre-publication validation."""
def histories(obj, path=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ('history', 'qualityHistory'):
                yield path + (k,), v
            else:
                yield from histories(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            key = v.get('label', i) if isinstance(v, dict) else i
            yield from histories(v, path + (key,))

def preserve(old, new):
    def index(document):
        result = {}
        for key, rows in histories(document):
            if key in result or not isinstance(rows, list):
                raise ValueError('ambiguous or invalid history: ' + str(key))
            result[key] = rows
        return result

    current = index(new)
    for key, rows in index(old).items():
        if key not in current or current[key][:len(rows)] != rows:
            raise ValueError('history removed, changed or reordered: ' + str(key))
    if old.get('schema') == 'race-data-volume-v1':
        if new.get('schema') != old['schema']:
            raise ValueError('schema changed')
        for sport in ('ki', 'jra'):
            for name, item in old[sport].items():
                if isinstance(item, dict) and 'countBasis' in item:
                    candidate = new[sport][name]
                    for field in ('unit', 'countBasis'):
                        if candidate.get(field) != item[field]:
                            raise ValueError('count definition changed: ' + sport + '/' + name + '/' + field)

def append_observation(rows, day, metrics):
    """Append a changed observation without modifying the existing history."""
    from datetime import date
    date.fromisoformat(day)
    if not metrics or set(metrics) & {'date','sequence'}:
        raise ValueError('invalid observation metrics')
    if any(v is not None and (type(v) is not int or v < 0) for v in metrics.values()):
        raise ValueError('invalid observation count')
    if ('numerator' in metrics) != ('denominator' in metrics):
        raise ValueError('incomplete ratio')
    if metrics.get('numerator') is not None and metrics.get('denominator') is not None and metrics['numerator'] > metrics['denominator']:
        raise ValueError('ratio exceeds denominator')
    if rows and day < rows[-1]['date']:
        raise ValueError('observation date regressed')
    if rows and rows[-1]['date'] == day and all(rows[-1].get(k) == v for k,v in metrics.items()) and all(k in rows[-1] for k in metrics):
        return list(rows)
    seq = max((r.get('sequence',1) for r in rows if r['date']==day),default=0)+1
    return list(rows)+[dict(date=day,sequence=seq,**metrics)]

def quantity_candidate(old, day, totals):
    """Build a provisional copy from allowlisted totals; never publish."""
    from copy import deepcopy
    allowed = {'ki': {'cards','results','form','races','lines','identity'},
               'jra': {'results','horses','pedigree','tracks'}}
    if set(totals) != set(allowed) or any(set(totals[s]) != allowed[s] for s in allowed):
        raise ValueError('incomplete or unexpected quantity fields')
    new = deepcopy(old)
    if day < old['asOf']:
        raise ValueError('snapshot date regressed')
    for sport, names in allowed.items():
        for name in names:
            value = totals[sport][name]
            if type(value) is not int or value < 0:
                raise ValueError('unconfirmed or invalid total')
            item = new[sport][name]
            if value != item['total']:
                # Related coverage, period and quality require fresh measurements.
                raise ValueError('changed total requires complete metric refresh: '+sport+'/'+name)
            item['history'] = append_observation(item['history'],day,{'total':value})
    # Candidate is deliberately not a publishable snapshot: other metrics may be stale.
    preserve(old,new)
    return new

def daily_quality_candidate(old, day, entry_rows, entry_races, result_rows, result_races, line_rows, joined):
    """Dry-run daily ledger metrics only; preserve all other sections."""
    from copy import deepcopy
    counts = (entry_rows, entry_races, result_rows, result_races, line_rows, joined)
    if any(type(v) is not int or v < 0 for v in counts):
        raise ValueError('invalid daily counts')
    if not (entry_races <= entry_rows and result_races <= result_rows and line_rows <= entry_rows and joined <= result_rows):
        raise ValueError('invalid daily denominators')
    new = deepcopy(old)
    cards, results = new['ki']['cards'], new['ki']['results']
    if day < old['asOf']:
        raise ValueError('snapshot date regressed')
    for item,total in ((cards,entry_races),(results,result_rows)):
        if total != item['total']:
            item['change'] = total-item['total']
        item['total'] = total
        item['daily'] = None
        item['acquiredToday'] = None
        item['history'] = append_observation(item['history'],day,{'total':total})
    coverage = cards['coverage'][0]
    if coverage['label'] != 'ライン項目記載率' or results['joinRate'][0]['label'] != '出走表・結果の本人情報結合率':
        raise ValueError('daily metric label changed')
    ratio = dict(numerator=line_rows,denominator=entry_rows)
    coverage['history'] = append_observation(coverage['history'],day,ratio)
    coverage.update(ratio)
    cards['missing'][0]['count'] = entry_rows-line_rows
    # Existing baseline has no dated join history; do not invent old observations.
    join = results['joinRate'][0]
    join_ratio = dict(numerator=joined, denominator=result_rows)
    join['history'] = append_observation(join.get('history', []), day, join_ratio)
    join.update(join_ratio)
    cards['notes'] = f'出走表{entry_rows:,}行。ライン記載{line_rows:,}行。'
    results['notes'] = f'{result_races:,}R。V99と合算しない。当日取得日付件数は未確認。'
    preserve(old,new)
    return new

def daily_candidate_self_test():
    from copy import deepcopy
    from pathlib import Path
    import json
    old = json.loads((Path(__file__).resolve().parents[1]/'data-volume.json').read_text(encoding='utf-8'))
    baseline = deepcopy(old)
    c, r = old['ki']['cards'], old['ki']['results']
    entry_rows = c['coverage'][0]['denominator']
    line_rows = c['coverage'][0]['numerator']
    result_rows = r['total']
    joined = r['joinRate'][0]['numerator']
    day = old['asOf']
    new = daily_quality_candidate(old,day,entry_rows+7,c['total']+1,result_rows+7,1,line_rows+7,joined+7)
    assert old == baseline
    assert new['ki']['cards']['total']==c['total']+1
    assert new['ki']['results']['change']==7
    assert new['ki']['cards']['coverage'][0]['numerator']==line_rows+7
    assert new['ki']['cards']['missing'][0]['count']==entry_rows-line_rows
    assert new['ki']['results']['joinRate'][0]['denominator']==result_rows+7
    join = new['ki']['results']['joinRate'][0]
    assert join['history'][-1] == dict(date=day, sequence=1, numerator=joined+7, denominator=result_rows+7)
    assert len(join['history']) == 1
    later = daily_quality_candidate(new,day,entry_rows+7,c['total']+1,result_rows+7,1,line_rows+7,joined+6)
    assert later['ki']['results']['joinRate'][0]['history'] == [*join['history'],dict(date=day,sequence=2,numerator=joined+6,denominator=result_rows+7)]
    preserve(new,later)
    assert new['ki']['results']['daily'] is None
    assert new['jra']==old['jra']
    assert new['ki']['form']==old['ki']['form']
    preserve(old,new)
    again = daily_quality_candidate(new,day,entry_rows+7,c['total']+1,result_rows+7,1,line_rows+7,joined+7)
    assert again==new
    try:
        daily_quality_candidate(old,day,1,1,1,1,2,1)
    except ValueError:
        pass
    else:
        raise AssertionError('invalid daily ratio accepted')

def candidate_self_test():
    from copy import deepcopy
    names = {'ki': ('cards','results','form','races','lines','identity'),
             'jra': ('results','horses','pedigree','tracks')}
    old = {'schema':'race-data-volume-v1','asOf':'2026-11-29'}
    totals = {}
    for sport, fields in names.items():
        old[sport] = {n:dict(total=1,unit='R',countBasis=n,history=[dict(date=old['asOf'],total=1)]) for n in fields}
        totals[sport] = {n:1 for n in fields}
    assert quantity_candidate(old,old['asOf'],totals)==old
    candidate = quantity_candidate(old,'2026-11-30',totals)
    assert candidate['ki']['cards']['history'][-1]['sequence']==1
    assert len(old['ki']['cards']['history'])==1
    bad = deepcopy(totals)
    bad['ki']['cards']=2
    try:
        quantity_candidate(old,old['asOf'],bad)
    except ValueError:
        pass
    else:
        raise AssertionError('changed total without quality refresh accepted')

def observation_self_test():
    old = [{'date':'2026-11-29','total':1}]
    assert append_observation(old,'2026-11-29',{'total':1}) == old
    new = append_observation(old,'2026-11-29',{'total':2})
    assert new[-1] == {'date':'2026-11-29','sequence':2,'total':2}
    assert append_observation(new,'2026-11-29',{'total':2}) == new
    assert append_observation(new,'2026-11-30',{'total':2})[-1]['sequence']==1
    preserve({'history':old},{'history':new})
    for day,metrics in [('2026-11-28',{'total':1}),('2026-11-29',{'numerator':3,'denominator':2}),('2026-11-29',{'total':-1})]:
        try:
            append_observation(new,day,metrics)
        except ValueError:
            continue
        raise AssertionError('invalid observation accepted')

def validate_candidate(old, new):
    """Structural preflight only; does not authorize publication."""
    from datetime import date
    preserve(old, new)
    if new.get('schema') != 'race-data-volume-v1':
        raise ValueError('invalid candidate schema')
    date.fromisoformat(new['asOf'])
    def count(v):
        return type(v) is int and v >= 0
    for sport, names in {'ki': ('cards','results','form','races','lines','identity','verifiedRiderResults'),
                         'jra': ('results','horses','pedigree','tracks')}.items():
        for name in names:
            item = new[sport][name]
            if not count(item['total']) or not item['history'] or item['history'][-1]['total'] != item['total']:
                raise ValueError('candidate total/history mismatch: '+sport+'/'+name)
            if item.get('measuredOn') is not None and item['measuredOn'] != item['history'][-1]['date']:
                raise ValueError('candidate measuredOn/history mismatch: '+sport+'/'+name)
            for field in ('daily','acquiredToday'):
                if item.get(field) is not None and not count(item[field]):
                    raise ValueError('invalid candidate count: '+field)
            if item.get('change') is not None and type(item['change']) is not int:
                raise ValueError('invalid candidate delta')
    def walk(obj):
        if isinstance(obj, dict):
            if 'numerator' in obj or 'denominator' in obj:
                n, d = obj['numerator'], obj['denominator']
                if any(v is not None and not count(v) for v in (n,d)) or (n is not None and d is not None and n > d):
                    raise ValueError('invalid candidate ratio')
                history = obj.get('history', [])
                if history and any(history[-1].get(k) != obj[k] for k in ('numerator','denominator')):
                    raise ValueError('candidate ratio/history mismatch: '+obj.get('label',''))
            for v in obj.values():
                walk(v)
        elif isinstance(obj, list):
            for v in obj:
                walk(v)
    walk(new)
    for path, rows in histories(new):
        previous = None
        for row in rows:
            key = (date.fromisoformat(row['date']), row.get('sequence',1))
            if type(key[1]) is not int or key[1] < 1 or (previous is not None and key <= previous):
                raise ValueError('invalid candidate observation order: '+str(path))
            previous = key


def preflight_self_test():
    from copy import deepcopy
    from pathlib import Path
    import json
    old = json.loads((Path(__file__).resolve().parents[1]/'data-volume.json').read_text(encoding='utf-8'))
    validate_candidate(old, old)
    for kind in ('total','rider_total','rider_date','ratio','ratio_history','duplicate'):
        bad = deepcopy(old)
        if kind == 'total':
            bad['ki']['cards']['total'] += 1
        elif kind == 'rider_total':
            bad['ki']['verifiedRiderResults']['total'] += 1
        elif kind == 'rider_date':
            bad['ki']['verifiedRiderResults']['measuredOn'] = '1900-01-01'
        elif kind == 'ratio':
            bad['ki']['cards']['coverage'][0]['numerator'] = bad['ki']['cards']['coverage'][0]['denominator'] + 1
        elif kind == 'ratio_history':
            metric = bad['ki']['cards']['coverage'][0]
            metric['numerator'] = metric['numerator'] - 1 if metric['numerator'] else 1
        else:
            bad['ki']['cards']['history'].append(deepcopy(bad['ki']['cards']['history'][-1]))
        try:
            validate_candidate(old,bad)
        except ValueError:
            continue
        raise AssertionError('invalid candidate accepted: '+kind)


def git_publication_rehearsal():
    """Offline Git transport rehearsal; never uses the production repo or remote."""
    import subprocess
    from pathlib import Path
    from tempfile import TemporaryDirectory
    with TemporaryDirectory() as directory:
        root = Path(directory)
        remote = root / 'remote.git'
        first = root / 'first'
        second = root / 'second'
        def git(path, *args, expect=True):
            result = subprocess.run(['git', '-C', str(path), *args],
                                    capture_output=True, check=False)
            if (result.returncode == 0) != expect:
                raise AssertionError('unexpected fixture git status: ' + args[0])
            return result.stdout
        def configure(path):
            git(path, 'config', 'user.name', 'Offline rehearsal')
            git(path, 'config', 'user.email', 'fixture@example.invalid')
            git(path, 'config', 'commit.gpgsign', 'false')
        def head(path):
            return git(path, 'rev-parse', 'HEAD').strip()
        def remote_head():
            return git(remote, 'rev-parse', 'refs/heads/main').strip()
        def remote_quantity():
            return git(remote, 'show', 'refs/heads/main:data-volume.json')
        def commit_quantity(path, contents, message):
            (path / 'data-volume.json').write_bytes(contents)
            git(path, 'add', '--', 'data-volume.json')
            assert git(path, 'diff', '--cached', '--name-only').splitlines() == [b'data-volume.json']
            git(path, 'commit', '-m', message)
            assert git(path, 'diff-tree', '--no-commit-id', '--name-only', '-r', 'HEAD').splitlines() == [b'data-volume.json']
            return head(path)

        git(root, 'init', '--bare', '--initial-branch=main', str(remote))
        git(root, 'clone', str(remote), str(first))
        configure(first)
        baseline = b'{"fixture":1}\n'
        candidate = b'{"fixture":2}\n'
        concurrent = b'{"fixture":3}\n'
        (first / 'data-volume.json').write_bytes(baseline)
        (first / 'unrelated.txt').write_bytes(b'unchanged\n')
        git(first, 'add', '--', 'data-volume.json', 'unrelated.txt')
        git(first, 'commit', '-m', 'fixture baseline')
        git(first, 'push', 'origin', 'HEAD:refs/heads/main')
        initial = remote_head()
        git(root, 'clone', str(remote), str(second))
        configure(second)
        # Prepare two competing commits from the identical baseline.
        publication = commit_quantity(first, candidate, 'fixture publish')
        stale = commit_quantity(second, concurrent, 'fixture competing publish')
        assert publication != stale
        assert git(first, 'rev-parse', 'HEAD^').strip() == initial
        assert git(second, 'rev-parse', 'HEAD^').strip() == initial
        git(first, 'push', 'origin', 'HEAD:refs/heads/main')
        assert remote_head() == publication and remote_quantity() == candidate
        git(second, 'push', 'origin', 'HEAD:refs/heads/main', expect=False)
        assert remote_head() == publication and remote_quantity() == candidate

        # Exact recovery as a NEW commit, never reset/force the remote.
        recovery = commit_quantity(first, baseline, 'fixture recover baseline')
        git(first, 'push', 'origin', 'HEAD:refs/heads/main')
        assert remote_head() == recovery and remote_quantity() == baseline
        assert git(remote, 'show', 'refs/heads/main:unrelated.txt') == b'unchanged\n'

        # A concurrent newer publication wins over an already-prepared rollback.
        git(second, 'fetch', 'origin', 'main')
        git(second, 'reset', '--hard', 'origin/main')  # disposable fixture only
        publication = commit_quantity(first, candidate, 'fixture publish again')
        git(first, 'push', 'origin', 'HEAD:refs/heads/main')
        git(second, 'fetch', 'origin', 'main')
        git(second, 'reset', '--hard', 'origin/main')  # disposable fixture only
        recovery = commit_quantity(first, baseline, 'fixture stale recovery')
        newer = commit_quantity(second, concurrent, 'fixture newer publication')
        git(second, 'push', 'origin', 'HEAD:refs/heads/main')
        git(first, 'push', 'origin', 'HEAD:refs/heads/main', expect=False)
        assert remote_head() == newer and remote_quantity() == concurrent
        assert git(remote, 'show', 'refs/heads/main:unrelated.txt') == b'unchanged\n'
        assert git(remote, 'show', initial.decode() + ':data-volume.json') == baseline
    print('P0_QUANTITY_GIT_REHEARSAL_OK; normal push rejects stale publish and rollback, fixture recovery exact')


def self_test():
    git_publication_rehearsal()
    preflight_self_test()
    observation_self_test()
    candidate_self_test()
    daily_candidate_self_test()
    duplicate = {'metrics':[{'label':'x','history':[]},{'label':'x','history':[]}]}
    try:
        preserve({}, duplicate)
    except ValueError:
        pass
    else:
        raise AssertionError('ambiguous history accepted')
    baseline = {'schema':'race-data-volume-v1','ki':{'cards':{'unit':'R','countBasis':'original','history':[]}},'jra':{}}
    from copy import deepcopy
    for field in ('unit','countBasis'):
        changed = deepcopy(baseline)
        changed['ki']['cards'][field] = 'changed'
        try:
            preserve(baseline, changed)
        except ValueError:
            continue
        raise AssertionError('definition mutation accepted: ' + field)
    old = {'history':[{'date':'2026-11-29','total':1}]}
    preserve(old, {'history':old['history'] + [{'date':'2026-11-30','total':2}]})
    # A legacy branch can predate the explicit sequence schema. Detect that
    # format difference rather than silently rewriting historic observations.
    explicit = {'history':[{'date':'2026-11-29','total':1,'sequence':1}]}
    for previous, current in ((old, explicit), (explicit, old)):
        try:
            preserve(previous, current)
        except ValueError:
            pass
        else:
            raise AssertionError('implicit/explicit historical sequence mutation accepted')
    preserve(explicit, {'history':explicit['history'] +
                        [{'date':'2026-11-29','sequence':2,'total':2}]})
    for bad in ({'history':[]}, {'history':[{'date':'2026-11-29','total':2}]}, {}):
        try:
            preserve(old, bad)
        except ValueError:
            continue
        raise AssertionError('negative history test failed')

def quality_self_test():
    from copy import deepcopy
    old = {'qualityHistory': [
        {'date':'2026-11-29','sequence':1,'numerator':1,'denominator':3},
        {'date':'2026-11-29','sequence':2,'numerator':2,'denominator':3}
    ]}
    good = deepcopy(old)
    good['qualityHistory'].append({'date':'2026-11-30','sequence':1,'numerator':3,'denominator':3})
    preserve(old, good)
    for field, value in [('numerator',0),('denominator',4),('sequence',3)]:
        bad = deepcopy(old)
        bad['qualityHistory'][0][field] = value
        try:
            preserve(old, bad)
        except ValueError:
            continue
        raise AssertionError('quality mutation not detected: ' + field)
    bad = deepcopy(old)
    bad['qualityHistory'].reverse()
    try:
        preserve(old, bad)
    except ValueError:
        return
    raise AssertionError('history reorder not detected')


if __name__ == '__main__':
    import argparse
    import json
    from pathlib import Path
    parser = argparse.ArgumentParser()
    parser.add_argument('old', nargs='?')
    parser.add_argument('new', nargs='?')
    args = parser.parse_args()
    self_test()
    quality_self_test()
    if bool(args.old) != bool(args.new):
        parser.error('both old and new paths required')
    if args.old:
        preserve(json.loads(Path(args.old).read_text(encoding='utf-8')), json.loads(Path(args.new).read_text(encoding='utf-8')))
    print('DATA_VOLUME_HISTORY_GUARD_OK')
