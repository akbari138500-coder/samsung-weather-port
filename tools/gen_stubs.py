#!/usr/bin/env python3
"""Audit a decoded Samsung Gallery tree and generate stub classes.

Enumerates every dex reference (type tokens, invoke-*, field access,
.super/.implements, annotation types) and finds Samsung-framework
classes that do not exist on AOSP. For each, a stub is generated with
the exact method/field signatures found at call sites, with
contract-safe defaults:
  - String/CharSequence -> caller default param if present, else ""
  - collections/maps    -> empty ArrayList/HashSet/HashMap
  - arrays              -> empty array
  - Optional            -> Optional.empty()
  - own-type return     -> receiver (builder) / new instance (static)
  - getX(..., default)  -> the default argument
  - enum-like constants -> real enum with the accessed constants
  - INSTANCE singletons -> initialised in <clinit>
  - listener interfaces -> interface with concrete default methods, so
    implementing app classes load and never hit AbstractMethodError
  - AIDL $Stub          -> extends Binder, implements parent interface
  - AppFunctionService  -> extends android.app.Service
  - routines annotations-> real annotation types

Usage: gen_stubs.py <decoded-dir> <stub-output-dir> [audit.md]
"""
import collections
import os
import re
import shutil
import sys

ROOT = sys.argv[1]
OUT = sys.argv[2]
AUDIT = sys.argv[3] if len(sys.argv) > 3 else None

defined = {}
methods = collections.defaultdict(set)   # cls -> {(kind,name,params,ret)}
fields = collections.defaultdict(set)    # cls -> {(op,name,type)}
refs = collections.defaultdict(set)
impl_by = collections.defaultdict(set)
extends_missing = {}
sem_methods = collections.Counter()
sem_fields = collections.Counter()
sem_consts = collections.Counter()
refl_strings = set()
annotation_classes = set()
annotation_elements = collections.defaultdict(dict)  # cls -> {name: type}
enum_constants = collections.defaultdict(set)

for d in sorted(os.listdir(ROOT)):
    if not d.startswith('smali'):
        continue
    for dp, _, fs in os.walk(os.path.join(ROOT, d)):
        for f in fs:
            if not f.endswith('.smali'):
                continue
            t = open(os.path.join(dp, f), errors='ignore').read()
            m = re.search(r'^\.class .*?(L[\w/$]+;)', t, re.M)
            if not m:
                continue
            cur = m.group(1)
            defined[cur] = os.path.join(dp, f)
            sm = re.search(r'^\.super (L[\w/$]+;)', t, re.M)
            if sm:
                refs[sm.group(1)].add(cur)
                extends_missing[cur] = sm.group(1)
            for im in re.findall(r'^\.implements (L[\w/$]+;)', t, re.M):
                impl_by[im].add(cur)
                refs[im].add(cur)
            for kind, cls, name, params, ret in re.findall(
                    r'invoke-(static|virtual|direct|super|interface)(?:/range)? '
                    r'\{[^}]*\}, (L[\w/$]+;)->([\w$<>]+)\(([^)]*)\)([\w/\[;$]+)', t):
                methods[cls].add((kind, name, params, ret))
                refs[cls].add(cur)
                if cls.startswith('Landroid/') and name.startswith('sem'):
                    sem_methods[(cls, name, params, ret)] += 1
            for op, cls, name, typ in re.findall(
                    r'\b([is](?:get|put)(?:-\w+)?) [vp]\d+(?:, [vp]\d+)?, '
                    r'(L[\w/$]+;)->([\w$]+):([\w/\[;$]+)', t):
                fields[cls].add((op, name, typ))
                refs[cls].add(cur)
                if cls.startswith('Landroid/') and re.match(r'sem[A-Z]', name):
                    sem_fields[(cls, name, typ)] += 1
                if name.startswith('SEM_'):
                    sem_consts[(cls, name, typ)] += 1
            for cls in re.findall(r'\bL[\w/$]+;', t):
                refs[cls].add(cur)
            for s in re.findall(r'const-string [vp]\d+, "([^"]*)"', t):
                if re.fullmatch(r'(com\.samsung|com\.sec|android\.view\.Sem|'
                                r'com\.android\.extensions)[\w.$]*', s):
                    refl_strings.add(s)
            # annotation usage: element names/types + .enum constants
            stack = []  # (indent, cls)
            for line in t.splitlines():
                stripped = line.strip()
                indent = len(line) - len(line.lstrip())
                ma = re.match(r'\.(?:annotation \w+|subannotation) (L[\w/$]+;)',
                              stripped)
                me = re.match(r'([\w$]+) = (.*)$', stripped)
                if ma and not me:
                    annotation_classes.add(ma.group(1))
                    stack.append((indent, ma.group(1)))
                    continue
                if stripped in ('.end annotation', '.end subannotation'):
                    if stack:
                        stack.pop()
                    continue
                if me and stack:
                    name, val = me.group(1), me.group(2)
                    owner = stack[-1][1]
                    msub = re.search(r'\.subannotation (L[\w/$]+;)', val)
                    menum = re.search(r'\.enum (L[\w/$]+;)->([\w$]+):', val)
                    if msub:
                        annotation_classes.add(msub.group(1))
                        typ = msub.group(1)
                        stack.append((indent, msub.group(1)))
                    elif menum:
                        enum_constants[menum.group(1)].add(menum.group(2))
                        typ = menum.group(1)
                    elif val.startswith('"'):
                        typ = 'Ljava/lang/String;'
                    elif val in ('true', 'false'):
                        typ = 'Z'
                    elif val.startswith('{'):
                        typ = None  # array; resolved from other occurrences
                    elif re.fullmatch(r'-?\d+', val):
                        typ = 'I'
                    elif re.fullmatch(r'-?\d+L', val):
                        typ = 'J'
                    else:
                        typ = None
                    if typ and name not in annotation_elements[owner]:
                        annotation_elements[owner][name] = typ
                    elif typ is None and name not in annotation_elements[owner]:
                        annotation_elements[owner][name] = \
                            '[Ljava/lang/String;'
                # array-of-subannotation elements: name = { .subannotation X
                if me and stack and '{' in me.group(2):
                    msub = re.search(r'\.subannotation (L[\w/$]+;)',
                                     me.group(2))
                    if msub:
                        annotation_elements[stack[-1][1]][me.group(1)] = \
                            '[' + msub.group(1)
            # second pass for array elements spanning lines
            for owner, elems in list(annotation_elements.items()):
                for name, typ in list(elems.items()):
                    if typ == '[Ljava/lang/String;':
                        m2 = re.search(re.escape(name) +
                                       r' = \{\s*\.subannotation (L[\w/$]+;)',
                                       t)
                        if m2:
                            elems[name] = '[' + m2.group(1)


