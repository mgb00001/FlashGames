# Why there is no AppImage here

Plan section 12 lists GTK4/libadwaita AppImage packaging as the highest-risk item in
the build, tells the builder to decide early, and timeboxes it to two days. Section
7.3 spells out the fallback:

> If it proves intractable, fall back to shipping the `.deb` on the USB stick plus a
> `START-HERE.sh` that runs `apt install ./flashgames.deb`; the user experience is
> nearly identical and the risk drops to zero.

**The fallback was taken.** The USB kit in `../usb-kit/` carries the `.deb` and
installs it. See `docs/DECISIONS.md` section 10 for the reasoning.

## What building one would involve

Kept here so the decision can be revisited without rediscovering the problem:

- GTK4 and libadwaita inside an AppImage need the GSettings schemas, the GDK-Pixbuf
  loader cache (`GDK_PIXBUF_MODULE_FILE`), the GI typelibs and `GSETTINGS_SCHEMA_DIR`
  all bundled and pointed at correctly. Each is a separate way to get a binary that
  starts and then renders nothing.
- It must be built on the oldest supported base (Ubuntu 22.04) for glibc
  compatibility.
- `linuxdeploy` with the `gtk` plugin, plus `python-appimage` for the interpreter.
- The AppImage still cannot install system packages by itself. It would extract the
  polkit helper to a temporary directory and invoke it through `pkexec`, which
  produces an "unknown application is asking for permission" prompt — precisely the
  wording plan section 12 flags as a reason users abandon setup.

That last point is what settles it. The AppImage's advantage is not needing an
install step, but provisioning needs one anyway, so the portable build buys very
little here while carrying all of the risk.

## If you do build one

Put the build script at `packaging/appimage/build.sh`, have it emit
`dist/FlashGames-<version>-x86_64.AppImage`, add a `build-appimage` target to the
`Makefile`, and add it to the artefact list in `.github/workflows/release.yml`.
Update `DECISIONS.md` section 10 to say the decision was revisited.
