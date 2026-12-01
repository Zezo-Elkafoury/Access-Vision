# Limits

What this tool deliberately does not claim.

Expanded at C07 (report) and C13 (eval). Current state:

- Automated rules catch a minority of WCAG failures. This tool measures its own
  recall against a labelled corpus rather than asserting a number.
- AI findings are provisional until a human confirms them. They are kept in a
  separate table, rendered separately, and never gate CI by default.
- No screen-reader emulation. Keyboard and accessible-name checks are
  programmatic approximations, not a substitute for testing with a real screen
  reader.
- No compliance certification. Output of this tool is not a VPAT, an ACR, or
  legal advice.
- Scans are limited to sites the operator owns or is authorised to test.