def samsungish(c):
    return (c.startswith(('Lcom/samsung/', 'Lcom/sec/',
                          'Lcom/android/extensions/'))
            or (c.startswith('Landroid/') and ('/Sem' in c or '$Sem' in c)))


missing = sorted(c for c in refs if c not in defined and samsungish(c))
missing_set = set(missing)

# ---- smali helpers -------------------------------------------------------
def parse_params(params):
    out, i = [], 0
    while i < len(params):
        if params[i] == '[':
            j = i
            while params[j] == '[':
                j += 1
            if params[j] == 'L':
                j = params.index(';', j) + 1
            else:
                j += 1
            out.append(params[i:j]); i = j
        elif params[i] == 'L':
            j = params.index(';', i) + 1
            out.append(params[i:j]); i = j
        else:
            out.append(params[i]); i += 1
    return out


def reg_count(types, is_static):
    n = 0 if is_static else 1
    for t in types:
        n += 2 if t in 'JD' else 1
    return n


def param_reg(types, is_static, idx):
    """Register holding parameter idx (0-based)."""
    r = 0 if is_static else 1
    for t in types[:idx]:
        r += 2 if t in 'JD' else 1
    return f'p{r}'


COLLECTIONS = {
    'Ljava/util/List;': 'Ljava/util/ArrayList;',
    'Ljava/util/Collection;': 'Ljava/util/ArrayList;',
    'Ljava/util/Iterable;': 'Ljava/util/ArrayList;',
    'Ljava/util/ArrayList;': 'Ljava/util/ArrayList;',
    'Ljava/util/Set;': 'Ljava/util/HashSet;',
    'Ljava/util/HashSet;': 'Ljava/util/HashSet;',
    'Ljava/util/Map;': 'Ljava/util/HashMap;',
    'Ljava/util/HashMap;': 'Ljava/util/HashMap;',
    'Ljava/util/LinkedHashMap;': 'Ljava/util/LinkedHashMap;',
}


