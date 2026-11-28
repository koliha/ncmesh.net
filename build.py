#!/usr/bin/env python3
"""Build the static pages from src/*.html: shared head, header and footer.
Run after editing anything in src/ or the page list, then commit the output."""
import hashlib, html, os

DISCORD = 'https://discord.gg/AUjz5RGGVu'
NAV = [('start/', 'Get started'), ('map/', 'Map'), ('messages/', 'Messages'), ('devices/', 'Radios'), ('meshcore/', 'MeshCore'), ('status/', 'Status'), ('about/', 'About')]
LEAFLET = ('<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.css">'
           '<script src="https://cdnjs.cloudflare.com/ajax/libs/leaflet/1.9.4/leaflet.min.js" defer></script>')
# path, title, description, layout, uses map
PAGES = [
    ('', 'NC Mesh', 'A statewide text network North Carolinians run themselves, on small radios.', 'home', False),
    ('start/', 'Get started', 'Set up a Meshtastic radio for NC Mesh: every setting, for iPhone and Android.', 'toc', False),
    ('map/', 'Map', 'Live map of NC Mesh radios.', 'map', True),
    ('messages/', 'Messages', 'Messages on LongFast, LongTurbo and NCMesh from the last 30 days.', 'plain msgpage', False),
    ('devices/', 'Radios', 'Which Meshtastic radios to get for NC Mesh, and where to put them.', 'toc', False),
    ('meshcore/', 'MeshCore', 'Set up a MeshCore radio the way the NC Mesh group does: firmware, companion and repeater settings.', 'toc', False),
    ('status/', 'Server status', 'Status of the NC Mesh MQTT server, and its ban list.', 'plain', False),
    ('about/', 'About', 'What NC Mesh is, how it works, and good habits on the mesh.', 'toc', False),
    ('404', 'Page not found', 'That page is not on ncmesh.net.', 'plain', False),   # (built as 404.html, links from the root)
]
SITE = 'https://ncmesh.net/'

def parts(text):
    out, key = {}, 'main'
    for line in text.splitlines(keepends=True):
        s = line.strip()
        if s.startswith('<!-- ') and s.endswith(' -->') and ' ' not in s[5:-4]:
            key = s[5:-4]; out[key] = ''; continue
        out[key] = out.get(key, '') + line
    return out

def ver(f):
    return hashlib.sha1(open(f, 'rb').read()).hexdigest()[:8]

def page(path, title, desc, layout, uses_map):
    notfound = path == '404'   # nginx shows it at any address, so its links start at the root
    root = '/' if notfound else '../' * path.count('/')
    src = parts(open('src/%s.html' % (path.strip('/') or 'index')).read())
    fix = lambda s: s.replace('href="../', 'href="%s' % root) if root else s.replace('href="../', 'href="')
    url = SITE + ('' if notfound else path)
    links = ''.join('<a href="%s%s"%s>%s</a>' % (root, p, ' aria-current="page"' if p == path else '', t) for p, t in NAV)
    header = ('<header class="bar g"><a class="logo" href="%s"><img src="%simages/ncmesh.jpg" alt="NC Mesh home" width="122" height="44"></a>'
              '<button class="menu" aria-expanded="false" aria-controls="nav">Menu</button>'
              '<nav id="nav">%s<a class="pill" href="%s">Discord</a></nav></header>' % (root or './', root, links, DISCORD))
    footer = ('<footer><nav>%s<a href="%s">Discord</a></nav><p>NC Mesh · built by volunteers across North Carolina</p></footer>'
              % (links.replace(' aria-current="page"', ''), DISCORD))
    kind = layout.split()[0]
    if kind == 'home':
        body = '<div class="hero">%s%s</div>%s%s' % (header, fix(src['hero']), fix(src['main']), footer)
    elif kind == 'map':
        body = '%s%s' % (header, fix(src['main']))
    elif kind == 'toc':
        body = ('%s<div class="gwrap"><details class="toc g"><summary>On this page</summary>%s</details>'
                '<main class="guide" id="main">%s</main></div>%s' % (header, fix(src['toc']), fix(src['main']), footer))
    else:
        body = '%s<main class="wrap" id="main">%s</main>%s' % (header, fix(src['main']), footer)
    full = title if title == 'NC Mesh' else title + ' · NC Mesh'
    doc = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#081318">
<title>{html.escape(full)}</title><meta name="description" content="{html.escape(desc)}">
{'' if notfound else f'<link rel="canonical" href="{url}">'}
<meta property="og:type" content="website"><meta property="og:site_name" content="NC Mesh">
<meta property="og:title" content="{html.escape(full)}"><meta property="og:description" content="{html.escape(desc)}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{SITE}og.jpg">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Map of North Carolina with the NC Mesh radios heard in the last 24 hours">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="{root}favicon.ico">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@700;800&family=Outfit:wght@300;400;500;700&display=swap" rel="stylesheet">
{LEAFLET if uses_map else ''}<link rel="stylesheet" href="{root}assets/site.css?v={ver('assets/site.css')}">
<script src="{root}assets/site.js?v={ver('assets/site.js')}" defer></script>
</head><body class="{layout.replace('plain', 'inner').replace('toc', 'inner').replace('home', 'home').replace('map', 'mappage')}">
{body}
</body></html>
'''
    if notfound:
        open('404.html', 'w').write(doc); print('built 404.html'); return
    os.makedirs(path or '.', exist_ok=True)
    open(os.path.join(path, 'index.html'), 'w').write(doc)
    print('built', path or '/')

def sitemap():
    day = __import__('datetime').date.today().isoformat()
    urls = ''.join('<url><loc>%s%s</loc><lastmod>%s</lastmod></url>' % (SITE, p[0], day) for p in PAGES if p[0] != '404')
    open('sitemap.xml', 'w').write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>\n' % urls)
    print('built sitemap.xml')

def stamp_admin():
    """The admin page isn't built from src/, but its link to site.css needs the same ?v= stamp (assets are cached a year)."""
    import re
    p = 'admin/index.html'; s = open(p).read()
    s2 = re.sub(r'href="\.\./assets/site\.css(\?v=[0-9a-f]+)?"', 'href="../assets/site.css?v=%s"' % ver('assets/site.css'), s)
    if s2 != s: open(p, 'w').write(s2)

if __name__ == '__main__':
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    for p in PAGES: page(*p)
    sitemap(); stamp_admin()
