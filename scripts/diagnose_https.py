"""Read-only certificate/network diagnosis. Never disables TLS or prints API keys."""
import ssl
import sys
import urllib.request
import urllib.error
from datetime import datetime,timezone
print('Computer UTC time:',datetime.now(timezone.utc).isoformat())
print('Python:',sys.version.split()[0])
print('OpenSSL:',ssl.OPENSSL_VERSION)
print('Certificate paths:',ssl.get_default_verify_paths())
for url in ['https://www.python.org/robots.txt','https://trendmicro.wd3.myworkdayjobs.com/robots.txt','https://careers.microsoft.com/robots.txt']:
    try:
        with urllib.request.urlopen(url,timeout=12) as r:
            print(url,'TLS verified; HTTP',r.status)
    except urllib.error.HTTPError as e:print(url,'TLS connected, but HTTP',e.code)
    except Exception as e:print(url,type(e).__name__,str(e))
print('If computer time is wrong, correct it in Windows Date & time. A certificate error can also originate at the server or a network security proxy. Keep TLS verification enabled.')