def default_body(cls, name, params, ret, is_static, is_interface):
    """Smali body (locals already declared by caller) returning a safe value.
    Uses v0 (and v1 for wide)."""
    types = parse_params(params)
    if ret == 'V':
        return ['    return-void']
    # getX(key, default) -> default argument
    if types and types[-1] == ret and name.startswith(('get', 'opt')) \
            and len(types) >= 2:
        r = param_reg(types, is_static, len(types) - 1)
        if ret in 'JD':
            return [f'    return-wide {r}']
        if ret.startswith(('L', '[')):
            return [f'    return-object {r}']
        return [f'    return {r}']
    if ret in 'ZBCSIF':
        # success-flavoured booleans
        v = '0x1' if (ret == 'Z' and name in (
            'isResumed', 'semIsResumed')) else '0x0'
        return [f'    const/4 v0, {v}', '    return v0']
    if ret in 'JD':
        return ['    const-wide/16 v0, 0x0', '    return-wide v0']
    if ret in ('Ljava/lang/String;', 'Ljava/lang/CharSequence;'):
        return ['    const-string v0, ""', '    return-object v0']
    if ret.startswith('['):
        return ['    const/4 v0, 0x0',
                f'    new-array v0, v0, {ret}', '    return-object v0']
    if ret in COLLECTIONS:
        impl = COLLECTIONS[ret]
        return [f'    new-instance v0, {impl}',
                f'    invoke-direct {{v0}}, {impl}-><init>()V',
                '    return-object v0']
    if ret == 'Ljava/util/Optional;':
        return ['    invoke-static {}, Ljava/util/Optional;->empty()'
                'Ljava/util/Optional;',
                '    move-result-object v0', '    return-object v0']
    if ret == cls:
        if is_static:
            if is_interface:
                return ['    const/4 v0, 0x0', '    return-object v0']
            return [f'    new-instance v0, {cls}',
                    f'    invoke-direct {{v0}}, {cls}-><init>()V',
                    '    return-object v0']
        return ['    return-object p0']          # builder chain
    if ret == 'Landroid/graphics/Rect;':
        return ['    new-instance v0, Landroid/graphics/Rect;',
                '    invoke-direct {v0}, Landroid/graphics/Rect;-><init>()V',
                '    return-object v0']
    if ret == 'Landroid/os/Bundle;':
        return ['    new-instance v0, Landroid/os/Bundle;',
                '    invoke-direct {v0}, Landroid/os/Bundle;-><init>()V',
                '    return-object v0']
    if ret == 'Landroid/net/Uri;':
        return ['    const-string v0, "content://secmedia"',
                '    invoke-static {v0}, Landroid/net/Uri;->parse'
                '(Ljava/lang/String;)Landroid/net/Uri;',
                '    move-result-object v0', '    return-object v0']
    return ['    const/4 v0, 0x0', '    return-object v0']


SPECIAL_SUPER = {
    'Lcom/android/extensions/appfunctions/AppFunctionService;':
        'Landroid/app/Service;',
}
ANNOTATION_PREFIX = 'Lcom/samsung/android/sdk/routines/v3/annotation/'


