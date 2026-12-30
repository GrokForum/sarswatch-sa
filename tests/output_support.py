from pathlib import Path

PREVIOUS_BUILD = {
    "index.html": b'<header><p class="brand"><a href="/">SARS Watch SA</a></p></header><p>previous build</p>',
    "robots.txt": ("User-agent: *" + chr(10) + "Disallow: /" + chr(10)).encode(),
}


def make_previous(out):
    out.mkdir(parents=True, exist_ok=True)
    for name, data in PREVIOUS_BUILD.items():
        (out / name).write_bytes(data)


def target(tmp):
    return Path(tmp) / "sarswatch-site" / "public"
