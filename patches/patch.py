#!/usr/bin/env python3
"""Samsung Weather 1.7.40.31 (One UI 9.5 beta era) port patches.
Lessons from Gallery port: enumerate ALL Samsung framework refs first
(72 stub classes generated from exact call-site signatures), neutralise
sem* methods AND sem* fields on android.* classes, and choose SEM values
by tracing branches: SEM_PLATFORM_INT>=160000 selects SEP 160 series in
SearchCompat; SEM_INT thresholds in app are small (3101/3501), 160000
passes them. Zero was NOT used (Gallery Ged crash).
Manifest: uses-library com.samsung.device required=true blocks install on
non-Samsung -> false. Other Samsung uses-libraries already optional.
No secmedia provider needed: app queries MediaStore directly (no
content://secmedia references in dex).
"""
import os, re, shutil, sys
root = sys.argv[1]
manifest = os.path.join(root, 'AndroidManifest.xml')
s = open(manifest).read()
# all Samsung uses-library optional (required=true blocks install)
s = re.sub(r'(<uses-library android:name="(?:com\.samsung|com\.sec)[^"]*") android:required="true"/>',
           r'\1 android:required="false"/>', s)
s = re.sub(r'(<uses-library android:name="(?:com\.samsung|com\.sec)[^"]*")/>',
           r'\1 android:required="false"/>', s)
s = re.sub(r'(<uses-feature android:name="com\.samsung[^"]*")(?: android:required="true")?/>',
           r'\1 android:required="false"/>', s)
# Optimization (2026-12-30): native libs are 2 tiny arm64 .so, page-aligned
# by zipalign -P 16, so extractNativeLibs=false mmaps them from the APK
# (no extraction, less disk). useEmbeddedDex: dex stored+aligned, loaded
# in place. profileable shell=true enables ART profile capture/dump.
s = re.sub(r'android:extractNativeLibs="true"', 'android:extractNativeLibs="false"', s)
if 'extractNativeLibs' not in s:
    s = s.replace('<application ', '<application android:extractNativeLibs="false" ', 1)
if 'useEmbeddedDex' not in s:
    s = s.replace('<application ', '<application android:useEmbeddedDex="true" ', 1)
if 'profileable' not in s:
    s = s.replace('</application>',
                  '    <profileable android:shell="true"/>\n    </application>', 1)
if 'requestLegacyExternalStorage' not in s:
    s = s.replace('<application ', '<application android:requestLegacyExternalStorage="true" ', 1)
# Weather hides launcher activity (daemon); enable AppLauncherActivity
def _enable_launcher(m):
    tag = m.group(0)
    if 'AppLauncherActivity' in tag:
        tag = tag.replace('android:enabled="false"', 'android:enabled="true"')
    return tag
s = re.sub(r'<activity(?:-alias)?\b[^>]*>', _enable_launcher, s)
print('manifest patched; launcher present:', 'AppLauncherActivity' in s)
open(manifest, 'w').write(s)

# --- Locale shrink: keep fa + en (+ default + non-locale qualifiers) ---
# resources.arsc was 8.84 MiB with 318 values-* dirs. Drop values-<lang>
# (incl. -rXX region, b+..., -vNN suffix) for lang not in {fa,en}, carrier
# values-mcc* (US/JP/KR/CN; Iran 432 absent), and locale drawable/layout
# dirs where every file has a default counterpart to fall back to.
KEEP_LANG = {'fa', 'en'}
res_dir = os.path.join(root, 'res')
dropped_dirs = dropped_files = 0
if os.path.isdir(res_dir):
    for d in sorted(os.listdir(res_dir)):
        p = os.path.join(res_dir, d)
        if not os.path.isdir(p):
            continue
        drop = False
        m = re.match(r'values-(?:b\+)?([a-z]{2,3})(?:\+.*|-r[A-Z]{2})?(?:-v\d+)?$', d)
        if m and m.group(1) not in KEEP_LANG:
            drop = True
        if re.match(r'values-mcc\d+', d):
            drop = True
        m2 = re.match(r'(drawable|layout|menu|xml|color|anim|raw)-([a-z]{2,3})(?:-.*)?$', d)
        if m2 and m2.group(2) not in KEEP_LANG:
            base = os.path.join(res_dir, m2.group(1))
            files = os.listdir(p)
            # only drop if default fallback exists for every file
            if files and all(os.path.exists(os.path.join(base, f)) for f in files):
                drop = True
        if drop:
            dropped_files += len(os.listdir(p))
            shutil.rmtree(p)
            dropped_dirs += 1