def gen_stub(cls):
    meths = methods.get(cls, set())
    flds = fields.get(cls, set())
    kinds = {k for k, _, _, _ in meths}
    is_interface = ('interface' in kinds or cls in impl_by)
    is_annotation = cls in annotation_classes
    if is_annotation:
        is_interface = True
    own_static = sorted({n for op, n, t in flds
                         if op.startswith('sget') and t == cls}
                        | enum_constants.get(cls, set()))
    # enum-like: only own-type constants accessed, no instance construction
    ctors = {(p) for k, n, p, r in meths if n == '<init>'}
    is_enum = bool(own_static) and not ctors and 'INSTANCE' not in own_static \
        and not is_interface
    is_stub_binder = cls.endswith('$Stub;')
    parent = cls[:-6] + ';' if is_stub_binder else None

    lines = ['# Generated stub: Samsung framework class absent on AOSP.',
             '# Exact signatures from Gallery call sites; safe defaults.']
    if is_annotation:
        lines.append(f'.class public interface abstract annotation {cls}')
        lines.append('.super Ljava/lang/Object;')
        lines.append('.implements Ljava/lang/annotation/Annotation;')
    elif is_enum:
        lines.append(f'.class public final enum {cls}')
        lines.append(f'.super Ljava/lang/Enum;')
        lines.append('.annotation system Ldalvik/annotation/Signature;')
        lines.append(f'    value = {{ "Ljava/lang/Enum<", "{cls}", ">;" }}')
        lines.append('.end annotation')
    elif is_interface:
        lines.append(f'.class public interface abstract {cls}')
        lines.append('.super Ljava/lang/Object;')
    elif is_stub_binder:
        lines.append(f'.class public {cls}')
        lines.append('.super Landroid/os/Binder;')
        if parent in missing_set:
            lines.append(f'.implements {parent}')
    elif cls in SPECIAL_SUPER:
        lines.append(f'.class public abstract {cls}')
        lines.append(f'.super {SPECIAL_SUPER[cls]}')
    else:
        lines.append(f'.class public {cls}')
        lines.append('.super Ljava/lang/Object;')
    lines.append('')

    # fields
    field_defs = {}
    for op, name, typ in flds:
        static = op.startswith('s')
        field_defs[(name, typ)] = static
    if is_enum:
        for name in own_static:
            lines.append(f'.field public static final enum {name}:{cls}')
        lines.append(f'.field private static final synthetic $VALUES:[{cls}')
    for (name, typ), static in sorted(field_defs.items()):
        if is_enum and name in own_static:
            continue
        if is_interface:
            lines.append(f'.field public static final {name}:{typ}')
        elif static:
            lines.append(f'.field public static {name}:{typ}')
        else:
            lines.append(f'.field public {name}:{typ}')
    lines.append('')

    # <clinit> for singletons / enum constants / string constants
    clinit = []
    if is_enum:
        for i, name in enumerate(own_static):
            clinit += [f'    new-instance v0, {cls}',
                       f'    const-string v1, "{name}"',
                       f'    const/4 v2, 0x{i:x}' if i < 8 else
                       f'    const/16 v2, 0x{i:x}',
                       f'    invoke-direct {{v0, v1, v2}}, {cls}-><init>'
                       f'(Ljava/lang/String;I)V',
                       f'    sput-object v0, {cls}->{name}:{cls}']
        clinit += [f'    const/4 v0, 0x{len(own_static):x}'
                   if len(own_static) < 8 else
                   f'    const/16 v0, 0x{len(own_static):x}',
                   f'    new-array v0, v0, [{cls}']
        for i, name in enumerate(own_static):
            clinit += [f'    sget-object v1, {cls}->{name}:{cls}',
                       f'    const/4 v2, 0x{i:x}' if i < 8 else
                       f'    const/16 v2, 0x{i:x}',
                       '    aput-object v1, v0, v2']
        clinit += [f'    sput-object v0, {cls}->$VALUES:[{cls}']
    else:
        for name in own_static:      # INSTANCE-style singleton
            clinit += [f'    new-instance v0, {cls}',
                       f'    invoke-direct {{v0}}, {cls}-><init>()V',
                       f'    sput-object v0, {cls}->{name}:{cls}']
        for (name, typ), static in sorted(field_defs.items()):
            if static and typ == 'Ljava/lang/String;':
                clinit += [f'    const-string v0, "{name}"',
                           f'    sput-object v0, {cls}->{name}:{typ}']
    if clinit:
        lines.append('.method static constructor <clinit>()V')
        lines.append('    .locals 3')
        lines += clinit
        lines.append('    return-void')
        lines.append('.end method')
        lines.append('')

    # constructors
    super_cls = SPECIAL_SUPER.get(cls, 'Landroid/os/Binder;'
                                 if is_stub_binder else
                                 'Ljava/lang/Enum;' if is_enum else
                                 'Ljava/lang/Object;')
    if not is_interface:
        ctor_params = set(ctors)
        if is_enum:
            ctor_params = {'Ljava/lang/String;I'}
        elif not ctor_params or own_static:
            ctor_params.add('')
        for params in sorted(ctor_params):
            types = parse_params(params)
            lines.append(f'.method public constructor <init>({params})V')
            lines.append(f'    .locals 0')
            if is_enum:
                lines.append(f'    invoke-direct {{p0, p1, p2}}, '
                             f'Ljava/lang/Enum;-><init>(Ljava/lang/String;I)V')
            else:
                lines.append(f'    invoke-direct {{p0}}, {super_cls}-><init>()V')
            lines.append('    return-void')
            lines.append('.end method')
            lines.append('')

    # methods (dedupe by signature; static wins if both seen)
    sigs = {}
    for kind, name, params, ret in meths:
        if name in ('<init>', '<clinit>'):
            continue
        key = (name, params, ret)
        sigs[key] = sigs.get(key, False) or kind == 'static'
    if is_enum:
        sigs.setdefault(('values', '', f'[{cls}'), True)
        sigs.setdefault(('valueOf', 'Ljava/lang/String;', cls), True)
    if cls in SPECIAL_SUPER:  # Service.onBind is abstract
        sigs.setdefault(('onBind', 'Landroid/content/Intent;',
                         'Landroid/os/IBinder;'), False)
    if is_annotation:
        for name, typ in sorted(annotation_elements.get(cls, {}).items()):
            lines.append(f'.method public abstract {name}(){typ}')
            lines.append('.end method')
            lines.append('')
    for (name, params, ret), is_static in sorted(sigs.items()):
        if is_enum and name == 'values':
            lines.append(f'.method public static values()[{cls}')
            lines.append('    .locals 1')
            lines.append(f'    sget-object v0, {cls}->$VALUES:[{cls}')
            lines.append(f'    invoke-virtual {{v0}}, [{cls}->clone()'
                         'Ljava/lang/Object;')
            lines.append('    move-result-object v0')
            lines.append(f'    check-cast v0, [{cls}')
            lines.append('    return-object v0')
            lines.append('.end method')
            lines.append('')
            continue
        if is_enum and name == 'valueOf':
            lines.append(f'.method public static valueOf(Ljava/lang/String;){cls}')
            lines.append('    .locals 2')
            lines.append(f'    const-class v0, {cls}')
            lines.append('    invoke-static {v0, p0}, Ljava/lang/Enum;->valueOf'
                         '(Ljava/lang/Class;Ljava/lang/String;)Ljava/lang/Enum;')
            lines.append('    move-result-object v0')
            lines.append(f'    check-cast v0, {cls}')
            lines.append('    return-object v0')
            lines.append('.end method')
            lines.append('')
            continue
        flags = 'public static' if is_static else 'public'
        lines.append(f'.method {flags} {name}({params}){ret}')
        lines.append('    .locals 2')
        lines += default_body(cls, name, params, ret, is_static, is_interface)
        lines.append('.end method')
        lines.append('')
    return '\n'.join(lines) + '\n'


