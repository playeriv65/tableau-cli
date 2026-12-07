# tabui:close-workbook (refused; no grouped command for close, open or quit)

## Use
File > Close. There is no grouped command for close, open or quit, and `run` refuses them.

## Arguments that worked
- None. Not run: the session is one workbook in one Tableau process.

## Preconditions
- None.

## Traps
- Closing leaves the session with no workbook: every grouped command, read and the bridge's sheet resolution then fail, and
  the session must be restarted from replica/session.py. Quit ends Tableau itself.
- Open (open-bookmark, open-public, new-workbook, ...) replaces the workbook the session was built on, so the
  guards on save and export no longer describe it. A session opens its workbook at start (session.py).
- Attaching a data file to the open workbook is not "open": see tabui:data-catalog-connect-to-file.

## Example
    (none: restart the session instead)