print(f'locale shrink: dropped {dropped_dirs} res dirs ({dropped_files} files), kept fa/en')
yml = os.path.join(root, 'apktool.yml')
if os.path.exists(yml):
    y = open(yml).read()
    y = re.sub(r'targetSdkVersion:.*', 'targetSdkVersion: 34', y)
    y = re.sub(r'minSdkVersion:.*', 'minSdkVersion: 28', y)
    open(yml, 'w').write(y)
smali_dirs = sorted(d for d in os.listdir(root) if d.startswith('smali'))
dest = os.path.join(root, smali_dirs[-1])
stubs_src = sys.argv[2] if len(sys.argv) > 2 else os.path.join(os.path.dirname(__file__), 'stubs')
shutil.copytree(stubs_src,
                dest, dirs_exist_ok=True)

SEM_FIELD = re.compile(
    r'(?P<indent>[ ]*)sget(?P<obj>-object)? (?P<reg>[vp]\d+), '
    r'Landroid/os/(?:Build\$VERSION|UserHandle);->(?P<field>SEM\w+):[\w/$;]+')

def sem_value(field):
    if field in ('SEM_PLATFORM_INT', 'SEM_INT'):
        return '0x27100'  # 160000 = One UI 7
    if field == 'SEM_FIRST_SDK_INT':
        return '0x22'     # 34
    return '0x0'
SEM_CALL = re.compile(
    r'(?P<indent>[ ]*)invoke-(?:static|virtual|direct|super|interface)'
    r'(?P<range>/range)? \{(?P<regs>[^}]*)\}, '
    r'Landroid/[\w/$]+;->(?P<name>sem\w+)\((?P<params>[^)]*)\)(?P<ret>[\w/\[\];$]+)\n'
    r'(?P<mid>(?:[ ]*\.line \d+\n|[ ]*\n)*)'
    r'(?P<move>[ ]*move-result(?P<wide>-wide|-object)? (?P<mreg>[vp]\d+)\n)?')
# builder-style calls whose result is chained: return the receiver
RETURN_RECEIVER = {'semSetPopOverOptions', 'semSetChooserPopOverPosition',
                   'semAddTag'}

def fix_sem_call(m):
    indent, name, ret = m.group('indent'), m.group('name'), m.group('ret')
    if name == 'semSetMarginsRelative':
        return m.group(0).replace('semSetMarginsRelative', 'setMarginsRelative')
    if ret == 'V':
        return f'{indent}nop\n'
    mreg = m.group('mreg')
    if not mreg:  # result ignored
        return f'{indent}nop\n'
    if name in RETURN_RECEIVER:
        receiver = m.group('regs').split(',')[0].strip().split(' ')[0]
        if '..' in receiver:
            receiver = receiver.split('..')[0].strip()
        return f'{indent}move-object {mreg}, {receiver}\n'
    if ret in 'JD':
        return f'{indent}const-wide/16 {mreg}, 0x0\n'
    return f'{indent}const/4 {mreg}, 0x0\n'

SEM_FIELD_ACCESS = re.compile(
    r'(?P<indent>[ ]*)(?P<op>[is](?:get|put)(?P<kind>-boolean|-byte|-char'
    r'|-short|-object|-wide)?) (?P<reg>[vp]\d+)(?:, [vp]\d+)?, '
    r'Landroid/[\w/$]+;->sem[A-Z]\w*:[\w/\[\];$]+')

def fix_sem_field(m):
    indent, op, reg = m.group('indent'), m.group('op'), m.group('reg')
    if 'put' in op:
        return f'{indent}nop'
    if m.group('kind') == '-wide':
        return f'{indent}const-wide/16 {reg}, 0x0'
    return f'{indent}const/4 {reg}, 0x0'

changed = 0
for d in smali_dirs:
    for dp, _, fs in os.walk(os.path.join(root, d)):
        for f in fs:
            if not f.endswith('.smali'):
                continue
            p = os.path.join(dp, f)
            t = open(p, errors='ignore').read()
            orig = t
            t = t.replace('LOCALIZED_NATURAL', 'LOCALIZED')
            t = SEM_FIELD.sub(
                lambda m: (f"{m.group('indent')}const/4 {m.group('reg')}, 0x0"
                           if m.group('obj') else
                           f"{m.group('indent')}const {m.group('reg')}, "
                           f"{sem_value(m.group('field'))}"), t)
            t = SEM_CALL.sub(fix_sem_call, t)
            t = SEM_FIELD_ACCESS.sub(fix_sem_field, t)
            if t != orig:
                open(p, 'w').write(t)
                changed += 1
print(f'patched manifest + stubs into {dest}; sem-neutralised {changed} files')
