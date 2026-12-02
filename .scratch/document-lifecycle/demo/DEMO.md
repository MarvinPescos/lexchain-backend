# Panel demo: tamper, detect, restore

Real attacks on the running stack, about 6 minutes. Record it first, then keep the video as the backup if anything fails on the day.

All commands run from this folder:

```bash
cd ~/Documents/lexchain-backend/.scratch/document-lifecycle/demo
```

## Commands

| Command | What it does |
|---|---|
| `./demo.sh setup` | Makes 4 finalized documents and 1 draft. Run once |
| `./demo.sh status` | Shows each document's verdict |
| `./demo.sh metadata` | Renames a finalized document in the database |
| `./demo.sh pdf` | Overwrites a stored PDF with a forged one |
| `./demo.sh snapshot` | Edits a frozen record |
| `./demo.sh lifecycle` | Moves a finalized document back to `SIGNED` |
| `./demo.sh delete` | Deletes the draft from the database |
| `./demo.sh check` | Runs the hourly checks now and shows the alerts |
| `./demo.sh reports` | Shows Tamper Reports in the terminal |
| `./demo.sh restore-all` | Does what the Restore all button does |
| `./demo.sh chain` | Prints the BaseScan links |
| `./demo.sh reset` | Fixes everything and clears the alerts, ready for another take |

## Before you start

1. Run the stack (ask Claude to "run"). The MinerU VM **shuts itself down at 11 PM Taipei time**, but it's only needed for `setup`.
2. Run `./demo.sh reset`, then `./demo.sh status`. Every line should be green. The first calls after a restart are slower, so do this well before you record.
3. Log in to the app as `lawyer@lexchain.com` / `Lawyer123!`.
4. Open the Tamper Reports page, or use `./demo.sh reports` if the frontend isn't ready.
5. Run `./demo.sh chain`, and open the `pdf` link in a browser tab.

## Recording setup

OBS is installed. Use one scene with the terminal on the left and the browser on the right.

- Output: 1920x1080, 30 fps, MKV, then remux to MP4 from OBS's File menu
- Terminal font: at least 16 pt, with a dark background
- Hide bookmarks, notifications and anything showing secrets, like `.env`
- Record one scene at a time, so a mistake only costs that scene

To redo a scene, run `./demo.sh reset` and start again from Scene 2.

## The scenes

### Scene 1: everything is genuine (30 s)

Open a finalized document in the app, then run:

```bash
./demo.sh status
```

> "These four documents are finalized, so each one's hash is on a public blockchain. This draft isn't finalized yet. Everything is green."

### Scene 2: the attacks (60 s)

```bash
./demo.sh metadata
./demo.sh pdf
./demo.sh snapshot
./demo.sh lifecycle
./demo.sh delete
```

> "I'm now acting as an attacker with direct access to the database and storage. I'm not using the app. I rename a document, replace a PDF with a forgery, edit a frozen record, change a stage, and delete a draft."

### Scene 3: detection (60 s)

```bash
./demo.sh status
./demo.sh check
```

> "The checks run every hour on their own. I'm running them now so we don't have to wait. Each attack is caught, and the lawyer gets an alert."

`check` takes about a minute and `status` about 12 seconds, so cut the wait out of the video. Live, keep talking while it runs.

Show the notifications in the app.

### Scene 4: what changed (45 s)

Open Tamper Reports, or run:

```bash
./demo.sh reports
```

> "The lawyer can see exactly what changed: the genuine value next to the edited one. The genuine values come from the blockchain and the archive, not from the database that was attacked."

### Scene 5: one-tap restore (45 s)

Tap **Restore all**, or run:

```bash
./demo.sh restore-all
./demo.sh status
```

> "One tap repairs all of it, and the deleted draft comes back from the copy saved when it was deleted. Everything is green again. The forged PDF isn't thrown away: it's kept as evidence."

### Scene 6: the outside proof (30 s)

Show the BaseScan tab.

> "This is why the check can be trusted. The hash sits on a public chain and can't be edited by anyone with access to our servers."

Show the transaction page, not the contract page.

### Scene 7: what isn't covered (30 s)

> "Protection starts at finalize, so edits to a draft can't be called tampering, and OCR text isn't anchored. The owner key still lives on the server: its use is detected, not prevented."

Saying this yourself is stronger than waiting for the panel to ask.

## If something goes wrong

| Problem | Fix |
|---|---|
| A line stays red after restore | `./demo.sh reset` |
| `check` says the checks failed | Check the containers are up, then run it again |
| `curl` error `429` | Sign-in is rate limited, so wait a minute |
| `setup` says MinerU isn't reachable | Start the VM and its tunnel, then run `setup` again |
| Everything fails on the day | Play the video |

## Not in this demo

- **Locked archive:** needs the app's AWS key. It adds a scene where AWS refuses to delete an archive file
- **RDS rewind:** too slow to show live. Use the recording or results from the earlier validation run
