"""Keep the Tamil translation file in step with the code, without needing GNU gettext.

    python manage.py translations            # collect text, update locale/ta/LC_MESSAGES/django.po, build django.mo
    python manage.py translations --check    # only report text that has no Tamil yet (changes nothing)

Translations live in django.po (open it with Poedit or any text editor). Extra translations can
also be dropped in locale/ta/parts/*.json as {"English text": "தமிழ்"}; they are merged into
django.po on the next run. Keys: "context::text" for text with a context, and a list
["ஒருமை", "பன்மை"] as the value for singular/plural text.
"""
import ast
import json
import re
import struct
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils.translation.template import templatize

LANG = "ta"
PY_FUNCS = {"_": "s", "gettext": "s", "gettext_lazy": "s", "ngettext": "n", "ngettext_lazy": "n",
            "pgettext": "p", "pgettext_lazy": "p", "npgettext": "np", "npgettext_lazy": "np"}
# Admin-only code: the admin panel stays in English.
SKIP_PY = {"admin.py", "admin_ui.py", "dashboard.py", "schedule.py", "tests.py", "apps.py"}
LIT = r"u?(?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")"
TPL_CALL = re.compile(rf"\b(npgettext|pgettext|ngettext|gettext)\(\s*({LIT})(?:\s*,\s*({LIT}))?(?:\s*,\s*({LIT}))?")
PLACEHOLDER = re.compile(r"%\((\w+)\)[sd]|%[sd]|\{\w*\}")


def lit(s):
    return ast.literal_eval(s[1:] if s and s[0] == "u" else s) if s else None


