"""What happens when the speech service is at its limit: the other model, a short wait, the ready part; never an endless wait."""
import importlib
import json

import httpx
import pytest

from src import speech, transcribe as tr, translate

A, F = speech.MODELS['accurate'], speech.MODELS['fast']


@pytest.fixture
def service(monkeypatch, tmp_path):
    """`answers[model]`: list of (status, retry-after); an empty list means 200."""
    chunk = tmp_path / 'c.mp3'
    chunk.write_bytes(b'x')
    clock = {'now': 1000.0, 'slept': 0.0}
    monkeypatch.setattr(speech, '_blocked', {})
    monkeypatch.setattr(speech.time, 'monotonic', lambda: clock['now'])

    def sleep(s):
        clock['now'] += s
        clock['slept'] += s
    monkeypatch.setattr(speech.time, 'sleep', sleep)
    for name in ('CLOUDFLARE_API_TOKEN', 'CLOUDFLARE_ACCOUNT_ID'):
        monkeypatch.delenv(name, raising=False)
    answers, asked = {}, []

    def handle(request):
        cloud = 'cloudflare' in request.url.host
        body = request.read()
        model = speech.CLOUDFLARE if cloud else F if F.encode() in body else A
        asked.append(model)
        status, after = answers[model].pop(0) if answers.get(model) else (200, None)
        if status != 200:
            return httpx.Response(status, headers={'retry-after': str(after)} if after else {}, text='limit')
        seg = [{'start': 0, 'end': 1, 'text': 'hello', 'avg_logprob': -0.1, 'no_speech_prob': 0, 'words': [{'word': 'hello', 'start': 0, 'end': 1}]}]
        if cloud:
            return httpx.Response(200, json={'result': {'text': 'hello', 'segments': seg, 'transcription_info': {'language': 'en'}}})
        return httpx.Response(200, json={'text': 'hello', 'segments': seg, 'language': 'english'})
    client = httpx.Client(transport=httpx.MockTransport(handle))

    def ask(**kw):
        return speech.recognise(client, str(chunk), model=A, language=None, prompt=None, **kw)
    return answers, asked, clock, ask


def test_the_other_model_at_once(service):
    answers, asked, clock, ask = service
    answers[A] = [(429, 900)]
    assert ask()['model'] == F and clock['slept'] == 0
    assert ask()['model'] == F and asked == [A, F, F]          # the limited one is not asked again
    clock['now'] += 901
    assert ask()['model'] == A


def test_short_wait_for_the_chosen_model(service):
    answers, asked, clock, ask = service
    answers[A] = [(429, 4)]
    assert ask()['model'] == A and clock['slept'] == 4 and asked == [A, A]


def test_both_at_the_limit(service, monkeypatch):
    answers, asked, clock, ask = service
    answers[A], answers[F] = [(429, 1200)], [(429, 700)]
    with pytest.raises(speech.ServiceLimit, match='try again in 12 min'):
        ask()
    assert clock['slept'] == 0
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN', 't')
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', 'a')
    res = ask()
    assert res['model'] == speech.CLOUDFLARE and res['segments'][0]['text'] == 'hello' and res['words'][0]['word'] == 'hello'
    answers[speech.CLOUDFLARE] = [(400, None)]                  # a broken spare way: the limit is named, not its error
    with pytest.raises(speech.ServiceLimit):
        ask()


def test_the_order(service, monkeypatch):
    answers, asked, clock, ask = service
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN', 't')
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', 'a')
    assert speech.order(A) == [A, speech.CLOUDFLARE, F] and speech.order(F) == [F, speech.CLOUDFLARE, A]
    answers[A], answers[speech.CLOUDFLARE] = [(429, 900)], [(429, None)]
    assert ask()['model'] == F and asked == [A, speech.CLOUDFLARE, F] and clock['slept'] == 0


def test_translation_goes_on_with_six_models(monkeypatch):
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN', 't')
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', 'a')
    module = importlib.reload(translate)
    asked = []

    def handle(request):
        body = json.loads(request.read())
        asked.append((request.url.host, body['model'], request.headers.get('authorization')))
        if len(asked) < 6:
            return httpx.Response(400 if len(asked) == 4 else 429, headers={'retry-after': '900'}, text='limit')
        return httpx.Response(200, json={'choices': [{'message': {'content': 'done'}}]})
    try:
        assert len(module.MODELS) == 6
        assert module._chat(httpx.Client(transport=httpx.MockTransport(handle)), 'x') == 'done'
        assert [h for h, _, _ in asked] == ['api.groq.com'] * 3 + ['api.cloudflare.com'] * 3
        assert asked[3][1:] == ('@cf/qwen/qwen3.8-27b', 'Bearer t') and 'Bearer t' not in [a for _, _, a in asked[:3]]
    finally:
        monkeypatch.undo()
        importlib.reload(translate)


def test_errors(service):
    answers, asked, clock, ask = service
    answers[A], answers[F] = [(503, None)] * 9, [(503, None)] * 9
    with pytest.raises(speech.TranscriptionError):
        ask()
    assert clock['slept'] <= speech.MAX_WAIT
    speech._blocked.clear()
    answers[A] = [(401, None)]
    with pytest.raises(speech.TranscriptionError, match='authorisation'):
        ask()


def test_cross_check_uses_only_its_model(service):
    answers, asked, clock, ask = service
    answers[A] = [(429, 900)]
    with pytest.raises(speech.ServiceLimit):
        ask(only=True)
    assert asked == [A]


@pytest.mark.parametrize('fails_at', [0, 2])
def test_the_ready_part_is_returned(monkeypatch, fails_at):
    calls = []

    def chunk(client, path, **kw):
        if len(calls) == fails_at:
            raise speech.ServiceLimit('at its usage limit')
        calls.append(path)
        return {'language': 'english', 'text': 'Some words here.', 'model': A, 'segments': [
            {'start': 0, 'end': 590, 'text': 'Some words here. ' * 100, 'avg_logprob': -0.1}]}
    monkeypatch.setattr(tr, 'probe_duration', lambda path: 3000.0)
    monkeypatch.setattr(tr, 'make_chunks', lambda *a: [(f'c{i}', i * 600.0) for i in range(5)])
    monkeypatch.setattr(tr, 'transcribe_chunk', chunk)
    monkeypatch.setattr(tr, '_sound_seconds', lambda *a: 0.0)
    if fails_at == 0:
        with pytest.raises(speech.ServiceLimit):
            tr.transcribe('x', '/tmp')
        return
    res = tr.transcribe('x', '/tmp')
    assert (res['minutes'], res['truncated'], len(res['segments'])) == (20, True, 2) and 'limit' in res['stopped']
