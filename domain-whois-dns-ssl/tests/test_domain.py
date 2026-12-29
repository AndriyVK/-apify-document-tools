"""Answers of the registries as they came in December 2026 (without the data of people) and the way they are asked."""
import asyncio
import json
import os

import httpx
import pytest

import src.domain as domain
from src.domain import DomainError, Rdap, _date, parse_whois, something_found, whois_server

ZONES = json.load(open(os.path.join(os.path.dirname(__file__), 'whois.json'), encoding='utf-8'))


@pytest.mark.parametrize('zone', sorted(set(ZONES) - {'ac', 'by'}))
def test_a_taken_name_is_taken(zone):
    z = ZONES[zone]
    assert parse_whois(z['taken'], z['domain'])['registered'] is True


@pytest.mark.parametrize('zone', sorted(ZONES))
def test_a_free_name_is_never_called_taken(zone):
    z = ZONES[zone]
    got = parse_whois(z['free'], z['fake'])['registered']
    assert got is (None if zone in ('hk', 'lu') else False)         # a code without words; a limit of requests


def test_fields_of_registries_with_their_own_forms():
    def get(zone, *keys):
        res = parse_whois(ZONES[zone]['taken'], ZONES[zone]['domain'])
        return tuple(res[k] for k in keys)
    dates = 'createdDate', 'updatedDate', 'expiresDate'
    assert get('at', *dates) == ('1996-01-02', '2023-08-01', None)
    assert get('tr', 'registrar', *dates) == ('ODTÜ GELİŞTİRME VAKFI BİLGİ TEKNOLOJİLERİ SAN. VE TİC. A.Ş.', '1996-10-31', None, '2029-10-30')
    assert get('ee', 'registrar', *dates) == ('Zone Media OÜ', '2010-07-04', '2023-11-15', '2033-11-13')
    assert get('eu', 'registrar') == ('ClearMedia NV',) and len(get('eu', 'nameservers')[0]) == 10
    assert get('it', 'registrar', *dates) == ('Tuonome Registrar S.r.l.', '1996-01-29', '2026-08-21', '2027-08-05')
    assert get('jp', *dates) == ('2019-09-27', '2026-10-01', '2027-09-30')
    assert get('kr', *dates) == ('2007-02-28', '2018-02-28', '2027-02-28')
    assert get('lv', 'updatedDate', 'status') == (None, ['active'])      # the time of the database is not a change of the domain
    assert get('ro', 'createdDate') == (None,)                           # 'Before 2001'
    assert get('mx', 'status') == ([],)                                  # the state of an address


@pytest.mark.parametrize('text', [
    '', '\n', 'Your connection limit exceeded. Please slow down and try again later.\n', '%% ERROR: Number of allowed queries exceeded.\n',
    'WHOIS LIMIT EXCEEDED - SEE WWW.PIR.ORG/WHOIS FOR DETAILS\n', 'Requests of this client are not permitted. Please use https://www.nic.ch/whois/\n',
    '% More information is available at https://www.denic.de\n', 'object is unavailable for registration\n', 'Domain: example.lu\n'])
def test_no_answer_is_neither_taken_nor_free(text):
    assert parse_whois(text, 'example.lu') == {'registered': None}


def test_the_text_of_a_registry_does_not_make_a_taken_name_free():
    text = '% More information is available at https://x.example. Objects that are not found there do not exist.\nDomain: example.de\nStatus: connect\n'
    assert parse_whois(text, 'example.de')['registered'] is True


def test_dates():
    assert [_date(x) for x in ('2027-09-30T21:00:00Z', '2010-04-26T07:50:40.0Z', '20230801 14:51:59', '1996-Oct-31.', '2007. 02. 28.',
                               'Fri Dec 2 1994', 'February 17 1995', '03-01-1990', '10.03.2008 12:30:17', '22-May-1985', '2026/10/01 01:05:57 (JST)')] == [
        '2027-09-30', '2010-04-26', '2023-08-01', '1996-10-31', '2007-02-28', '1994-12-02', '1995-02-17', '1990-01-03', '2008-03-10', '1985-05-22',
        '2026-10-01']
    assert _date('Before 2001') is _date('Not Disclosed - Visit www.internet.ee') is _date('') is None


def test_an_empty_field_of_iana_is_no_server():
    assert whois_server('domain: GR\n\nwhois:        \n\nstatus:       ACTIVE\n') is None
    assert whois_server('whois:        whois.nic.io\n\nstatus:       ACTIVE\n') == 'whois.nic.io'


def ask(monkeypatch, name, answers, whois=None):
    asked, slept = [], []

    def handler(request):
        if 'data.iana.org' in str(request.url):
            return httpx.Response(200, json={'services': [[['com'], ['https://rdap.example/v1/']]]})
        asked.append(str(request.url))
        return answers[min(len(asked), len(answers)) - 1]

    async def sleep(seconds):
        slept.append(seconds)

    def query(server, text, timeout=15):
        asked.append((server, text))
        return whois[server].pop(0) if isinstance(whois[server], list) else whois[server]
    monkeypatch.setattr(domain.asyncio, 'sleep', sleep)
    monkeypatch.setattr(domain, 'whois_query', query)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await Rdap(client).lookup(name)
    try:
        return asyncio.run(go()), asked, slept
    except DomainError as e:
        return e, asked, slept


def test_a_busy_registry_is_asked_again(monkeypatch):
    busy, free = httpx.Response(429, headers={'Retry-After': '3'}), httpx.Response(404)
    res, asked, slept = ask(monkeypatch, 'a.com', [busy, free])
    assert res == {'registered': False, 'source': 'rdap'} and len(asked) == 2 and slept == [3]


def test_zones_outside_the_list_of_iana(monkeypatch):
    res, asked, _ = ask(monkeypatch, 'github.io', [httpx.Response(200, json={'events': []})])
    assert res['registered'] is True and asked == ['https://rdap.identitydigital.services/rdap/domain/github.io']


def test_a_limit_of_whois_is_told(monkeypatch):
    whois = {'whois.iana.org': 'whois: whois.nic.xx\n', 'whois.nic.xx': ['%% Maximum query rate reached\n', 'Domain: a.xx\nStatus: free\n']}
    res, asked, slept = ask(monkeypatch, 'a.xx', [], whois)
    assert res == {'source': 'whois', 'registered': False} and slept == [5]
    whois['whois.nic.xx'] = '%% Maximum query rate reached\n'
    res, *_ = ask(monkeypatch, 'a.xx', [], whois)
    assert isinstance(res, DomainError) and 'Maximum query rate reached' in str(res)


def test_nothing_found_is_not_charged():
    unknown = {'registered': None}
    assert not something_found({'registration': unknown}) and not something_found({'registration': unknown, 'ssl': {'reachable': False}})
    assert something_found({'registration': {'registered': False}}) and something_found({'registration': unknown, 'dns': {}})