class Command(BaseCommand):
    help = "Collect customer-facing text and update/compile the Tamil translation."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Only report missing Tamil; write nothing.")
        parser.add_argument("--paths", nargs="*", default=[], help="Only report text found in these files/folders.")

    # ---------- collecting ----------
    def sources(self):
        base = Path(settings.BASE_DIR)
        for f in sorted((base / "templates").rglob("*.html")):
            if "admin" not in f.relative_to(base / "templates").parts:
                yield f, "tpl"
        for app in ["catalog", "orders", "accounts", "config"]:
            for f in sorted((base / app).rglob("*.py")):
                parts = f.relative_to(base).parts
                if "migrations" in parts or "management" in parts or f.name in SKIP_PY:
                    continue
                yield f, "py"

    def collect(self):
        base = Path(settings.BASE_DIR)
        found = {}  # (ctx, msgid, plural) -> [refs]

        def add(ctx, msgid, plural, ref):
            if msgid:
                found.setdefault((ctx or "", msgid, plural or ""), []).append(ref)

        for f, kind in self.sources():
            ref = f.relative_to(base).as_posix()
            text = f.read_text(encoding="utf-8")
            if kind == "tpl":
                if "trans" not in text:
                    continue
                for m in TPL_CALL.finditer(templatize(text)):
                    fn, a, b, c = m.group(1), lit(m.group(2)), lit(m.group(3)), lit(m.group(4))
                    if fn == "gettext":
                        add("", a, "", ref)
                    elif fn == "ngettext":
                        add("", a, b, ref)
                    elif fn == "pgettext":
                        add(a, b, "", ref)
                    else:
                        add(a, b, c, ref)
            else:
                for node in ast.walk(ast.parse(text)):
                    if not isinstance(node, ast.Call):
                        continue
                    name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                    kind_ = PY_FUNCS.get(name)
                    args = [a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None for a in node.args]
                    if not kind_ or not args or args[0] is None:
                        continue
                    line = f"{ref}:{node.lineno}"
                    if kind_ == "s":
                        add("", args[0], "", line)
                    elif kind_ == "n" and len(args) > 1:
                        add("", args[0], args[1], line)
                    elif kind_ == "p" and len(args) > 1:
                        add(args[0], args[1], "", line)
                    elif kind_ == "np" and len(args) > 2:
                        add(args[0], args[1], args[2], line)
        return found

    # ---------- .po reading / writing ----------
    def read_po(self, path):
        entries, cur, field = {}, {}, None
        if not path.exists():
            return entries

        def flush():
            if "msgid" in cur and cur["msgid"]:
                key = (cur.get("msgctxt", ""), cur["msgid"], cur.get("msgid_plural", ""))
                if key[2]:
                    entries[key] = [cur.get("msgstr[0]", ""), cur.get("msgstr[1]", "")]
                else:
                    entries[key] = cur.get("msgstr", "")
            cur.clear()

        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                if not line and cur:
                    flush()
                continue
            if line.startswith('"'):
                cur[field] += ast.literal_eval(line)
                continue
            key, _, value = line.partition(" ")
            if key == "msgctxt" or (key == "msgid" and "msgid" in cur):
                flush()
            field = key
            cur[field] = ast.literal_eval(value)
        flush()
        return entries

    @staticmethod
    def q(s):
        return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'

    def write_po(self, path, found, tr):
        out = ['msgid ""', 'msgstr ""', '"Project-Id-Version: Sivaram Store\\n"', '"Language: ta\\n"',
               '"MIME-Version: 1.0\\n"', '"Content-Type: text/plain; charset=UTF-8\\n"',
               '"Content-Transfer-Encoding: 8bit\\n"', '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"', ""]
        for key, refs in found.items():
            ctx, msgid, plural = key
            out.append("#: " + " ".join(sorted(set(refs))[:6]))
            if ctx:
                out.append("msgctxt " + self.q(ctx))
            out.append("msgid " + self.q(msgid))
            value = tr.get(key)
            if plural:
                value = value if isinstance(value, list) else ["", ""]
                out += ["msgid_plural " + self.q(plural), "msgstr[0] " + self.q(value[0]), "msgstr[1] " + self.q(value[1])]
            else:
                out.append("msgstr " + self.q(value if isinstance(value, str) else ""))
            out.append("")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(out), encoding="utf-8")

    def write_mo(self, path, tr):
        header = ("Content-Type: text/plain; charset=UTF-8\nLanguage: ta\n"
                  "Plural-Forms: nplurals=2; plural=(n != 1);\n")
        pairs = [(b"", header.encode())]
        for (ctx, msgid, plural), value in tr.items():
            if not self.done(value):
                continue
            k = (ctx + "\x04" if ctx else "") + msgid + ("\x00" + plural if plural else "")
            v = "\x00".join(value) if plural else value
            pairs.append((k.encode(), v.encode()))
        pairs.sort()
        n = len(pairs)
        ids = b"".join(k + b"\0" for k, _ in pairs)
        strs = b"".join(v + b"\0" for _, v in pairs)
        start = 7 * 4 + 16 * n
        offs, pos = [], 0
        for k, _ in pairs:
            offs += [len(k), start + pos]
            pos += len(k) + 1
        tpos = start + len(ids)
        toffs, pos = [], 0
        for _, v in pairs:
            toffs += [len(v), tpos + pos]
            pos += len(v) + 1
        data = struct.pack("Iiiiiii", 0x950412DE, 0, n, 7 * 4, 7 * 4 + n * 8, 0, 0)
        data += struct.pack(f"{2 * n}i", *offs) + struct.pack(f"{2 * n}i", *toffs) + ids + strs
        path.write_bytes(data)

    @staticmethod
    def done(value):
        return all(value) if isinstance(value, list) else bool(value)

    # ---------- main ----------
    def handle(self, *args, check=False, paths=(), **options):
        base = Path(settings.BASE_DIR)
        folder = base / "locale" / LANG / "LC_MESSAGES"
        po_path = folder / "django.po"
        found = self.collect()
        tr = self.read_po(po_path)
        parts = sorted((base / "locale" / LANG / "parts").glob("*.json"))
        unused = []
        for part in parts:
            for k, v in json.loads(part.read_text(encoding="utf-8")).items():
                ctx, _, msgid = k.rpartition("::")
                match = [key for key in found if key[0] == ctx and key[1] == msgid]
                if not match:
                    unused.append(f"{part.name}: {k!r}")
                for key in match:
                    if bool(key[2]) == isinstance(v, list):
                        tr[key] = v
        # keep only text still used in the code
        tr = {k: v for k, v in tr.items() if k in found}

        problems = []
        for key, value in tr.items():
            if not self.done(value):
                continue
            want = sorted(PLACEHOLDER.findall(key[1]))
            for got in value if isinstance(value, list) else [value]:
                if sorted(PLACEHOLDER.findall(got)) != want:
                    problems.append(f"placeholders differ: {key[1]!r} -> {got!r}")
        prefixes = [p.replace("\\", "/").rstrip("/") for p in paths]
        missing = [(k, refs) for k, refs in found.items() if not self.done(tr.get(k))
                   and (not prefixes or any(r.startswith(p) for r in refs for p in prefixes))]

        for k, refs in missing:
            ctx = f"[{k[0]}] " if k[0] else ""
            self.stdout.write(f"MISSING {ctx}{k[1]!r}{' / ' + repr(k[2]) if k[2] else ''}   ({refs[0]})")
        for u in unused:
            self.stdout.write(f"UNUSED  {u}")
        for p in problems:
            self.stdout.write(self.style.ERROR(f"ERROR   {p}"))
        total = len(found)
        self.stdout.write(f"{total} texts, {total - len([1 for k in found if not self.done(tr.get(k))])} in Tamil, "
                          f"{len(missing)} missing{' (in the given paths)' if prefixes else ''}, {len(problems)} errors.")
        if check:
            if problems:
                raise CommandError("Fix the errors above.")
            return
        self.write_po(po_path, found, tr)
        self.write_mo(folder / "django.mo", tr)
        for part in parts:
            part.unlink()
        self.stdout.write(self.style.SUCCESS(f"Updated {po_path.relative_to(base)} and django.mo"
                                             f"{f'; merged and removed {len(parts)} part file(s)' if parts else ''}."))
