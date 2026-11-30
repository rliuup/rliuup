"""验收测试：profile README 美化（R1-R8）。

只读 README.md 与 git 元数据，不联网。基线取与默认分支的 merge-base，
这样实现提交之后原始 README 仍然可比对。
"""
import html
import re
import subprocess
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(subprocess.run(
    ["git", "rev-parse", "--show-toplevel"], cwd=Path(__file__).resolve().parent,
    capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip())
TEST_FILE = "tests/test_readme_profile.py"
PLACEHOLDERS = {"username", "your-username", "yourusername", "your_username",
                "user", "github-username", "your-github-username"}


def git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")


def _base_commit():
    for ref in ("origin/HEAD", "origin/main", "origin/master", "main", "master"):
        mb = git("merge-base", "HEAD", ref)
        if mb.returncode == 0 and mb.stdout.strip():
            return mb.stdout.strip()
    return git("rev-parse", "HEAD").stdout.strip()


def _original():
    r = git("show", f"{_base_commit()}:README.md")
    return r.stdout.replace("\r\n", "\n") if r.returncode == 0 else ""


def _read_new():
    p = ROOT / "README.md"
    assert p.is_file(), "README.md 不存在"
    return p.read_text(encoding="utf-8").replace("\r\n", "\n")


def _clean(text):
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def _attr(tag, name):
    m = re.search(r"(?<![\w-])" + name + r"\s*=\s*(?:\"([^\"]*)\"|'([^']*)')", tag, re.I)
    if not m:
        return None
    return m.group(1) if m.group(1) is not None else m.group(2)


IMG_TAG = re.compile(r"<img\b[^>]*>", re.I | re.S)
MD_IMG = re.compile(r"!\[([^\]]*)\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
PICTURE = re.compile(r"<picture\b.*?</picture\s*>", re.I | re.S)


def _images(text):
    out = []
    for m in IMG_TAG.finditer(text):
        tag = m.group(0)
        out.append({"pos": m.start(), "end": m.end(), "md": False,
                    "alt": (_attr(tag, "alt") or "").strip(),
                    "src": html.unescape(_attr(tag, "src") or "").strip()})
    for m in MD_IMG.finditer(text):
        out.append({"pos": m.start(), "end": m.end(), "md": True,
                    "alt": m.group(1).strip(),
                    "src": html.unescape(m.group(2)).strip()})
    return sorted((i for i in out if i["src"]), key=lambda i: i["pos"])


def _kind(im):
    s = (im["src"] + " " + im["alt"]).lower()
    if "streak" in s:
        return "streak"
    if any(k in s for k in ("top-langs", "top langs", "top languages", "most used lang")):
        return "langs"
    if any(k in s for k in ("komarev", "profile-views", "profile views", "visitor",
                            "view counter", "views")):
        return "views"
    if "github-readme-stats" in s or "stats" in s:
        return "stats"
    return "other"


def _enclosing_href(text, im):
    opens = list(re.finditer(r"<a\b[^>]*>", text[:im["pos"]], re.I))
    if opens and not re.search(r"</a\s*>", text[opens[-1].end():im["pos"]], re.I):
        h = _attr(opens[-1].group(0), "href")
        if h:
            return html.unescape(h).strip()
    if im["md"] and text[:im["pos"]].rstrip().endswith("["):
        m = re.match(r"\s*\]\(\s*<?([^)\s>]+)", text[im["end"]:])
        if m:
            return html.unescape(m.group(1)).strip()
    return None


def _is_project_link(href, src):
    if not re.match(r"https?://", href, re.I):
        return False
    if re.match(r"https?://(www\.)?github\.com/[^/\s]+/[^/\s?#]+", href, re.I):
        return True
    return urlparse(href).hostname == urlparse(src).hostname and "/api" not in href


def _picture_at(text, pos):
    for m in PICTURE.finditer(text):
        if m.start() <= pos < m.end():
            return m.group(0)
    return None


def _sources(pic):
    out = []
    for s in re.finditer(r"<source\b[^>]*>", pic or "", re.I):
        ss = _attr(s.group(0), "srcset")
        if ss:
            ss = re.sub(r"\s+\d+(\.\d+)?[wx]$", "", html.unescape(ss).strip())
            out.append((_attr(s.group(0), "media") or "", ss))
    return out


def _widgets(kinds):
    """返回（去注释后的新 README, {kind: [新增的该类图片]}）。基线已有的图不算新增。"""
    text = _clean(_read_new())
    orig = _original()
    res = {k: [] for k in kinds}
    for im in _images(text):
        k = _kind(im)
        if k in res and im["src"] not in orig:
            res[k].append(im)
    return text, res


def _widget_urls(text, im):
    return [im["src"]] + [ss for _, ss in _sources(_picture_at(text, im["pos"]))]


# ---------------------------------------------------------------- R1
def test_r1_original_content_preserved():
    orig, new = _original(), _read_new()
    count = lambda t: Counter(l.strip() for l in t.splitlines() if l.strip())
    o, n = count(orig), count(new)
    missing = [l for l, c in o.items() if n[l] < c]
    assert not missing, f"原 README 的行被删除: {missing[:5]}"
    urls = set(re.findall(r"\]\(\s*<?([^)\s>]+)", orig))
    urls |= set(re.findall(r"(?:href|src|srcset)\s*=\s*[\"']([^\"']+)", orig, re.I))
    lost = [u for u in urls if u not in new]
    assert not lost, f"原有链接或图片丢失: {lost[:5]}"


# ---------------------------------------------------------------- R2
def _header_blocks(text):
    rest, blocks = text.lstrip(), []
    while True:
        m = re.match(r"<(div|p|h[1-6]|center)\b([^>]*)>", rest, re.I)
        if not m:
            break
        tag = m.group(1).lower()
        if tag != "center" and not re.search(r"align\s*=\s*[\"']center[\"']", m.group(2), re.I):
            break
        depth, end = 0, None
        for t in re.finditer(r"<(/?)%s\b[^>]*>" % tag, rest, re.I):
            depth += -1 if t.group(1) else 1
            if depth == 0:
                end = t.end()
                break
        if end is None:
            break
        blocks.append(rest[:end])
        rest = rest[end:].lstrip()
    return blocks


def test_r2_centered_greeting_header_at_top():
    text = _clean(_read_new())
    blocks = _header_blocks(text)
    assert blocks, "README 开头不是居中的 HTML 块（div/p/h1/center 且 align=center）"
    header = "\n".join(blocks)
    orig_lines = {l.strip() for l in _original().splitlines()}
    assert any(l.strip() and l.strip() not in orig_lines for l in header.splitlines()), \
        "头部块不是新增内容"
    m = re.search(r"<h([1-6])\b[^>]*>(.*?)</h\1\s*>", header, re.I | re.S)
    assert m, "头部块缺少标题元素"
    title = re.sub(r"<[^>]+>", "", m.group(2)).strip()
    assert re.search(r"\b(hi|hello|hey|hola|welcome|greetings|howdy)\b|👋|你好|嗨",
                     title, re.I), f"标题不是问候语: {title!r}"
    frags = [f.strip() for f in re.split(r"<[^>]+>", header) if f.strip()]
    intro = [f for f in frags if f != title and len(f) >= 10]
    assert intro, "头部块缺少一行简介"


# ---------------------------------------------------------------- R3
def test_r3_stats_and_top_langs_widgets():
    text, w = _widgets(("stats", "langs"))
    for kind in ("stats", "langs"):
        assert w[kind], f"缺少新增的 {kind} 组件图片"
        for im in w[kind]:
            assert len(im["alt"]) >= 2, f"{kind} 图片缺 alt: {im['src']}"
            href = _enclosing_href(text, im)
            assert href and _is_project_link(href, im["src"]), \
                f"{kind} 图片没有指向组件项目的链接: {href!r}"


# ---------------------------------------------------------------- R4
def test_r4_streak_and_views_widgets():
    _, w = _widgets(("streak", "views"))
    for kind in ("streak", "views"):
        assert w[kind], f"缺少新增的 {kind} 组件图片"
        for im in w[kind]:
            assert len(im["alt"]) >= 2, f"{kind} 图片缺 alt: {im['src']}"


# ---------------------------------------------------------------- R5
def test_r5_tech_stack_section_with_badges():
    text = _clean(_read_new())
    orig_lines = {l.strip() for l in _original().splitlines()}
    heads = []
    for m in re.finditer(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$|<h([1-6])\b[^>]*>(.*?)</h\3\s*>",
                         text, re.I | re.M | re.S):
        level = len(m.group(1)) if m.group(1) else int(m.group(3))
        title = m.group(2) if m.group(1) else re.sub(r"<[^>]+>", "", m.group(4))
        heads.append((level, title.strip(), m))
    pat = re.compile(r"tech|stack|skills|tools|technolog|技术栈|技能", re.I)
    found = False
    for i, (level, title, m) in enumerate(heads):
        if not pat.search(title) or m.group(0).strip() in orig_lines:
            continue
        end = next((h[2].start() for h in heads[i + 1:] if h[0] <= level), len(text))
        body = text[m.end():end]
        imgs = [im for im in _images(body) if _kind(im) == "other"]
        if imgs and all(len(im["alt"]) >= 2 for im in imgs):
            found = True
            break
    assert found, "缺少新增的技术栈章节，或其中没有带 alt 的徽章图片"


# ---------------------------------------------------------------- R6
def _owner():
    r = git("remote", "get-url", "origin")
    if r.returncode == 0:
        m = re.search(r"github\.com[:/]+([^/\s]+)/", r.stdout.strip())
        if m:
            return m.group(1)
    return None


def _login(url):
    q = parse_qs(urlparse(url).query)
    for k in ("username", "user", "login", "id"):
        if q.get(k) and q[k][0].strip():
            return q[k][0].strip()
    return None


def test_r6_urls_use_owner_login_and_no_secret():
    text, w = _widgets(("stats", "langs", "streak", "views"))
    for kind, ims in w.items():
        assert ims, f"缺少新增的 {kind} 组件图片"
    by_kind = {k: [u for im in ims for u in _widget_urls(text, im)] for k, ims in w.items()}
    owner = _owner()
    if owner:
        expected = owner.lower()
    else:
        logins = {_login(u).lower() for k in ("stats", "langs", "streak")
                  for u in by_kind[k] if _login(u)}
        assert len(logins) == 1, f"stats/langs/streak 的用户名缺失或不一致: {logins}"
        expected = logins.pop()
    assert expected not in PLACEHOLDERS, f"用户名是占位符: {expected}"
    for kind, urls in by_kind.items():
        for u in urls:
            p = urlparse(u)
            assert p.scheme == "https" and p.hostname and "." in p.hostname \
                and p.hostname not in ("localhost",), f"不是公共 https 服务: {u}"
            assert p.username is None and p.password is None, f"URL 含凭据: {u}"
            assert expected in unquote(u).lower(), f"{kind} URL 不含仓库 owner 登录名: {u}"
            for k in parse_qs(p.query):
                kl = k.lower()
                assert not ("token" in kl or "secret" in kl or kl in (
                    "key", "api_key", "apikey", "auth", "authorization",
                    "password", "pat")), f"URL 含疑似密钥参数 {k}: {u}"
            assert not re.search(r"ghp_\w{20,}|github_pat_\w+|gh[osu]_\w{20,}", u), \
                f"URL 含令牌: {u}"


# ---------------------------------------------------------------- R7
def test_r7_widgets_wrapped_in_picture_with_dark_and_light():
    text, w = _widgets(("stats", "langs", "streak", "views"))
    for kind, ims in w.items():
        assert ims, f"缺少新增的 {kind} 组件图片"
        for im in ims:
            pic = _picture_at(text, im["pos"])
            assert pic, f"{kind} 图片没有包在 <picture> 里: {im['src']}"
            srcs = _sources(pic)
            dark = [ss for media, ss in srcs
                    if re.search(r"prefers-color-scheme\s*:\s*dark", media, re.I)]
            light = [ss for media, ss in srcs
                     if re.search(r"prefers-color-scheme\s*:\s*light", media, re.I)] \
                or [im["src"]]
            assert dark, f"{kind} 缺少 prefers-color-scheme: dark 的 source"
            assert dark[0] != light[0], f"{kind} 的深色与浅色图相同"


# ---------------------------------------------------------------- R8
def test_r8_only_readme_modified_nothing_deleted():
    base = _base_commit()
    changed = []
    for line in git("diff", "--name-status", "-M", base).stdout.splitlines():
        parts = line.split("\t")
        changed.append((parts[0], parts[1:]))
    for f in git("ls-files", "--others", "--exclude-standard").stdout.splitlines():
        changed.append(("A", [f]))
    for status, paths in changed:
        assert status[0] not in "DRC", f"删除或重命名了文件: {status} {paths}"
        for p in paths:
            if "__pycache__" in p or ".pytest_cache" in p or p.endswith(".pyc"):
                continue
            assert p in ("README.md", TEST_FILE), f"改动了 README.md 之外的文件: {p}"
