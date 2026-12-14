# `rtd-review` kit — how to use these files

This kit helps you review HAProxy configuration changes in `rtd-proxy-config`, for documentation
served on ubuntu.com and canonical.com URLs. It has four files.

| File | What it's for |
|---|---|
| `rtd-review.py` | The script. It runs the mechanical checks on a config and prints the checks it can't do, for you to do yourself. The script itself changes nothing. The instructions include a warning about the HAProxy syntax check it runs, and how to run reviews safely. |
| `rtd-review-INSTRUCTIONS.md` | Everything you need to use the script: who it's for, setup, how to run it, how to read the output, its limits, and how to check it still works after a change. |
| `rtd-review-failure-catalogue.md` | Reference material. Each entry explains one kind of failure: its symptom, cause, fix, and how to detect it. |
| `rtd-review-USAGE.md` | This file. It explains what the other three are for. |

## Use them in this order

1. **Read `rtd-review-INSTRUCTIONS.md` once, all the way through, before your first review.** The script's output assumes you know what its checks mean and what it can't see.
2. **Run `rtd-review.py` for each review**, as the instructions describe.
3. **Look up a failure in `rtd-review-failure-catalogue.md`** when you need to understand it. Each
   finding the script reports cites a catalogue entry as `#n`. You don't need to read the catalogue
   end to end.
4. **Go back to the instructions** when a result is unclear, or before you change the script.

You don't need to keep this file open. It only tells you what's in the kit.

## Get the kit from the repository

All four files live in the repository you got this file from. Clone it, and run `git pull` before
each review session. Don't pass copies of the files around.

The four files depend on each other. The instructions describe the script's exact behaviour,
including its check IDs and exit codes, and the script's findings cite catalogue entries by number.
A copied file, or an older copy, stops matching the others. People then follow steps the script no
longer takes, or look up entries that don't exist.

Running `python3 rtd-review.py --help` also points to the instructions file.
