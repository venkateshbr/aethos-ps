"""Actual CLI exits with synthetic listener loops and queue work; no sockets."""
import asyncio
import atexit
import signal
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from fastapi import FastAPI

from app import green530, main
from app.workers import procrastinate_app


@pytest.mark.parametrize(('mode', 'code', 'markers'), [
    ('clean', 0, ()),
    ('intentional-cancel', 75, ('STOPPED_BEFORE_READY',)),
    ('unrequested-cancel', 1, ('trigger=SIGTERM', 'primary_type=CancelledError', 'source=broker')),
    ('signal-web', 1, ('trigger=SIGTERM', 'failure_phase=listener loops', 'source=web')),
    ('signal-broker', 1, ('trigger=SIGTERM', 'failure_phase=listener loops', 'source=broker')),
    ('first-web', 1, ('trigger=web listener exit', 'failure_phase=serving', 'source=web',
                     'secondary=listener loops/broker/LookupError')),
    ('first-broker', 1, ('trigger=broker listener exit', 'failure_phase=serving', 'source=broker',
                        'secondary=listener loops/web/LookupError')),
    ('web-then-block', 70, ('boundary=listener loops', 'trigger=SIGTERM', 'source=web',
                           'primary_type=ValueError', 'failure_phase=listener loops')),
    ('rollback-settle', 1, ('trigger=queue open failure', 'primary_type=ValueError')),
    ('rollback-error', 1, ('trigger=queue open failure', 'primary_type=ValueError',
                           'secondary=queue rollback/-/LookupError')),
    ('rollback-block', 70, ('boundary=queue rollback', 'primary_type=ValueError')),
])
def test_cli_exit_ledger(mode: str, code: int, markers: tuple[str, ...]) -> None:
    result = subprocess.run(
        [sys.executable, '-m', 'tests.unit.test_green530_exit_ledger', mode],
        capture_output=True, text=True, timeout=16, check=False,
    )
    assert result.returncode == code, result.stdout + result.stderr
    for marker in markers:
        assert marker in result.stderr, result.stderr
    assert 'private-fixture-detail' not in result.stderr
    assert ('atexit entered' in result.stdout) is (code != 70)
    assert result.stdout.count('queue close entered') == (0 if mode == 'web-then-block' else 1)
    assert 'rollback interrupted' not in result.stdout


def _child(mode: str) -> None:
    atexit.register(lambda: print('atexit entered', flush=True))
    web = FastAPI(lifespan=main.lifespan)
    listening: set[str] = set()

    async def open_queue() -> None:
        if mode.startswith('rollback'):
            raise ValueError('private-fixture-detail')

    async def close_queue() -> None:
        print('queue close entered', flush=True)
        if mode.startswith('rollback'):
            signal.raise_signal(signal.SIGTERM)
            try:
                if mode == 'rollback-block':
                    await asyncio.Future()
                await asyncio.sleep(0.02)
            except asyncio.CancelledError:
                print('rollback interrupted', flush=True)
                raise
            if mode == 'rollback-error':
                raise LookupError('private-fixture-detail')

    def server(app: FastAPI, ready: asyncio.Event, *_: object) -> Mock:
        instance = Mock(started=False, should_exit=False)
        name = 'web' if app is web else 'broker'

        async def listen(sockets: object) -> None:
            if mode == 'intentional-cancel':
                if name == 'web':
                    signal.raise_signal(signal.SIGTERM)
                await asyncio.Future()
            instance.started = True
            while not ready.is_set():
                await asyncio.sleep(0.001)
            listening.add(name)
            while len(listening) != 2:
                await asyncio.sleep(0.001)
            if mode == f'first-{name}':
                raise ValueError('private-fixture-detail')
            if name == 'web' and not mode.startswith('first-'):
                signal.raise_signal(signal.SIGTERM)
            while not instance.should_exit:
                await asyncio.sleep(0.001)
            assert not ready.is_set()
            if mode == f'signal-{name}' or (mode == 'web-then-block' and name == 'web'):
                raise ValueError('private-fixture-detail')
            if mode.startswith('first-'):
                raise LookupError('private-fixture-detail')
            if mode == 'unrequested-cancel' and name == 'broker':
                raise asyncio.CancelledError('private-fixture-detail')
            if mode == 'web-then-block':
                await asyncio.Future()

        instance.serve = listen
        return instance

    queue = SimpleNamespace(open_async=open_queue, close_async=close_queue)
    sys.argv = [sys.argv[0], '--broker-ip', '10.1.2.3']
    with (patch.multiple(
        green530, create_web_app=lambda: web, create_broker_app=FastAPI,
        _bind=lambda *_: Mock(), _server=server, broker_tls_context=Mock(),
        STARTUP_SECONDS=0.5, DRAIN_SECONDS=0.04, FINALIZER_SECONDS=0.04,
        TEARDOWN_SECONDS=0.35, WORKER_STOP_SECONDS=0.2, EXIT_SECONDS=0.25,
    ), patch.object(green530.settings, 'aethos_hermes_tool_token', 'synthetic'),
          patch.object(main.settings, 'database_url', 'postgresql://fixture.invalid'),
          patch.object(procrastinate_app, 'app', queue)):
        green530.main()


if __name__ == '__main__':
    _child(sys.argv[1])
