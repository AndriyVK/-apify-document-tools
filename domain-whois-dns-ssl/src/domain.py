"""Domain registration (RDAP, WHOIS fallback), DNS records (DNS over HTTPS) and TLS certificate checks."""
from __future__ import annotations

import asyncio
import datetime as dt
import re
import socket
import ssl

import httpx
import tldextract
from cryptography import x509
from cryptography.x509.oid import ExtensionOID, NameOID

RDAP_BOOTSTRAP = 'https://data.iana.org/rdap/dns.json'
DOH = 'https://cloudflare-dns.com/dns-query'
DNS_TYPES = ('A', 'AAAA', 'MX', 'NS', 'TXT', 'CNAME', 'CAA', 'SOA')
# registries that answer by RDAP but are not in the list of IANA: a taken name gives 200, a free one 404 (checked in December 2026)
IDENTITY = 'https://rdap.identitydigital.services/rdap'
EXTRA_RDAP = {'io': IDENTITY, 'ac': IDENTITY, 'sh': IDENTITY, 'me': IDENTITY, 'ch': 'https://rdap.nic.ch', 'li': 'https://rdap.nic.li',
              'de': 'https://rdap.denic.de', 'us': 'https://rdap.nic.us', 'kz': 'https://rdap.nic.kz'}
EXTRA_WHOIS = {'za': 'whois.registry.net.za'}       # IANA names no server for them
WHOIS_QUERY = {'jp': '{}/e'}                        # in English
PER_SERVER = 3      # requests to one registry at a time

_PSL = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)  # bundled Public Suffix List snapshot, no network


class DomainError(Exception):
    pass


def registrable(domain: str) -> str:
    """expired.badssl.com -> badssl.com, www.bbc.co.uk -> bbc.co.uk: registries know only the registered name."""
    return _PSL(domain).top_domain_under_public_suffix or domain


def normalize(raw: str) -> str:
    d = raw.strip().lower()
    d = re.sub(r'^[a-z][a-z0-9+.-]*://', '', d).split('/')[0].split('?')[0].split(':')[0].strip('.')
    if d.startswith('www.'):
        d = d[4:]
    try:
        d = d.encode('idna').decode('ascii')
    except UnicodeError as e:
        raise DomainError(f'"{raw}" is not a valid domain') from e
    if not re.fullmatch(r'(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}', d):
        raise DomainError(f'"{raw}" is not a valid domain')
    return d


class Rdap:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client
        self.servers: dict[str, str] | None = None
        self.whois_servers: dict[str, str | None] = {}
        self.turns: dict[str, asyncio.Semaphore] = {}
        self.start = asyncio.Lock()

    def _turn(self, server: str) -> asyncio.Semaphore:
        host = re.sub(r'^https?://', '', server).split('/')[0]
        return self.turns.setdefault(host, asyncio.Semaphore(PER_SERVER))

    async def _bootstrap(self) -> dict[str, str]:
        async with self.start:
            if self.servers is None:
                r = await self.client.get(RDAP_BOOTSTRAP)
                r.raise_for_status()
                self.servers = {**EXTRA_RDAP, **{tld: urls[0] for tlds, urls in r.json()['services'] for tld in tlds}}
        return self.servers

    async def _ask(self, server: str, domain: str) -> httpx.Response:
        """A registry that is asked too often says when to come back."""
        for attempt in range(3):
            async with self._turn(server):
                r = await self.client.get(server.rstrip('/') + '/domain/' + domain,
                                          headers={'Accept': 'application/rdap+json'}, follow_redirects=True)
                if r.status_code != 429 or attempt == 2:
                    break
                after = r.headers.get('retry-after', '')
                await asyncio.sleep(min(int(after) if after.isdigit() else 2 * (attempt + 1), 10))
        return r

    async def lookup(self, domain: str) -> dict:
        """Registration data; falls back to WHOIS for TLDs without RDAP. `registered` is None when the registry did not tell."""
        tld = domain.rsplit('.', 1)[-1]
        server = (await self._bootstrap()).get(tld)
        if server:
            try:
                r = await self._ask(server, domain)
                if r.status_code == 404:
                    return {'registered': False, 'source': 'rdap'}
                if r.status_code < 400:
                    return {'registered': True, 'source': 'rdap', **parse_rdap(r.json())}
            except (httpx.HTTPError, ValueError):
                pass
        return await self.whois(domain)

    async def whois(self, domain: str) -> dict:
        tld = domain.rsplit('.', 1)[-1]
        async with self._turn('whois.iana.org'):
            if tld not in self.whois_servers:
                text = await asyncio.to_thread(whois_query, 'whois.iana.org', tld)
                self.whois_servers[tld] = whois_server(text) or EXTRA_WHOIS.get(tld)
        server = self.whois_servers[tld]
        if not server:
            raise DomainError(f'no RDAP or WHOIS service is known for .{tld}')
        for attempt in range(2):
            async with self._turn(server):
                text = await asyncio.to_thread(whois_query, server, WHOIS_QUERY.get(tld, '{}').format(domain))
                res = parse_whois(text, domain)
                if res['registered'] is not None or attempt or text.strip() and not LIMIT.search(text):
                    break
                await asyncio.sleep(5)      # asked too often
        if res['registered'] is None:
            said = next((ln.strip(' %#*') for ln in text.splitlines() if LIMIT.search(ln)), '') or ' '.join(text.split())[-150:]
            raise DomainError(f'WHOIS server {server} did not tell whether the domain is registered: {said[:200] or "empty answer"}')
        return {'source': 'whois', **res}


