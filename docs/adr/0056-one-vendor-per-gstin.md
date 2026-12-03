# ADR 0056 — One Vendor per GSTIN; Expense Vendors only from a trusted GSTIN

**Status:** Accepted · 2026-12-03 (owner grilling) · Spec #1812

Every expense invoice now names its Vendor, found by the supplier GSTIN on the bill. Most of those suppliers are
shops the company never orders from, so the app creates them itself, as a new Vendor type, the **Expense Vendor**.
A Vendor created from a misread GSTIN would be wrong in a way nobody sees, and two Vendors with one GSTIN would split
one supplier's bills and GST credit in two.

We decided:

1. **One GSTIN names one Vendor, of any type.** The database holds it: a unique rule on the GSTIN in its normal form
   (upper case, spaces removed), over every Vendor that has one (#1815). The Vendor save refuses a GSTIN another
   Vendor holds, and so do the Add and Edit Vendor forms. A bill whose GSTIN an ordinary Vendor holds links to that
   Vendor; no Expense Vendor is made beside it.
2. **A GSTIN is used only when it can be right.** It must be 15 characters with a correct GSTIN check digit, and must
   not be one of the company's own GSTINs (the Project GST records), so a reader that swapped supplier and receiver
   does not make the company its own Vendor. Anything else links and creates nothing.
3. **An Expense Vendor is created only from a trusted GSTIN:** a bill that read **Matched**, a person's approval or
   confirm of a bill, or a Porter Invoice from its statement. It is named with that trusted supplier name, and none is
   created when the name is blank. A bill that did not read Matched links a Vendor that already holds its GSTIN, and
   otherwise keeps its supplier name and GSTIN and waits for a person.
4. **A race ends on one Vendor, with no error.** Two bills with the same new GSTIN read at once: the second create
   loses to the unique rule and links the Vendor that won. One module, `services/vendor_by_gstin`, holds this rule
   for every caller (the bill reader, approval and confirm, the Porter invoice check, the backfill). It creates an
   Expense Vendor in a short committed transaction of its own, because at REPEATABLE READ a caller's transaction can
   neither see a Vendor committed after it began nor take the next `VEN-Expense-` number after another did.
5. **A person's GSTIN is the last word (#1820).** Approve and Confirm re-match the bill by the GSTIN the person gave:
   a Vendor linked from an earlier read is replaced, and a bill they left with no GSTIN has no Vendor; no later
   reading links it by the GSTIN it read. Whenever a Vendor comes to hold a GSTIN (created, or its GSTIN edited), the
   bills waiting with it and no Vendor link to it, from the Vendors `on_update` hook, so every write path does it.
   A promotion (#1821) keeps the Expense Vendor's GSTIN, so it links nothing new: the bills with that GSTIN were
   linked when the Expense Vendor was created.
6. **The app never deletes a Vendor.** An Expense Vendor no bill links any more (after a re-match) is listed for a
   person to remove.

Marketplace bills (Amazon, Flipkart) name the seller as the supplier, and the reader is told to read the seller's
GSTIN, so each seller gets its own Expense Vendor.
