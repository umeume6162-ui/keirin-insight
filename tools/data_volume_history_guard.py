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
    current = dict(histories(new))
    for key, rows in histories(old):
        if key not in current or current[key][:len(rows)] != rows:
            raise ValueError('history removed, changed or reordered: ' + str(key))

def self_test():
    old = {'history':[{'date':'2026-11-29','total':1}]}
    preserve(old, {'history':old['history'] + [{'date':'2026-11-30','total':2}]})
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
