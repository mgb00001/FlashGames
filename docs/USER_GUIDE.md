# FlashGames — how to use it

This guide assumes nothing. If a step mentions something you have not seen before,
that is the guide's fault, not yours — everything here is written for someone who
has never opened a terminal.

---

## What FlashGames does

You have game discs from the CD-ROM era. They were made for Windows. This computer
runs Linux. FlashGames bridges that gap: it looks at a disc, tells you honestly
whether it can work, sets it up if it can, and adds it to your applications so it
starts like anything else on the machine.

It is also honest when a disc **cannot** work. Some discs from that era carry copy
protection that no longer functions on any modern computer — Windows included. When
FlashGames finds one, it says so straight away rather than letting you spend an
afternoon finding out.

---

## Installing it

### From a FlashGames USB stick

1. Plug the stick in. A file manager window opens showing a **FLASHGAMES** folder.
2. Open that folder and double-click **START-HERE.sh**.
3. If a password box appears, type your normal login password. That is the computer
   asking permission to install software; it is expected.
4. FlashGames opens by itself when it finishes.

**If double-clicking does nothing**, or opens the file in a text editor, right-click
it and choose *Run as a Program*. If that option is missing, open a Terminal
(press the Super/Windows key, type "terminal", press Enter) and paste:

```
bash /media/$USER/FLASHGAMES/START-HERE.sh
```

This happens because USB sticks formatted as FAT32 cannot remember that a file is
meant to be runnable. It is not a sign anything is wrong.

### From a downloaded file

Download `flashgames_<version>_all.deb` from the releases page, then double-click
it, or run:

```
sudo apt install ./flashgames_0.1.0-1_all.deb
```

---

## First run

### 1. Health Check

FlashGames looks at your computer and shows a list with a green, amber or red
marker beside each line.

- **Green** — fine, nothing to do.
- **Amber** — works, but something is worth knowing. Setup usually fixes it.
- **Red** — this will stop games running until it is dealt with.

The most common amber line on a fresh machine is *Windows compatibility layer — not
installed yet*. That is normal; the next step installs it.

Press **Fix it for me**.

### 2. Setup

FlashGames lists exactly what it is about to install, then asks for your password
**once**. It installs:

- **Wine**, which lets Linux run Windows programs
- **winetricks**, which adds the extra Windows pieces individual games ask for
- **ddrescue** and **xorriso**, for copying discs

It takes five to fifteen minutes depending on your connection. You can close the lid
or walk away; if it is interrupted, running setup again picks up where it stopped
rather than starting over.

> If you were added to the "cdrom" group during setup, log out and back in once
> before copying discs. FlashGames will tell you if this applies to you.

### 3. Disc Doctor

Put a game disc in the drive and press **Check this disc**. After about a minute you
get one of four answers:

| Badge | What it means |
|---|---|
| **Should just work** | Nothing in the way. Install it and play. |
| **Works with a fix we can guide you through** | Something extra is needed; FlashGames offers the fix. |
| **Blocked by copy protection** | This disc cannot run under Wine. The screen explains why and what your options are. |
| **Not in our database — worth a try** | Unknown disc. Try it; it may well be fine. |

You can press **I'll do this later** at any point. Nothing is lost — the disc is
remembered and you can come back from the Games screen.

### 4. Games

Your shelf. Each game is a tile with a **Play** button. Put a disc a game needs into
the drive and its tile lights up.

---

## Everyday things

### Playing a game

Press **Play** on its tile, or find it in your applications list like any other
program. Some games need their disc in the drive; FlashGames tells you which.

### Copying a disc so you don't need it in the drive

Go to **Disc Vault** → **Copy the disc in the drive**. It takes about ten minutes
and produces a file on your hard drive.

This is worth doing for any disc that is scratched or precious. FlashGames uses a
copier that makes two passes — a fast one, then a slow one that grinds only on the
damaged parts — and tells you honestly how much it recovered. A copy at 99.7% is
usually still a perfectly playable game.

> **One caveat, stated plainly:** if a disc's copy protection lives in deliberately
> damaged sectors, a copy will not include them, and the game may still ask for the
> original disc. FlashGames warns you before it starts on any disc where this
> applies.

### Burning a disc

Only shown if your drive can actually write discs — many laptops of this vintage
cannot, and FlashGames checks rather than guessing. Disc Vault → **Burn to a blank
disc** beside any image you have made.

### A game stops working

Open the game's tile and choose to rebuild its Windows folder. Each game gets its
own, so rebuilding one cannot break any other. You will need to reinstall that game
from its disc afterwards.

### Expert mode

Settings → **Expert mode** shows every command FlashGames runs and its output. It
changes nothing about how the app behaves; it only stops hiding the detail.

---

## When you need help

Settings → **Export diagnostics** saves a file to your Home folder containing your
system report and recent logs, with your username removed. Nothing is sent anywhere
— you decide who to send it to.

FlashGames makes no network connections at startup and collects no usage data. The
only times it goes online are when you ask it to check for database updates, when
you download an official patch, and a single connection test during the Health
Check.

---

## What FlashGames will not do

It identifies copy protection and explains it. It does not, and will not, bundle or
download cracks, no-CD patches from unofficial sources, keygens, or anything else
that defeats a protection scheme. When a disc is blocked, the honest options are:

- an **official patch** from the publisher, if one exists — FlashGames links to it
- **community documentation** about that game
- running the game in a **Windows XP virtual machine**

Copying a disc you own to your own hard drive for your own use is a normal thing to
do and is fully supported. That is a different thing, and FlashGames treats it as
one.

---

Stuck? See [TROUBLESHOOTING.md](TROUBLESHOOTING.md).
