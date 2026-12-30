# Domain WHOIS, DNS & SSL Checker: Bulk Expiry, Registrar, MX

Check hundreds of domains in one run: who registered them and when they expire, where their e-mail goes, and whether
their SSL certificate is valid - one clean JSON record per domain.

- **Registration (RDAP, WHOIS fallback):** registered or available, registrar and abuse e-mail, creation, update and
  expiry dates, **days until expiry**, status codes, nameservers, DNSSEC. RDAP covers .com, .net, .org, .ua, .uk and
  1,000+ other TLDs, also .io, .me, .de and .ch; WHOIS is used for the rest (.eu, .it, .jp, .at, .co.za…).
- **No guessing:** `registered` is `true` or `false` only when the registry says so. A limit of requests or an empty answer gives `null` and
  a warning, and a name with name servers in DNS is never called free.
- **DNS:** A, AAAA, MX, NS, TXT, CNAME, CAA, SOA, plus parsed **SPF** and **DMARC** records.
- **SSL certificate:** trusted or not (and why), issuer, subject, alternative names, valid from/to, **days left**, TLS
  version; falls back to `www.` when the bare domain has no HTTPS.
- Accepts URLs and internationalised domains; duplicates are checked once.

Use it for expiry and certificate monitoring (schedule it daily), domain portfolio audits, e-mail deliverability
checks (MX/SPF/DMARC), lead research and SEO.

## Why this Actor

| | This Actor | Typical alternatives in the Apify Store (Oct 2026) |
|---|---|---|
| **One price, three checks** | Registration + DNS + SSL for **$3 per 1,000 domains** ($2.50 on Gold+) | $2.50-3 per 1,000 for WHOIS alone, some plus start fees |
| **Coverage** | RDAP for 1,200+ TLDs with WHOIS fallback (.eu, .it, .jp…) | Often WHOIS only |
| **E-mail setup** | MX, SPF and DMARC parsed | Raw TXT records |
| **Expiry monitoring** | Days until domain **and** certificate expiry in one record - schedule it daily | Two separate tools |

## Input

```json
{
  "domains": ["apify.com", "https://www.github.com/about", "wikipedia.org"],
  "whois": true,
  "dns": true,
  "ssl": true
}
```

## Output

```json
{
  "input": "apify.com",
  "domain": "apify.com",
  "registration": {
    "registered": true,
    "source": "rdap",
    "registrar": "GoDaddy.com, LLC",
    "createdDate": "2015-04-01",
    "expiresDate": "2031-04-01",
    "daysUntilExpiry": 1617,
    "status": ["client delete prohibited", "client transfer prohibited"],
    "nameservers": ["ns-1234.awsdns-26.org"],
    "dnssec": false
  },
  "dns": {
    "A": ["104.18.0.1"],
    "MX": ["1 aspmx.l.google.com"],
    "SPF": "v=spf1 include:_spf.google.com ~all",
    "DMARC": "v=DMARC1; p=reject"
  },
  "ssl": {
    "reachable": true,
    "valid": true,
    "issuer": "Google Trust Services",
    "validTo": "2027-01-10",
    "daysLeft": 75,
    "protocol": "TLSv1.3"
  }
}
```

(Values above are illustrative.) An invalid domain gets an `error` field and is **not charged**. A domain without any result (the registry did
not answer, DNS and SSL were not asked or not reached) is not charged either.

## Pricing

| Event | Price | What counts |
|---|---|---|
| `domain` | **$3 per 1,000** ($3.50 on the free plan, $2.50 on Gold and higher) | one checked domain (registration + DNS + SSL together) |

Plus a start fee of $0.0005 per run (charged per GB of run memory, minimum one; the default 512 MB counts as one), so that a run without results covers its platform cost. The run stops before it would exceed your maximum charge per run.

## Ready-made examples

Each one opens with its input filled in. Put your own domains there and start it.

- [Bulk WHOIS lookup](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/bulk-whois-lookup)
- [Domain expiry date checker](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/domain-expiry-checker)
- [SSL certificate expiry checker](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/ssl-certificate-expiry-checker)
- [Bulk DNS lookup (A, MX, NS, TXT)](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/bulk-dns-lookup)
- [MX records check: email provider of domains](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/mx-records-email-provider-check)
- [Domain registrar lookup](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/domain-registrar-lookup)
- [SPF and DMARC TXT records check](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/spf-dmarc-txt-records-check)
- [Domain portfolio monitor](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/domain-portfolio-monitor)
- [Check .ua domains (WHOIS, DNS, SSL)](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/ukrainian-domains-ua-check)
- [Bulk nameserver (NS) lookup](https://apify.com/ai_admin/domain-whois-dns-ssl/examples/nameserver-lookup-bulk)

## Guides

- [Bulk WHOIS lookup in Python - registered or free, expiry dates and name servers of a whole list](https://andriyvk.github.io/bulk-whois-lookup-python/)
- [Check domain and SSL expiry for all your sites in Python - WHOIS, DNS and certificate in one call](https://andriyvk.github.io/domain-and-ssl-expiry-check-python/)
- [Domain, certificate and mail of an online shop - all addresses in one run](https://andriyvk.github.io/uk/perevirka-domeniv-sertyfikativ-mahazynu/) (in Ukrainian)

## Related Actors

- [Website Screenshot & URL/HTML to PDF](https://apify.com/ai_admin/website-screenshot) - see how the sites look
- [Document to Markdown for AI](https://apify.com/ai_admin/document-to-markdown) - PDFs and Office files → Markdown

Open source: [github.com/AndriyVK/-apify-document-tools](https://github.com/AndriyVK/-apify-document-tools)

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/domain-whois-dns-ssl` as an MCP server -
  the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~domain-whois-dns-ssl/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"domains": ["apify.com", "github.com"], "whois": true, "dns": true, "ssl": true}'
```

## Limits

- Registries hide personal registrant data (GDPR), so owner names and e-mails are usually not available.
- Some registries limit how often they answer. The Actor waits and asks again; if that does not help, `registered` is `null` and `warnings`
  has the reason. Run large lists in a few smaller batches if that happens.
- A few registries have no public service for programs (.gr, .vn, .es): only DNS and SSL are checked there.
- DNS is resolved through Cloudflare's public DNS-over-HTTPS resolver.

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [Domain WHOIS, DNS & SSL Checker: Bulk WHOIS Lookup, Expiry, MX](https://ladomsoft.com.ua/product/apify-domain-whois-dns-ssl/) (in Ukrainian).
