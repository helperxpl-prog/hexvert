# Legal documents

| File | What it is |
|---|---|
| `settings.ini` | Decides which licence applies to the builds, and holds the contact address and the country |
| `TERMS.md` | Hexvert's own licence and terms of use for the paid app. **Not in force** while `edition = free` |
| `PRIVACY.md` | The privacy notice. Goes into every build |
| `THIRD_PARTY_NOTICES.txt` | Software by others in Hexvert, with licence texts. Each build writes its own list from what it really contains |
| `texts/` | Licence texts the list needs |

## Changing from the free to the paid licence

Set `edition = paid` in `settings.ini`. That is the only step. All builds then show and carry `TERMS.md` in place of `LICENSE`. They never carry both.

Before doing that: Hexvert is based on the "Mark" assistant by FatihMakes, which is under CC BY-NC 4.0 and may not be used commercially. The setting changes only what the builds say, not what is allowed. Get FatihMakes' permission in writing, or have a lawyer confirm that Hexvert may be sold. A lawyer should also read `TERMS.md` and `PRIVACY.md`, and settle these points:

- whether the seller's legal name and postal address have to appear, since helperXpl is a user name;
- which courts in India should be named (the terms name none);
- what customers in other countries, such as the EU and the UK, must be told or given;
- the choices made in the terms: one payment without subscription, one licence per person, 14 days to get the money back, no use under 18, liability up to the price paid.

Versions that were already published under CC BY-NC 4.0 stay under it for everyone who has them. The file `LICENSE` in the main folder describes the published source code; `settings.ini` does not change it.

## Rights that are not clear

- `config/tux_icon.png`: where this picture comes from is not known. The penguin Tux is by Larry Ewing, who allows its use when he and The GIMP are named; the notices do that.
- The voices of the Edge engine use a Microsoft service that has no published permission for use in other apps, paid ones in particular.
- `config/face_recognition_sface_2021dec.onnx` is under Apache 2.0, but its authors do not say which pictures it was trained with.

To renew the list by hand: `python scripts/legal_files.py --list`
