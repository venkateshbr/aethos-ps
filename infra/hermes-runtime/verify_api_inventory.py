#!/usr/bin/env python3
"""Offline/synthetic acceptance probe. Never point this at the live gateway."""
import argparse
import asyncio
import atexit
import json
import os
from pathlib import Path
import secrets
import shutil
import site
import subprocess
import sys
import tempfile

SOURCE = Path('/usr/local/lib/hermes-agent')
PY314 = Path('/opt/aethos-hermes-runtime/py314')
PIN = 'd8778557d325ba4ad5c7da02ec9717c7e7b72e66'
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
BRIDGE = REPO / 'integrations/hermes/aethos_mcp_server.py'


async def probe(home, args):
    from aiohttp import ClientSession, ClientTimeout, web
    from ruamel.yaml import YAML

    yaml = YAML(typ='safe')

    seen = []

    async def completion(request):
        data = await request.json()
        seen.append([t['function']['name'] for t in data.get('tools', [])])
        if data.get('stream'):
            chunk = {'id': 'chatcmpl-synthetic', 'object': 'chat.completion.chunk',
                     'created': 1, 'model': data['model'], 'choices': [{'index': 0,
                     'delta': {'role': 'assistant', 'content': 'synthetic inventory only'},
                     'finish_reason': 'stop'}]}
            return web.Response(text=f'data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n',
                                content_type='text/event-stream')
        return web.json_response({
            'id': 'chatcmpl-synthetic', 'object': 'chat.completion', 'created': 1,
            'model': data['model'], 'choices': [{'index': 0, 'finish_reason': 'stop',
                'message': {'role': 'assistant', 'content': 'synthetic inventory only'}}],
            'usage': {'prompt_tokens': 1, 'completion_tokens': 1, 'total_tokens': 2},
        })

    app = web.Application()
    app.router.add_post('/v1/chat/completions', completion)
    provider = web.AppRunner(app)
    await provider.setup()
    try:
        upstream = web.TCPSite(provider, '127.0.0.1', 0)
        await upstream.start()
        port = provider.addresses[0][1]
        baseline = REPO / 'integrations/hermes/aethos-atlas-profile/config.yaml'
        file = baseline if args.baseline else HERE / 'config.yaml'
        config = yaml.load(file)
        os.environ.update(AETHOS_HERMES_MODEL='gpt-4o-mini',
                          AETHOS_HERMES_MODEL_BASE_URL=f'http://127.0.0.1:{port}/v1',
                          AETHOS_HERMES_MODEL_KEY='synthetic-local-only',
                          AETHOS_INTERNAL_API_URL='http://127.0.0.1:1',
                          AETHOS_HERMES_TOOL_TOKEN='synthetic-unused')
        if args.baseline:
            config['model'] = dict(provider='custom', default='gpt-4o-mini',
                                   base_url=os.environ['AETHOS_HERMES_MODEL_BASE_URL'],
                                   api_key=os.environ['AETHOS_HERMES_MODEL_KEY'])
        mcp = config['mcp_servers']['aethos']
        if args.baseline:
            mcp['command'] = '/opt/aethos-hermes-runtime/venv/bin/python'
            mcp['args'] = ['-B', str(BRIDGE)]
        from tools.mcp.schema import mcp_prefixed_tool_name

        expected = {mcp_prefixed_tool_name('aethos', n) for n in mcp['tools']['include']}
        if args.unfiltered:
            del mcp['tools']['include']
        if args.baseline or args.unfiltered:
            yaml.dump(config, home / 'config.yaml')
        else:
            shutil.copyfile(file, home / 'config.yaml')
        if not args.baseline:
            for name in config['skills']['auto_load']:
                shutil.copytree(baseline.parent / 'skills' / name, home / 'skills' / name)

        from gateway.config import PlatformConfig
        from gateway.platforms.api_server import APIServerAdapter
        from hermes_cli.mcp_startup import _discover_mcp_tools_without_interactive_oauth
        from tools.mcp.manager import shutdown_all_managers

        await asyncio.to_thread(_discover_mcp_tools_without_interactive_oauth)
        key = secrets.token_hex(32)
        adapter = APIServerAdapter(PlatformConfig(enabled=True, extra={
            'host': '127.0.0.1', 'port': 0, 'key': key,
        }))
        # Port zero is bound by aiohttp; avoid probing or reusing any live port.
        api_port = None
        try:
            if not await adapter.connect():
                raise SystemExit('synthetic API adapter failed to start')
            api_port = adapter._runner.addresses[0][1]
            async with ClientSession(timeout=ClientTimeout(total=60), trust_env=False) as client:
                url = f'http://127.0.0.1:{api_port}/v1/responses'
                async with client.post(url, headers={'Authorization': f'Bearer {key}'},
                                       json={'input': 'Synthetic inventory probe.', 'store': False}) as resp:
                    result = await resp.json()
                    if resp.status != 200 or result.get('status') != 'completed':
                        raise SystemExit(f'synthetic Responses turn failed: HTTP {resp.status}; '
                                         f'status={result.get("status")}; provider_calls={len(seen)}')
                async with client.get(f'{url}/{result["id"]}',
                                      headers={'Authorization': f'Bearer {key}'}) as resp:
                    if resp.status != 404:
                        raise SystemExit(f'expected unstored response to return HTTP 404, got {resp.status}')
        finally:
            if api_port is not None:
                await adapter.disconnect()
            await asyncio.to_thread(shutdown_all_managers)
    finally:
        await provider.cleanup()

    if not seen:
        raise SystemExit('no provider calls captured')
    for index, advertised in enumerate(seen):
        names = set(advertised)
        # Hermes can make a final tool-free call after the primary turn, but
        # the first egress must advertise the complete allowlist.
        if (index == 0 and names != expected) or names - expected or len(names) != len(advertised):
            raise SystemExit(f'inventory mismatch: missing={sorted(expected - names)} '
                             f'extra={sorted(names - expected)} duplicates={len(advertised) - len(names)}')
    print(f'PASS: inventory sizes by provider call: {[len(n) for n in seen]}; '
          'no extras; unstored response retrieval HTTP 404')
    print('\n'.join(sorted(expected)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', action='store_true', help='negative control: old profile policy')
    parser.add_argument('--unfiltered', action='store_true', help='negative control: remove tool-name filter')
    args = parser.parse_args()
    if subprocess.check_output(['git', '-C', str(SOURCE), 'rev-parse', 'HEAD'], text=True).strip() != PIN:
        raise SystemExit('unexpected Hermes checkout; refusing to probe')
    if subprocess.check_output(['git', '-C', str(SOURCE), 'status', '--porcelain', '--untracked-files=no'], text=True):
        raise SystemExit('modified Hermes sources; refusing to probe')
    root = tempfile.mkdtemp(prefix='aethos-inventory-', dir=os.environ.get('HERMES_KANBAN_WORKSPACE'))
    # Register before importing Hermes: its process-exit handlers must close
    # SQLite/background workers before the scratch tree is removed.
    atexit.register(shutil.rmtree, root, ignore_errors=True)
    os.environ.clear()
    os.environ.update(HOME=root, HERMES_HOME=root, PATH='/usr/bin:/bin', TMPDIR=root,
                      HERMES_DISABLE_LAZY_INSTALLS='1', HERMES_ENABLE_PROJECT_PLUGINS='0',
                      HERMES_SKIP_UPDATE_CHECK='1')
    os.chdir(root)
    sys.path.insert(0, str(SOURCE))
    site.addsitedir(str(PY314 / 'site-packages'))
    asyncio.run(probe(Path(root), args))


if __name__ == '__main__':
    main()