def whois_server(text: str) -> str | None:
    """The server named in an answer of IANA; the field may be empty."""
    m = re.search(r'^(?:refer|whois):[ \t]*(\S+)', text, re.M)
    return m.group(1) if m else None


def _connect(host: str, port: int, timeout: float) -> socket.socket:
    """IPv4 addresses first: Apify has no IPv6 route, and some servers list IPv6 first."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as e:
        raise OSError(f'cannot resolve {host}') from e
    infos.sort(key=lambda i: i[0] != socket.AF_INET)
    last = None     # the reason of the first address: a missing IPv6 route explains nothing
    for family, stype, proto, _, addr in infos:
        sock = socket.socket(family, stype, proto)
        sock.settimeout(timeout)
        try:
            sock.connect(addr)
            return sock
        except OSError as e:
            sock.close()
            last = last or e
    raise last or OSError(f'no address for {host}')


def whois_query(server: str, query: str, timeout: float = 15) -> str:
    for attempt in range(2):
        try:
            with _connect(server, 43, timeout) as s:
                s.sendall(query.encode() + b'\r\n')
                chunks = []
                while chunk := s.recv(65536):
                    chunks.append(chunk)
                    if sum(map(len, chunks)) > 1 << 20:
                        break
            return b''.join(chunks).decode('utf-8', 'replace')
        except OSError as e:
            if attempt:
                raise DomainError(f'WHOIS server {server} did not answer: {e}') from e
    return ''



_FORMATS = ('%Y-%m-%dT%H:%M:%SZ', '%Y-%m-%d', '%d-%b-%Y', '%Y-%b-%d', '%Y.%m.%d', '%d.%m.%Y', '%Y/%m/%d', '%d-%m-%Y', '%d/%m/%Y', '%Y%m%d',
            '%a %b %d %Y', '%B %d %Y', '%b %d %Y', '%d %B %Y', '%d %b %Y')


def _date(s: str | None) -> str | None:
    """A date as registries write it -> 2027-02-28; None when it is no date ('Before 2001', 'not disclosed')."""
    if not s:
        return None
    s = re.sub(r'\s+', ' ', re.sub(r'(?<=\d)\. (?=\d)', '.', s.strip())).rstrip('. ')
    if m := re.match(r'\d{4}-\d{2}-\d{2}', s):
        s = m.group(0)
    s = re.sub(r'[ T]\d{1,2}:\d{2}.*$', '', s)      # the time
    for fmt in _FORMATS:
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _days_left(date: str | None) -> int | None:
    try:
        return (dt.date.fromisoformat(date) - dt.date.today()).days if date else None
    except ValueError:
        return None


def parse_rdap(d: dict) -> dict:
    events = {e.get('eventAction'): e.get('eventDate') for e in d.get('events', [])}
    registrar, abuse = None, None
    org = country = None
    for ent in d.get('entities', []):
        roles = ent.get('roles', [])
        vcard = {f[0]: f[3] for f in (ent.get('vcardArray') or [None, []])[1] if len(f) > 3}
        if 'registrar' in roles:
            registrar = vcard.get('fn') or ent.get('handle')
            for sub in ent.get('entities', []):
                if 'abuse' in sub.get('roles', []):
                    sv = {f[0]: f[3] for f in (sub.get('vcardArray') or [None, []])[1] if len(f) > 3}
                    abuse = sv.get('email')
        if 'registrant' in roles:
            org = vcard.get('org') or vcard.get('fn')
            adr = vcard.get('adr')
            if isinstance(adr, list) and adr:
                country = adr[-1] or None
    expires = _date(events.get('expiration'))
    return {
        'registrar': registrar, 'registrarAbuseEmail': abuse,
        'createdDate': _date(events.get('registration')), 'updatedDate': _date(events.get('last changed')),
        'expiresDate': expires, 'daysUntilExpiry': _days_left(expires),
        'status': d.get('status', []),
        'nameservers': sorted(n.get('ldhName', '').lower() for n in d.get('nameservers', []) if n.get('ldhName')),
        'dnssec': (d.get('secureDNS') or {}).get('delegationSigned'),
        'registrantOrganization': org if org and 'redacted' not in str(org).lower() else None,
        'registrantCountry': country if isinstance(country, str) and len(country) <= 40 else None,
    }


KEYS = {
    'domain': {'domain', 'domain name', 'domainname', 'ドメイン名'},
    'registrar': {'registrar', 'registrar name', 'registrar-name', 'sponsoring registrar', 'authorized agency'},
    'createdDate': {'creation date', 'created', 'created on', 'registered', 'registered on', 'registered date', 'registration date',
                    'registration time', 'record created', 'domain created', 'domain record activated', 'domain name commencement date', 'assigned',
                    'domain_dateregistered', '登録年月日'},
    'updatedDate': {'updated date', 'changed', 'last updated', 'last updated on', 'last updated date', 'last update', 'modified',
                    'last modified', 'updated', 'modification date', 'domain record last updated', '最終更新'},
    'expiresDate': {'registry expiry date', 'registrar registration expiration date', 'expiration date', 'expiration time', 'expiry date',
                    'expire date', 'expires', 'expires on', 'expire', 'paid-till', 'valid until', 'validity', 'domain expires', '有効期限'},
    'status': {'domain status', 'status', 'state', 'registration status', 'domain state', 'domaintype', '状態'},
    'nameservers': {'name server', 'name servers', 'nserver', 'nservers', 'nameserver', 'nameservers', 'dns', 'hostname', 'host name',
                    'domain servers', 'domain nameservers', 'name server information', 'name servers information', 'ネームサーバ'},
}
FREE_STATUS = re.compile(r'(?:free|available|not registered|no object found)\b', re.I)
TAKEN_STATUS = re.compile(r'(?:connect|ok|active|registered|not available|busy|delegated|client\w+|server\w+)\b', re.I)
FREE = re.compile(r'\bno match|\bnot found\b|\bno data (?:was )?found|\bno entries found|\bno matching record|\bnothing found|object[ _]not[ _]found|'
                  r'\b(?:does|do) not exist|\bno object found|\b(?:is|been) not registered|\bnot been registered|'
                  r'\bis (?:available|free) for (?:registration|purchase)|\bis free\b|\bno information was found|^\s*available\s*$', re.I)
LIMIT = re.compile(r'(?:limit|quota|rate|quer(?:y|ies)|requests?)\b.{0,40}\b(?:exceed|reached|not permitted|denied)|limit exceeded|too many|'
                   r'try again later|blacklisted|access denied|not permitted', re.I)
_HOST = re.compile(r'(?:[a-z0-9_](?:[a-z0-9_-]*[a-z0-9])?\.)+[a-z][a-z0-9-]+\.?', re.I)


def _whois_lines(text: str):
    """(key, value) of every line: 'Key: value', 'Key......: value', '[Key] value', '** Key:'; a line without a key has None."""
    for line in text.replace('\r', '').split('\n'):
        if re.match(r'\s*(?:[%#]|>>>)', line):
            continue
        if m := re.match(r'\s*(?:[a-z]\.\s+)?\[([^\]]+)\]\s*(.*)$', line):
            yield m.group(1).strip().lower(), m.group(2).strip()
        elif m := re.match(r'[\s*]*([^:]{2,45}?)[.\s]*:(?!//)\s*(.*)$', line):
            yield re.sub(r'\s+', ' ', m.group(1)).lower(), m.group(2).strip()
        else:
            yield None, line.strip()


def parse_whois(text: str, domain: str = '') -> dict:
    """What a registry says in its own words. Taken only with a fact (a date, a registrar, name servers, a status), free only when it is
    said clearly; anything else, as a limit of requests, leaves `registered` None."""
    lines = list(_whois_lines(text))
    found: dict = {k: None for k in ('registrar', 'createdDate', 'updatedDate', 'expiresDate')}
    names, status, servers = set(), [], set()
    section = head = None
    for n, (key, value) in enumerate(lines):
        if key is None and not value:
            section = None
            continue
        field = next((f for f, keys in KEYS.items() if (key or value.lower()) in keys), None)
        if key is None and field is None or key and not field and section == 'nameservers' and _HOST.fullmatch(value.split(' ')[0] if value else ''):
            if section == 'nameservers' and (m := _HOST.match(value)):
                servers.add(m.group(0).lower().rstrip('.'))
            continue
        if key and not value:
            head = key
        if field == 'updatedDate' and head == 'whois' or key == 'state' and not TAKEN_STATUS.match(value) and not FREE_STATUS.match(value):
            continue        # the time of the database; the state of an address
        if field and not value or key is None:
            section = field
            if field == 'registrar' and not found['registrar']:     # its name stands on the lines below
                below = []
                for k, v in lines[n + 1:n + 12]:
                    if not v and not k or k in KEYS['nameservers']:
                        break
                    below.append((k, v))
                known = dict(reversed([(k, v) for k, v in below if k and v]))
                found['registrar'] = next((known[k] for k in ('organization name', 'organization', 'organisation', 'name') if known.get(k)),
                                          next((v for k, v in below if k is None and v), None))
            continue
        if section == 'nameservers' and field is None and _HOST.fullmatch(key or ''):
            servers.add(key.lower())
        if field == 'domain':
            names.add(value.split()[0].lower().rstrip('.') if value else '')
        elif field == 'registrar':
            found['registrar'] = found['registrar'] or value[:200]
        elif field == 'status':
            status.append(re.sub(r'\s*(?:\(?https?://\S+|\(.*| - .*)$', '', value).strip()[:60])
        elif field == 'nameservers':
            host = value.split()[0].rstrip('.,').lower()
            if _HOST.fullmatch(host) and host != domain:
                servers.add(host)
        elif field and not found[field]:
            found[field] = _date(value)
    if not found['expiresDate'] and (m := re.search(r'\bConnected \((\d{4}/\d\d/\d\d)\)', text)):      # .co.jp
        found['expiresDate'] = _date(m.group(1))
    status = [x for x in dict.fromkeys(status) if x][:10]
    if any(FREE_STATUS.match(x) for x in status):
        return {'registered': False}
    if not (any(found.get(k) for k in ('registrar', 'createdDate', 'expiresDate')) or servers
            or (not domain or domain in names) and names and any(TAKEN_STATUS.match(x) for x in status)):
        if any(FREE.search(ln) for ln in text.splitlines()):
            return {'registered': False}
        return {'registered': None}
    return {'registered': True, 'registrar': found['registrar'], 'createdDate': found['createdDate'], 'updatedDate': found['updatedDate'],
            'expiresDate': found['expiresDate'], 'daysUntilExpiry': _days_left(found['expiresDate']),
            'nameservers': sorted(servers), 'status': sorted(status)}


async def dns_records(client: httpx.AsyncClient, domain: str, types=DNS_TYPES) -> dict:
    async def one(name, rtype):
        r = await client.get(DOH, params={'name': name, 'type': rtype}, headers={'Accept': 'application/dns-json'})
        r.raise_for_status()
        data = r.json()
        code = {'A': 1, 'NS': 2, 'CNAME': 5, 'SOA': 6, 'MX': 15, 'TXT': 16, 'AAAA': 28, 'CAA': 257}[rtype]
        out = []
        for a in data.get('Answer', []):
            if a.get('type') != code:
                continue
            v = re.sub(r'"\s*"', '', a['data']).strip('"') if rtype == 'TXT' else a['data']
            out.append(v.rstrip('.') if rtype in ('MX', 'NS', 'CNAME') else v)
        return out
    results = await asyncio.gather(*(one(domain, t) for t in types), one('_dmarc.' + domain, 'TXT'),
                                   return_exceptions=True)
    out = {}
    for t, res in zip((*types, 'DMARC'), results):
        out[t] = [] if isinstance(res, Exception) else res
    out['SPF'] = next((t for t in out.get('TXT', []) if t.lower().startswith('v=spf1')), None)
    out['DMARC'] = next((t for t in out.pop('DMARC') if t.lower().startswith('v=dmarc1')), None)
    out['MX'] = sorted(out.get('MX', []), key=lambda m: int(m.split()[0]) if m.split()[0].isdigit() else 99)
    return out


def something_found(item: dict) -> bool:
    """Whether there is a result to pay for: a run whose only answer is "the registry did not tell" is free."""
    return (item.get('registration') or {}).get('registered') is not None or 'dns' in item or bool((item.get('ssl') or {}).get('reachable'))


async def name_servers(client: httpx.AsyncClient, domain: str) -> list[str]:
    try:
        r = await client.get(DOH, params={'name': domain, 'type': 'NS'}, headers={'Accept': 'application/dns-json'})
        return sorted(a['data'].rstrip('.') for a in r.json().get('Answer', []) if a.get('type') == 2)
    except (httpx.HTTPError, ValueError):
        return []


def tls_certificate(host: str, port: int = 443, timeout: float = 10) -> dict:
    """Certificate of host:443, checked against the system trust store; details are read even when invalid.
    A connection reset is retried once (some servers drop the first handshake)."""
    res = _tls_certificate(host, port, timeout)
    if not res.get('reachable') and 'reset' in res.get('error', '').lower():
        res = _tls_certificate(host, port, timeout)
    return res


def _tls_certificate(host: str, port: int, timeout: float) -> dict:
    verify_error = None
    der = None
    ctx = ssl.create_default_context()
    try:
        with _connect(host, port, timeout) as sock:
            with ctx.wrap_socket(sock, server_hostname=host) as tls:
                der, proto = tls.getpeercert(binary_form=True), tls.version()
    except ssl.SSLCertVerificationError as e:
        verify_error = e.verify_message or str(e)
    except (OSError, ssl.SSLError) as e:
        return {'reachable': False, 'error': str(e)[:200]}
    if der is None:
        insecure = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        insecure.check_hostname = False
        insecure.verify_mode = ssl.CERT_NONE
        try:
            with _connect(host, port, timeout) as sock:
                with insecure.wrap_socket(sock, server_hostname=host) as tls:
                    der, proto = tls.getpeercert(binary_form=True), tls.version()
        except (OSError, ssl.SSLError) as e:
            return {'reachable': False, 'error': str(e)[:200]}
    cert = x509.load_der_x509_certificate(der)

    def name(n, oid):
        v = n.get_attributes_for_oid(oid)
        return v[0].value if v else None
    try:
        sans = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value.get_values_for_type(
            x509.DNSName)
    except x509.ExtensionNotFound:
        sans = []
    not_after = cert.not_valid_after_utc
    return {
        'reachable': True, 'valid': verify_error is None, 'verifyError': verify_error, 'protocol': proto,
        'subject': name(cert.subject, NameOID.COMMON_NAME),
        'issuer': name(cert.issuer, NameOID.ORGANIZATION_NAME) or name(cert.issuer, NameOID.COMMON_NAME),
        'validFrom': cert.not_valid_before_utc.date().isoformat(), 'validTo': not_after.date().isoformat(),
        'daysLeft': (not_after - dt.datetime.now(dt.timezone.utc)).days,
        'san': sans[:100],
    }
