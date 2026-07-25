# When something goes wrong

Find the thing that matches, in plain language. If nothing here fits, export a
diagnostics file (Settings → *Export diagnostics*) and send it to whoever is helping
you — it has your username stripped out of it.

---

## Installing FlashGames

### Double-clicking START-HERE.sh does nothing, or opens a text editor

The USB stick is formatted as FAT32, which cannot remember that a file is meant to be
runnable. Three ways round it, easiest first:

1. Right-click **START-HERE.sh** → *Run as a Program*.
2. Double-click **START-HERE.desktop** instead, and choose *Trust and Launch* if
   asked.
3. Open a Terminal and paste:
   ```
   bash /media/$USER/FLASHGAMES/START-HERE.sh
   ```

This is the single most common place people get stuck, and it is not your mistake.

### "Some files on this USB stick are damaged"

The copy onto the stick did not finish cleanly. Copy the whole **FLASHGAMES** folder
across again, and wait for the file manager to finish before unplugging it.

### The installer says this isn't a supported system

FlashGames needs Ubuntu 22.04 or newer (or Linux Mint, or another Debian-based
system) on a 64-bit Intel or AMD computer. It cannot run on a Raspberry Pi or an
Apple Silicon Mac, because the games themselves are Intel programs.

---

## Setup

### The password box never appeared, and nothing installed

Setup needs to ask permission to install software. If the box did not appear, the
desktop's permission agent may not be running — logging out and back in fixes it in
almost every case.

### "Another program is installing software right now"

Ubuntu's own Software Updater is holding the package system. Wait for it to finish —
watch for its window or its icon in the dock — then run setup again. Nothing was
broken.

### Setup finished but the Health Check still shows amber

Two common causes:

- **You were added to the "cdrom" group.** That only takes effect at your next
  login. Log out and back in.
- **A package could not be found.** FlashGames falls back to the version of Wine
  that comes with your system, which is usually fine but older. The Health Check
  says so rather than pretending.

### It says it can't reach the Wine download site

You are offline, or something is blocking it. Either connect to the internet and try
again, or use a full FlashGames USB kit, which carries everything and needs no
connection at all.

---

## Discs

### "No disc found"

- Give the drive twenty seconds. Older drives take a while to spin up and read the
  table of contents.
- Check the disc is a data disc, not an audio CD.
- Wipe the disc with a soft cloth, straight out from the centre to the edge — never
  in circles.
- If a file manager window opened showing the disc, it is mounted and FlashGames
  should see it. If not, eject and reinsert.

### "This disc uses SafeDisc copy protection"

This is the honest answer, not a failure of FlashGames.

SafeDisc needed a Windows driver called `secdrv.sys`. Microsoft removed it from
Windows in 2015 because it was a security hole. It does not exist on Windows 10 or
11 either — these discs stopped working on Windows years ago, not just on Linux, and
Wine has nothing to copy.

Your realistic options:

1. **Check for an official patch.** Some publishers released one that removes the
   disc check. FlashGames links to searches for it.
2. **Use a Windows XP virtual machine.** More work, but it does genuinely work.
3. **Buy the game again** from GOG or Steam, if it is sold there. Those versions
   have the protection removed by the publisher.

The same applies to SecuROM, StarForce and TAGES, all of which relied on drivers in
the same way.

### The disc is recognised as the wrong game

Volume labels are not unique — several discs of the era share one. Run this in a
Terminal to record the correct identity:

```
flashgames scan /media/$USER/<LABEL> --device /dev/sr0 --learn --title-id <correct-id>
```

`flashgames titles` lists the available ids.

### A disc that used to work is not recognised now

Fingerprints are computed from the disc's file listing. If the disc is dirty enough
that some files cannot be read, the fingerprint changes. Clean the disc.

---

## Games

### A game installs but shows a black screen when it starts

Almost always a fullscreen problem, and much more common on Wayland than X11. Set a
virtual desktop for that game: it then runs in a window instead of changing your
screen resolution, which is what old games handle badly.

If you are logging in to Ubuntu, you can also pick *Ubuntu on Xorg* from the gear
icon on the login screen and try again.

### A game asks for its disc even though the disc is in the drive

Almost always means the disc was not mapped as a CD-ROM. Reinstall the game with the
disc already in the drive — FlashGames maps both the disc's files and the drive
itself, and games of this era check the drive, not just the files.

If you are playing from a copy rather than the original disc, and the game's
protection lives in deliberately damaged sectors, no copy will satisfy it. Use the
original disc.

### A game crashes straight away

1. Open the game's tile and reinstall the extra Windows pieces it asks for.
2. If that does not help, rebuild its Windows folder and install the game again.
   Each game has its own, so this cannot affect anything else on your shelf.
3. Turn on Expert mode in Settings and try again — the log will name the missing
   piece.

### The game runs but has no sound

Ubuntu's audio system needs the 32-bit audio libraries for 32-bit games. Setup
installs these, so run the Health Check and let it fix anything amber.

---

## Copying discs

### The copy stopped partway

Nothing is lost. FlashGames keeps a map file next to the copy that records exactly
what was read; starting again resumes from there rather than beginning again.

### "Recovered 99.4% — 31 unreadable sectors"

Usually fine. Damaged sectors are often in video files or unused padding. Try the
game; it may be perfect. If a particular video crashes it, that is where the damage
was.

### The Burn button isn't there

Your drive can read discs but not write them. Many laptops of this vintage shipped
read-only drives. FlashGames checks the drive's actual capabilities rather than
offering a button that would always fail.

---

## Getting help

**Settings → Export diagnostics** writes a zip to your Home folder containing:

- the Health Check report
- recent log entries
- the structure of your games database (not its contents)
- the last few disc reports

Your username is replaced with `USER` throughout. No personal files and no game data
are included. It stays on your computer until you choose to send it somewhere.

The log on its own lives at `~/.local/share/flashgames/logs/flashgames.log`.
