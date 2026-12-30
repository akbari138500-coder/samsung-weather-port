#!/usr/bin/env python3
"""Fetch Samsung Weather 1.7.40.31 (One UI 9.5 beta era, targetSdk 37,
Samsung-signed) and verify SHA-256 c1bcfce9... (Uptodown/APKMirror listing,
46,765,472 bytes). Galaxy Store stub API only serves 1.7.05.11 for
sdk35 devices and nothing for sdk36/37 (checked 2026-12-30), so the beta
must come from a mirror; hash is the trust anchor, abort on mismatch."""
import hashlib, http.cookiejar, re, sys, urllib.parse, urllib.request

EXPECTED = 'c1bcfce97e3ebe3d066f87be530cc68d16700b9bcc0600e648be27037bef5493'
UA = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/124.0 Safari/537.36',
      'Accept-Language': 'en-US'}
cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

def get(u, ref=None, data=None):
    h = dict(UA)
    if ref: h['Referer'] = ref
    return op.open(urllib.request.Request(u, headers=h, data=data), timeout=180)

def try_data(data, src):
    d = hashlib.sha256(data).hexdigest()
    print(src, 'size', len(data), 'sha256', d)
    if d == EXPECTED:
        open('weather.apk', 'wb').write(data)
        print('OK weather.apk from', src)
        return True
    return False


# 0) Uptodown mobile API with catalog ids from download page
#    (app 725009, file 1248327126 for 1.7.40.31)
import hashlib as _h, hmac as _hm, json as _j, secrets as _s, time as _t
_API='https://www.uptodown.app'
_KEY='MDGMXUMdvHJBG/vjdFgmqX6LUdy7ecfwvYNd0gyfOCs='
def _req(m,u,data=None,tok=None):
    r=urllib.request.Request(u,data=data,method=m)
    r.add_header('User-Agent','Dalvik/2.1.0 (Linux; U; Android 16; Pixel 8 Pro Build/BP4A.260205.001)')
    r.add_header('Identificador','Uptodown_Android');r.add_header('Identificador-Version','739')
    if tok:r.add_header('Authorization',f'Bearer {tok}')
    if data:r.add_header('Content-Type','application/x-www-form-urlencoded')
    return urllib.request.urlopen(r,timeout=180)
for _i in range(5):
    try:
        _ts=str(int(_t.time()));_sig=_hm.new(_KEY.encode(),_ts.encode(),_h.sha256).hexdigest()
        _body=urllib.parse.urlencode({'identifier':_s.token_hex(8),'id_plataforma':'13','lang':'en','unixtime':_ts,'hmac':_sig}).encode()
        _resp=_j.load(_req('POST',f'{_API}/eapi/auth/token',_body))
        _tok=(_resp.get('data') or {}).get('token') or _resp.get('token')
        _info=_j.load(_req('GET',f'{_API}/eapi/apps/725009/file/1248327126/downloadUrl',tok=_tok))
        if try_data(_req('GET',_info['data']['downloadURL']).read(),'uptodown-api'): sys.exit(0)
    except Exception as e:
        print('uptodown-api err',e);_t.sleep(3)

# 1) Uptodown web download page -> data-url
for page in ['https://samsung-weather.en.uptodown.com/android/download',
             'https://samsung-weather.en.uptodown.com/android']:
    try:
        r = get(page); txt = r.read().decode('utf8', 'ignore')
        print(page, r.status, len(txt))
        for m in re.findall(r'data-url="([^"]+)"', txt)[:5]:
            print(' data-url', m[:160])
            try:
                if try_data(get(m, page).read(), 'uptodown'): sys.exit(0)
            except Exception as e: print('  dl err', e)
        for m in re.findall(r'(?:id_app|app_id|data-id)["\']?\s*[:=]\s*["\']?(\d+)', txt)[:5]:
            print(' app-id candidate', m)
    except Exception as e:
        print(page, 'ERR', e)

# 2) APKMirror download page -> download.php link
page = ('https://www.apkmirror.com/apk/samsung-electronics-co-ltd/samsung-weather/'
        'samsung-weather-widget-1-7-40-31-release/'
        'samsung-weather-widget-1-7-40-31-android-apk-download/')
try:
    r = get(page); txt = r.read().decode('utf8', 'ignore')
    print(page, r.status, len(txt))
    links = re.findall(r'href="([^"]*(?:download\.php|download/)[^"]*)"', txt)
    for m in links[:5]:
        u = urllib.parse.urljoin(page, m.replace('&amp;', '&'))
        print(' link', u[:200])
        try:
            if try_data(get(u, page).read(), 'apkmirror'): sys.exit(0)
        except Exception as e: print('  dl err', e)
except Exception as e:
    print(page, 'ERR', e)

# 3) AAPKs (older listing, but check) + apkcombo/apkpure direct
for u in ['https://apkcombo.com/samsung-weather/com.sec.android.daemonapp/download/apk',
          'https://d.apkpure.com/b/APK/com.sec.android.daemonapp?version=latest']:
    try:
        r = get(u); data = r.read()
        print(u, r.status, len(data), r.headers.get_content_type())
        if data[:2] == b'PK' and try_data(data, u): sys.exit(0)
    except Exception as e:
        print(u, 'ERR', e)

sys.exit('Could not fetch hash-verified 1.7.40.31 from any mirror')
