"""Pure, deterministic T3 admission plan. No network, account access, process launch or locking."""
import argparse
import json
import math
import os
from pathlib import Path
import time

ROUTES = {
    'discovery': ('antigravity', 'Antigravity', 'gemini-4-neon'),
    'implementation': ('claudeAgent_2', 'Jahrix2', 'claude-opus-5-6'),
    'review': ('claudeAgent', 'Claude', 'claude-sonnet-5-6'),
}
ROUTE_FIELDS = ('provider', 'account', 'model')
ROUTES_FILE = Path('.config/jahrix-stack/megacook-routes.json')
RESERVE = dict(cpu=1, ram=1.5, vram=0.75, disk=5)  # cores and GB
PRESSURE_RESOURCE = {
    'cpu': 'cpu',
    'ram': 'ram',
    'memory': 'ram',
    'vram': 'vram',
    'gpu': 'vram',
    'disk': 'disk',
    'io': 'disk',
}
MAX_AGE = 600
WORKERS = 3  # without word from the user


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def text(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def norm_checkout(value):
    raw = text(value)
    return os.path.normcase(os.path.normpath(raw)) if raw is not None else None


def norm_project(project):
    raw = text(project)
    if raw is None:
        return ''
    if raw.lower().startswith('local:'):
        rest = text(raw[6:])
        return 'local:' + os.path.normcase(os.path.normpath(rest)) if rest is not None else ''
    host, sep, rest = raw.partition('/')
    if sep and host.lower() == 'github.com':
        path = rest.strip('/')
        return 'github.com/' + path.lower() if path else ''
    return raw


def load_routes(path=None):
    target = Path.home() / ROUTES_FILE if path is None else Path(path)
    if not target.exists() and not target.is_symlink():
        return dict(ROUTES)
    try:
        data = json.loads(target.read_text(encoding='utf-8-sig'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f'invalid routes file {target}: {e}') from e
    if not isinstance(data, dict):
        raise ValueError(f'invalid routes file {target}: expected JSON object')
    expected_roles = set(ROUTES)
    actual_roles = set(data)
    if actual_roles != expected_roles:
        missing = sorted(expected_roles - actual_roles)
        extra = sorted(actual_roles - expected_roles)
        parts = []
        if missing:
            parts.append('missing roles: ' + ', '.join(missing))
        if extra:
            parts.append('unknown roles: ' + ', '.join(extra))
        raise ValueError(f'invalid routes file {target}: ' + '; '.join(parts))
    parsed = {}
    expected_fields = set(ROUTE_FIELDS)
    for role in ROUTES:
        entry = data[role]
        if not isinstance(entry, dict):
            raise ValueError(f'invalid routes file {target}: route {role!r} must be an object')
        if set(entry) != expected_fields:
            raise ValueError(
                f'invalid routes file {target}: route {role!r} must have keys {", ".join(ROUTE_FIELDS)}'
            )
        values = []
        for field in ROUTE_FIELDS:
            val = entry[field]
            if type(val) is not str or not val.strip():
                raise ValueError(
                    f'invalid routes file {target}: route {role!r} field {field!r} must be a non-empty string'
                )
            values.append(val.strip())
        parsed[role] = tuple(values)
    return parsed


def fresh(at, now):
    return number(at) and 0 <= now - at <= MAX_AGE


def rank(job):
    return job['impact'] * job['confidence'] / (job['cost'] + job['risk'])


def key(j):
    issue = ' '.join(j['issue'].casefold().split()) if isinstance(j.get('issue'), str) else ''
    return norm_project(j.get('project')), issue


def field_value(j, field):
    value = j.get(field)
    if field == 'checkout':
        return norm_checkout(value)
    if field in ('candidate', 'builder'):
        return text(value)
    return type(value), value


def slots(j):
    count = j.get('slots', 1)
    if type(count) is not int or not 1 <= count <= 3:
        raise ValueError('invalid worker count')
    return count


def limit(workers):
    """How many workers may run at once. 'adaptive' sets no number: memory, processor, graphics, disk and quota decide alone."""
    if workers is None:
        return WORKERS
    if workers == 'adaptive':
        return math.inf
    if type(workers) is not int or workers < 1:
        raise ValueError("workers must be a whole number from 1 or 'adaptive'")
    return workers


def merge(jobs):
    unique = {}
    for j in jobs:
        if j.get('role') not in ROUTES or not all(key(j)):
            raise ValueError('missing issue, project or known role')
        if any(type(j[k]) is not int or not 1 <= j[k] <= 5
               for k in ('impact', 'confidence', 'risk', 'cost')):
            raise ValueError('score components must be integers 1..5')
        if any(not number(j[k]) or j[k] < 0 for k in RESERVE) or not j['ram'] or not j['cpu']:
            raise ValueError('invalid resource estimate')
        if not isinstance(j['evidence'], list) or not all(isinstance(v, str) and v.strip() for v in j['evidence']):
            raise ValueError('evidence must be a list of references')
        if type(j.get('attempts', 0)) is not int or j.get('attempts', 0) < 0:
            raise ValueError('invalid attempts')
        slots(j)
        prior = unique.get(key(j))
        if prior is None:
            unique[key(j)] = dict(j)
            continue
        # Two reports may concern the same symptom but different revisions or stages.
        # Preserve all evidence, never let a duplicate turn a blocked job into a runnable one.
        for field in ('role', 'checkout', 'isolated', 'candidate', 'builder', 'owner', 'blocked'):
            if field_value(prior, field) != field_value(j, field):
                prior['blocked'] = 'reconcile duplicate scope'
        prior['evidence'] = sorted(set(prior['evidence'] + j['evidence']))
        for field in (*RESERVE, 'risk', 'cost', 'impact'):
            prior[field] = max(j[field], prior[field])
        prior['confidence'] = min(prior['confidence'], j['confidence'])
        prior['attempts'] = max(prior.get('attempts', 0), j.get('attempts', 0))
        prior['slots'] = max(slots(prior), slots(j))
    return sorted(unique.values(), key=lambda j: (-rank(j), key(j)))


def account_reason(j, state, now, routes):
    provider, name, model = routes[j['role']]
    providers = state.get('providers')
    p = providers.get(provider) if isinstance(providers, dict) else None
    if not isinstance(p, dict):
        return 'unconfirmed account, subscription or model'
    if (p.get('available') is not True or p.get('account') != name or p.get('model') != model
            or p.get('subscription') is not True or p.get('paid_fallback') is not False):
        return 'unconfirmed account, subscription or model'
    if not fresh(p.get('observed'), now):
        return 'refresh provider quota'
    left = p.get('remaining')
    if (not isinstance(left, list) or len(left) < 2
            or any(not number(x) or not 0 <= x <= 100 for x in left) or min(left) <= 5):
        return 'quota unknown or at reserve'
    return None


def allocate(jobs, state, active, now=None, routes=None, workers=None):
    """free is measured after current load. pending holds allocations not reflected in that sample."""
    now = time.time() if now is None else now
    routes = load_routes() if routes is None else routes
    raw_pressure = state.get('pressure')
    raw_free = state.get('free')
    pressure_ok = (isinstance(raw_pressure, dict)
                   and all(type(v) is str and v in ('none', 'elevated') for v in raw_pressure.values()))
    elevated_resources = set()
    elevated_all = False
    if pressure_ok:
        for pk, pv in raw_pressure.items():
            if pv == 'elevated':
                target = PRESSURE_RESOURCE.get(pk)
                if target is None:
                    elevated_all = True
                else:
                    elevated_resources.add(target)
    machine_blocked = not pressure_ok or not isinstance(raw_free, dict)
    free = {}
    for k, keep in RESERVE.items():
        value = raw_free.get(k) if isinstance(raw_free, dict) else None
        if not number(value):
            if k != 'vram' or value is not None:
                machine_blocked = True
            free[k] = 0
            continue
        if value < keep:
            # A game may fill the graphics card. Only jobs that need it wait.
            machine_blocked = machine_blocked or k != 'vram'
            free[k] = 0
            continue
        elevated = elevated_all or k in elevated_resources
        free[k] = (value - keep) * (0.5 if elevated else 1)
    busy = {key(j) for j in active}
    owned = {co for j in active if (co := norm_checkout(j.get('checkout'))) is not None}
    capacity = limit(workers) - sum(slots(j) for j in active)
    for j in active:
        if j.get('pending'):
            for k in RESERVE:
                need = j.get(k)
                if not number(need) or need < 0:
                    raise ValueError('invalid pending reservation')
                free[k] -= need
                if k != 'vram' and free[k] < 0:
                    machine_blocked = True
    ready, held = [], []
    for j in merge(jobs):
        role = j['role']
        co = norm_checkout(j.get('checkout'))
        reason = j.get('blocked') or account_reason(j, state, now, routes)
        if not reason:
            if not fresh(state.get('observed'), now):
                reason = 'refresh machine load'
            elif not j['evidence'] or j.get('attempts', 0) >= 3:
                reason = 'missing evidence or iteration cap'
            elif key(j) in busy or j.get('owner') or (co is not None and co in owned):
                reason = 'already owned'
            elif role == 'implementation' and (co is None or j.get('isolated') is not True):
                reason = 'require isolated checkout or patch destination'
            elif role == 'review' and (text(j.get('candidate')) is None or text(j.get('builder')) is None):
                reason = 'require exact candidate and separate builder reference'
            elif slots(j) > capacity:
                reason = 'worker capacity'
            elif machine_blocked or any(j[k] and free[k] < j[k] for k in RESERVE):
                reason = 'machine headroom'
        if reason:
            held.append(dict(j, reason=reason))
            continue
        provider, _, model = routes[role]
        ready.append(dict(j, provider=provider, model=model, score=round(rank(j), 3)))
        capacity -= slots(j)
        if co is not None:
            owned.add(co)
        for k in RESERVE:
            free[k] -= j[k]
    return dict(ready=ready, held=held)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('queue', type=Path)
    parser.add_argument('snapshot', type=Path)
    args = parser.parse_args()
    queue, sample = [json.loads(f.read_text(encoding='utf-8-sig')) for f in (args.queue, args.snapshot)]
    if not all(isinstance(queue.get(k), list) for k in ('jobs', 'active')):
        parser.error('queue needs a jobs list and an active list, which may be empty')
    try:
        routes = load_routes()
        result = allocate(queue['jobs'], sample, queue['active'], routes=routes, workers=queue.get('workers'))
    except ValueError as e:
        parser.error(str(e))
    print(json.dumps(result, indent=2, allow_nan=False))
