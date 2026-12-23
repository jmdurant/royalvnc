"""Server-rendered, account-specific choices on the authenticated entry host."""

from html import escape

from proxmox.desktop import ApplicationDesktop


def chooser(desks, *, credentialing=()):
    cards = []
    for desk in sorted(
        desks, key=lambda d: (isinstance(d, ApplicationDesktop), d.host)
    ):
        clinical = not isinstance(desk, ApplicationDesktop)
        title = ("Credentialing" if desk.host in credentialing else "OpenEMR") if clinical else desk.application
        icon = (
            "M12 6v12M6 12h12"
            if clinical
            else ("M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z")
        )
        cards.append(f"""
  <a href="https://{escape(desk.host)}/workspace" target="_blank" rel="noopener noreferrer" aria-describedby="launch-note">
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="{icon}"/></svg>
    <strong>{escape(title)}</strong>
    <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12h16M13 5l7 7-7 7"/></svg>
  </a>""")
    return (
        """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>My applications · DesktopOnDemand</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#eef4f7;color:#123549;font:16px/1.5 system-ui}
main{max-width:48rem;margin:auto;padding:clamp(3rem,12vh,8rem) 1.25rem}
header{display:flex;gap:.65rem;align-items:center;color:#056558;font-weight:650}
h1{font-size:clamp(1.6rem,5vw,2.25rem);line-height:1.2;letter-spacing:-.035em;margin:1.7rem 0 .45rem}
p{margin:0;color:#435f70}
nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(18rem,100%),1fr));gap:1rem;margin:2rem 0}
a{background:white;border:1px solid #cadbe1;box-shadow:0 5px 15px #12354908;border-radius:1rem;
  display:flex;align-items:center;gap:1rem;padding:1.25rem;color:inherit;text-decoration:none}
a:hover,a:focus-visible{border-color:#087467;background:#f9fffd}
a:focus-visible{outline:3px solid #226ba4;outline-offset:3px}
strong{font-size:1.13rem;line-height:1.3;overflow-wrap:anywhere}
svg{width:1.5rem;height:1.5rem;flex:none;stroke:currentColor;fill:none;stroke-width:2;
  stroke-linecap:round;stroke-linejoin:round;color:#056558}
a svg:first-child{background:#def4ee;padding:.7rem;width:3rem;height:3rem;border-radius:.8rem}
a svg:last-child{margin-left:auto;width:1.2rem}
footer{border-top:1px solid #cadbe1;color:#435f70;font-size:.9rem;padding-top:1rem}
</style>
<main>
<header><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="3" width="20" height="14" rx="2"/>
<path d="M12 17v4m-4 0h8"/></svg> DesktopOnDemand</header>
<h1>My applications</h1>
<p id="launch-note">Each application opens in a new tab. Keep this page open to switch between applications.</p>
<nav aria-label="Assigned applications">"""
        + "".join(cards)
        + """
</nav>
<footer>Use test data only. End each desktop session before you leave.</footer>
</main>
</html>"""
    ).encode()