if os.path.isdir(OUT):
    shutil.rmtree(OUT)
for cls in missing:
    rel = cls[1:-1] + '.smali'
    path = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, 'w').write(gen_stub(cls))

print(f'defined={len(defined)} referenced={len(refs)} '
      f'samsung-missing={len(missing)} stubs-written={len(missing)}')
print(f'sem-methods distinct={len(sem_methods)} calls={sum(sem_methods.values())} '
      f'sem-fields distinct={len(sem_fields)} calls={sum(sem_fields.values())}')

if AUDIT:
    with open(AUDIT, 'w') as a:
        a.write('# Dex audit (generated by tools/gen_stubs.py)\n\n')
        a.write(f'- Defined classes: {len(defined)}\n')
        a.write(f'- Referenced classes: {len(refs)}\n')
        a.write(f'- Missing Samsung-framework classes stubbed: {len(missing)}\n')
        a.write(f'- sem* methods on android.* : {len(sem_methods)} distinct, '
                f'{sum(sem_methods.values())} call sites\n')
        a.write(f'- sem* fields on android.* : {len(sem_fields)} distinct, '
                f'{sum(sem_fields.values())} accesses\n')
        a.write(f'- SEM_* field accesses: {sum(sem_consts.values())}\n')
        a.write(f'- Reflection-style Samsung class-name strings: '
                f'{len(refl_strings)}\n\n')
        a.write('## Stubbed classes\n\n')
        for cls in missing:
            a.write(f'- `{cls}` refs={len(refs[cls])} '
                    f'impl-by={len(impl_by.get(cls, []))} '
                    f'methods={len(methods.get(cls, []))} '
                    f'fields={len(fields.get(cls, []))}\n')
        a.write('\n## sem* methods on android.* (neutralised in patch.py)\n\n')
        for (cls, name, params, ret), n in sorted(sem_methods.items()):
            a.write(f'- {n}x `{cls}->{name}({params}){ret}`\n')
        a.write('\n## sem* / SEM_* fields on android.*\n\n')
        for (cls, name, typ), n in sorted(sem_fields.items()):
            a.write(f'- {n}x `{cls}->{name}:{typ}`\n')
        for (cls, name, typ), n in sorted(sem_consts.items()):
            a.write(f'- {n}x `{cls}->{name}:{typ}`\n')
        a.write('\n## Reflection class-name strings (guarded lookups; '
                'stubbed where a real class ref also exists)\n\n')
        for s in sorted(refl_strings):
            a.write(f'- `{s}`\n')
