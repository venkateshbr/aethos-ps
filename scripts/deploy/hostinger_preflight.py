"""Status-only reconciliation for the pinned #530 production baseline."""

import hashlib
import http.client
import json
import os
import re
import ssl

VM_ID = 1695814
PROJECT = 'aethos-ps'
VM = f'/api/vps/v1/virtual-machines/{VM_ID}'
PROJECTS = VM + '/docker'
CONTENTS = PROJECTS + '/' + PROJECT
CONTAINERS = CONTENTS + '/containers'
BASELINE_REF = (
    'https://github.com/venkateshbr/aethos-ps/blob/'
    'ba5feadf7a81480a95d9ca670c1896be8606f031/docker-compose.hostinger.registry.yml'
)
BASELINE_COMPOSE_SHA256 = '788e77620035fd363b620365a70b400be90c8c58653a06de3a71507a11b4f1fe'
MAX_BYTES = 1024 * 1024
UNAVAILABLE_ERRORS = (ValueError, TypeError, KeyError, OSError, http.client.HTTPException, RecursionError)


def require(condition):
    if not condition:
        raise ValueError()


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result)
        result[key] = value
    return result


def invalid_constant(_):
    raise ValueError()


def decode(data):
    require(len(data) <= MAX_BYTES)
    return json.loads(data, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def get_json(token, path):
    require(path in (VM, PROJECTS, CONTAINERS, CONTENTS))
    # Direct verified TLS: no redirect, proxy, .netrc or URL machinery.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_default_certs()
    connection = http.client.HTTPSConnection('developers.hostinger.com', timeout=10, context=context)
    try:
        connection.request('GET', path, headers={
            'Accept': 'application/json',
            'Authorization': 'Bearer ' + token,
        })
        with connection.getresponse() as response:
            require(response.status == 200)
            return decode(response.read(MAX_BYTES + 1).decode('utf-8'))
    finally:
        connection.close()


def rows(data):
    require(isinstance(data, list) and all(isinstance(row, dict) for row in data))
    return data


def text(value):
    require(isinstance(value, str) and bool(value.strip()))
    return value


def absolute_path(value):
    require(text(value).startswith('/'))
    return value


def running(data):
    result = {}
    seen = set()
    for row in rows(data):
        cid = text(row['id'])
        require(re.fullmatch(r'[0-9a-f]{12,64}', cid))
        key = cid[:12]
        require(key not in seen)
        seen.add(key)
        if text(row['state']) == 'running':
            result[key] = (cid, text(row['image']))
    return result


def same_running(left, right):
    if left.keys() != right.keys():
        return False
    for key, (cid, image) in left.items():
        other_id, other_image = right[key]
        if image != other_image or not (cid.startswith(other_id) or other_id.startswith(cid)):
            return False
    return True


def host_inventory(proof):
    require(isinstance(proof, dict) and set(proof) == {'path', 'running'})
    path = absolute_path(proof['path'])
    items = proof['running']
    require(isinstance(items, dict) and items)
    result = {}
    for cid, image in items.items():
        require(re.fullmatch(r'[0-9a-f]{64}', cid) and cid[:12] not in result)
        result[cid[:12]] = (cid, text(image))
    return path, result


def inspect(fetch, proof):
    result = dict(vm='not_checked', project='not_checked', manager_running='not_checked',
                  host_running_and_path='not_checked', source='not_checked',
                  rollback='not_verifiable_by_get')
    stage = 'vm'
    try:
        vm = fetch(VM)
        require(isinstance(vm, dict) and type(vm.get('id')) is int)
        if vm['id'] != VM_ID:
            result[stage] = 'mismatch'
            return result
        result[stage] = 'match'

        stage = 'project'
        matches = [row for row in rows(fetch(PROJECTS)) if text(row['name']) == PROJECT]
        if len(matches) != 1:
            result[stage] = 'ambiguous' if matches else 'not_found'
            return result
        project = matches[0]
        result[stage] = 'match'

        stage = 'manager_running'
        listed = running(project['containers'])
        detailed = running(fetch(CONTAINERS))
        if not same_running(listed, detailed):
            result[stage] = 'mismatch'
            return result
        if not listed:
            result[stage] = 'no_running_containers'
            return result
        result[stage] = 'match'

        stage = 'host_running_and_path'
        path, local = host_inventory(proof)
        if (absolute_path(project['path']) != path or not same_running(listed, local)
                or not same_running(detailed, local)):
            result[stage] = 'mismatch'
            return result
        result[stage] = 'match'

        stage = 'source'
        # The endpoint can also return private environment data; never access,
        # compare, persist, or report that field. Never fetch returned URLs.
        contents = fetch(CONTENTS)
        require(isinstance(contents, dict))
        content = text(contents['content'])
        if content == BASELINE_REF:
            result[stage] = 'reference_match'
        elif hashlib.sha256(content.encode('utf-8')).hexdigest() == BASELINE_COMPOSE_SHA256:
            result[stage] = 'compose_bytes_match'
        else:
            # No documented completeness/redaction signal. No mismatch claim.
            result[stage] = 'unavailable'
    except UNAVAILABLE_ERRORS:
        result[stage] = 'unavailable'
    return result


def main():
    proof = None
    raw = os.environ.pop('HOSTINGER_PREFLIGHT_INVENTORY', '')
    try:
        proof = decode(raw)
    except UNAVAILABLE_ERRORS:
        pass
    token = os.environ.pop('HOSTINGER_API_KEY', '')

    def fetch(path):
        require(token.isascii() and re.fullmatch(r'[A-Za-z0-9._~+/=-]+', token))
        return get_json(token, path)

    result = inspect(fetch, proof)
    print(json.dumps(result))
    return 0 if result['host_running_and_path'] == 'match' and result['source'] in (
        'reference_match', 'compose_bytes_match',
    ) else 1


if __name__ == '__main__':
    raise SystemExit(main())
