# Nirmaan Stack — Domain Glossary

A shared glossary of domain terms. Definitions only — no implementation details.

## Project lifecycle & tendering

- **Tendering status** — A Project's bid outcome: *Tendering* (still being bid for), *Won* (awarded), *Lost* or *Merged*. It is one of a project's two status fields; the other is its execution **Status**. A project entered directly as a real job starts at *Won*. *Won* is permanent and never changes back, whatever happens to the project's execution afterwards. *Lost* is reached only from *Tendering*. (ADR-0001 v3.)

- **Status (execution)** — The execution stage of a Won project: *Won*, *WIP*, *Completed*, *Halted*, *Handover*, *CEO Hold*. It is blank while the project is Tendering or Lost. *Won* replaces the former *Created* as the first stage; *Created* is retired. *Avoid*: "Status" for the bid outcome, which is the **Tendering status**.

- **Tendering (project)** — A project whose Tendering status is *Tendering*: a stub entered while the job is still being bid for. It carries only minimal information (Project Name, City, State, optional Customer); it has no Address, work packages, team, or timeline, and is excluded from all operational work (procurement, payment, invoices, design, etc.). It is not selectable in any operational project picker.

- **Won (project)** — A project whose Tendering status is *Won*: a real/awarded job carrying the full set of project information. It is reached either by entering a real project directly or by converting a Tendering project. Its execution Status starts at *Won* and moves on to *WIP* and beyond, but the project stays Won as a bid throughout. Every project that existed before tendering was introduced (formerly *Created*) is Won.

- **Convert to Won** — The one-way action that turns a *Tendering* project into a *Won* project by completing all the information a real project requires. Its Tendering status moves *Tendering* → *Won*, and its execution Status starts at *Won*. It updates the existing project in place — its identity is preserved — and does not create a new project. There is no reverse action.

- **Selected BoQ** — a BoQ of a Won project that belongs to the job's live scope: one picked at **Convert to Won**, one an Admin added after the project was Won, or one an Admin later marked Selected. Once a project is Won, only its Selected BoQs can be edited by anyone other than an Admin. A BoQ stays Selected however much it is edited; only an Admin moves it back to Draft. More than one BoQ, and more than one version of the same BoQ, can be Selected at once. *Avoid*: approved BoQ, awarded BoQ, active BoQ, current version; and "selected" for a ticked box in a list, which is *checked*. (Owner, 2026-10-21.)

- **Merge BoQs / Merged (project)** — moving every BoQ of a *Tendering* project into a *Won* project, because the tender was won as part of that job: from the Tendering project's overview into an existing Won project, or in the Convert to Won / Create project wizard into the project being made. Each BoQ is ticked or not: ticked ones become **Selected BoQs**, the rest Draft (**Other BoQs**). The Tendering project becomes *Merged*: closed, pointing at the Won project it went into. **Undo merge** moves exactly those BoQs back as Draft and returns the project to *Tendering*. A project is merged into one Won project at a time; a Won project can receive many merges. Anyone who can create projects may merge and undo. *Avoid*: combine, attach, transfer BoQs. (Owner, 2026-10-21; ADR-0038.)

- **Other BoQs** — every BoQ of a Won project that is not a **Selected BoQ**. Everyone can see and open them, but only an Admin can edit them or mark them Selected. *Avoid*: superseded, rejected, archived BoQs. (Owner, 2026-10-21.)

## Procurement pricing & loss

- **Benchmark (item)** — The reference amount a selected vendor quote is judged against for a single item. It is the *Target Amount* (a discounted target/benchmark rate applied to the item's quantity) when a target rate exists for that item, otherwise the *Lowest Quoted* amount (L1 — the cheapest quote received for that item in the current RFQ round). Target takes priority over L1.

- **Savings / Loss** — The signed gap between an item's Benchmark and the amount of the selected vendor quote. A positive gap is a *Saving* (the chosen quote beats the Benchmark); a negative gap is a *Loss* (the chosen quote costs more than the Benchmark). It is not a financial loss booked anywhere — it is a procurement variance against the Benchmark.

- **Loss %** — The size of a Loss expressed as a percentage of the Benchmark. It is zero when there is a Saving or no Benchmark.

- **Loss Justification** — The written reason a Procurement Executive must give for any item whose Loss % exceeds 10%. It is captured when vendor quotes are sent for approval and shown read-only to approvers; an item that needs one cannot be approved until it is present. It applies on both the Procurement Request and the Sent Back approval paths.
## BoQ review — structural decisions & AI assist

- **Structural decision (of a Review Row)** — a row's *classification* (preamble / line item / note / spacer / subtotal marker / header repeat) and its *parent*. This is the only thing the AI assist and the reviewer change; quantities, rates, amounts and descriptions are out of scope. A **merged row**'s structural decision is fixed by its merge, and neither can change it.

- **Source (of a row's structural decision)** — where a Review Row's in-force structural decision came from. Exactly one Source per row at a time: *Parser* (the deterministic local parser, the default), *Claude*, *Gemini*, or *Manual* (a custom decision the reviewer typed). The reviewer may replace the Parser decision with any other Source, per row.

- **AI suggestion / second opinion** — an advisory structural decision produced by an LLM provider (*Claude* or *Gemini*) for a row. A suggestion is *not in force* until the reviewer **accepts** it; an un-accepted suggestion never affects the committed BoQ.

- **Accept (a suggestion)** — the reviewer's act of adopting a provider's suggestion as the row's structural decision. An accepted decision is **sticky**: it is frozen at accept-time and does not change if the provider's AI pass is re-run — it only changes by a manual edit or by **revert**. A row has **at most one** accepted Source at a time: accepting a different Source (or making a manual edit) on an already-accepted row first reverts the standing acceptance, then applies the new one — so the row's Source is never ambiguous.

- **Revert (an acceptance)** — undoing an accept, restoring the row (and any children the accept moved) to its **baseline**: the state *before any* acceptance — *Parser*, or a prior *Manual* edit if one preceded. Revert never rewinds to a previously-accepted provider. Available only until the row is edited again or the sheet is finalized.

- **Provider** — an LLM backend that produces AI suggestions. Two exist: *Claude* (Anthropic; a **corrector** — it sees the parser's verdict and returns only the rows it would change) and *Gemini* (Google; an **independent second opinion** — it never sees the parser's verdict and re-classifies every row from raw facts).

- **AI check (of a parsed sheet)** — the *Claude* provider's AI pass over one sheet that a parse started (or a
  person started by hand): one background operation per sheet, shown on the hub's sheet card and the sheet's review
  screen as waiting, checking, then its counts. A failed or lost check never undoes the parse. *Avoid*: AI status,
  Claude job. (Spec #1654, #1668.)

- **Superseded (AI check)** — the end of an AI check whose sheet was parsed again after the check was started:
  its answers belong to a sheet that no longer exists, so they are thrown away and nothing is written. It is not
  a failure, and a newer check of the sheet, if one is running, carries on. *Avoid*: stopped (a check the health
  check had already failed), cancelled. (#1795.)

- **Assignable classification** — the subset of classifications a human (or an accepted suggestion) may *set* on a row: *line item*, *preamble*, *note*, *spacer*. *Subtotal marker* and *header repeat* are **detection-only** — the parser (or a Provider) may *detect* them and they display as such, but they cannot be hand-assigned or accepted onto a row. A Provider suggestion of a detection-only class is informational, never acceptable.

## Vendor credit & adjustment application

- **Overpaid credit (of a PO)** — money already paid on a Purchase Order beyond its current (revised) value, held on that PO's adjustment as a negative balance. It is real, reusable credit — not a written-off loss.

- **Vendor adjustment credit** — the total overpaid credit a *Vendor* holds across all of its Purchase Orders (the sum of each PO's overpaid credit). It is scoped to the **Vendor** and spans **Projects**: credit earned on a PO in one project may be applied to a PO in another, provided the Vendor is the same.

- **Apply credit** — moving overpaid credit onto a PO that still owes money, reducing what that PO owes. The PO giving up credit is the **source**; the PO receiving it is the **destination**. Source and destination must share the same Vendor; they need not share a Project. Recorded as a *Return* payment on the source and a *Credit* term on the destination (the money nets to zero across the two).

- **Credit push ("Adjust Payments")** — resolving a PO's *own* overpaid credit from that PO: sending it to other POs, writing it off (ad-hoc), or recording a vendor refund. Initiated from the overpaid (source) PO.

- **Credit pull ("Apply to this PO")** — applying a Vendor's overpaid credit (held on its *other* POs) into the PO currently being viewed, which is the destination. Push and pull are two directions of the same *Apply credit* operation.
## BoQ sheet parsing configuration

- **Header row** — the single primary header row a reviewer declares for a sheet (Section 1). The **data region begins on the very next row** (`header_row + 1`). A *second* header tier sitting **above** the header row (e.g. a merged group row) is named via the "Top header row" control and is read only for area/column names — it is excluded from data by virtue of being above the header row. Extra header tiers sitting **below** the header row (a rate-split sub-label row, area-tier rows like floors/towers) are **not** auto-excluded; the reviewer removes them with *manual excluded rows*.

- **First data row** — the first row of actual data: `header_row + 1`, advanced past any *manual excluded rows* that immediately follow the header. The honest answer to "where does data start". It **replaces** the old `header_row + header_row_count` estimate, which wrongly assumed any extra header rows always sit *below* the header row (they sit *above* it, per the "Top header row" control + the parser's area-detection — only the old skip logic disagreed; see [[adr-data-starts-next-row]]).

- **Data region** — every row at or after the first data row that is not a manual excluded row. Individual rows in the data region may still be *classified* as spacer / subtotal marker / header-repeat by the parser — that is classification (a reversible label on a kept row), not exclusion.

- **Merged row** — a row in the data region that sits below the top of a **vertical** merge (two or more rows) the client's workbook draws over the row's Unit, Qty (single or per area), Rate or Amount cell. Under a merge that covers no Rate or Amount cell of the row (only Unit or Qty, say), a row that holds a Qty or Rate of its own in a cell no merge covers is not a merged row: it is priced on its own, and its covered cells stay blank, never the top row's figure (owner, 2026-11-28). A merged row belongs to that merge's **top row**; under two merges with different tops (a Rate merge inside a group Unit merge, say) it belongs to the nearer top, or to the row that top itself belongs to. It carries no Unit, Qty, Rate or Amount in a cell the merge covers. A Qty in a cell no merge covers is the client's own: every screen and the sheet viewer's .xlsx show it, read-only, and no amount is taken from it (owner, 2026-11-28). It keeps its own Description and Sl No. It is a Note under its top row, even when it has its own Sl No and whatever type the top row has, unless the top row is a Spacer or a header repeat, when it takes a Note's usual parent; a merged row with no content at all is a Spacer. The review screen raises no flag on it, since its merge sets its type and parent (owner, 2026-11-28). No reviewer, AI suggestion or revision carry changes that, and it takes no review edit at all, neither to a cell nor a review remark, though a BoQ committed before this rule keeps the types it was committed with. The client's merges alone decide it: no reviewer marks or unmarks one. A merge over only Description, Sl No or Make/Model, a one-row merge across columns (Rate and Amount, say), and a merge in the header rows make no merged row. A template made from a BoQ keeps its merged rows, and so does a *template-origin BoQ* made from that template; in either, a merged row whose top row is removed (or left out of the template) becomes an ordinary row. *Avoid*: covered row, child row, continuation row (a *child* is a hierarchy term). (Owner, 2026-11-26, 2026-11-27 and 2026-11-28; spec #1773.)

- **Merged item** — one item whose Unit, Qty, Rate or Amount cells the client merged down several rows: its top row plus every merged row below it. It is priced once, on its top row: rate suggestions and historical matching read, offer and target the top row only, and a suggestion run that names a merged row is refused. It takes one category, also on its top row: a merged row cannot be given a category, a classify run skips it (as a *merged row*), and it never counts as a row still needing a category, so a sheet's category gate opens once every other row has one. A carry (copying rates forward from an earlier version of the sheet, or carrying from the original into a revision) lands nothing on a merged row of the version it writes to, neither a rate nor a cost, category, remark, colour or dismissal, and reports each one it leaves behind as skipped because the row is merged; a merged row is never among a revision's rows that need a new value. A revision's merged rows are the ones its own workbook merges, whatever the original's were. *Avoid*: merged group, merged block.

- **Merged-row lock** — nothing can be entered on a merged row in the pricing editor, by any path and even under **Price any row**: not its rate, category, BCS cost, remark or colour, a Looks OK on its review entries, or a choice between the document's and the formula's amount. All of them belong to its top row, and a refusal names that row. A merged row is never a **priceable line**. The lock adds nothing to BCS cost entry on any other row. *Avoid*: merged-row block, read-only row (a whole sheet can be read-only for other reasons). (Inputs beyond the rate: #1781.)

- **Priceable line** — a committed row the pricing editor expects a rate on: a Line Item or Preamble with a quantity in at least one area that has a rate column, and not a merged row. The priced count, the needs-rate flags, the unpriced view and the Summary are taken over priceable lines. *Avoid*: rate-editable row (a wider set: every Line Item can take a rate, and **Price any row** opens more).

- **Price any row** — the per-sheet override that lets a rate be typed on a row whose type or quantity would not otherwise take one. It never opens a row past the formula gate, the category gate or the **merged-row lock**. *Avoid*: priceability override (in prose).

- **Copied cells** — a Qty, Rate or Amount of a row under a client's merge that holds the merge's top row's value only because the parser copied it down; the client never wrote it on that row. Usually the row is a **merged row**; it can also be a row its own Qty or Rate keeps from being one, whose merged-over Qty (per area, say) would otherwise count the top row's figure again. A committed BoQ parsed since merged rows were known, or one through its **merged-row marking**, keeps no copied cells: they are blank. A value the client wrote in an unmerged cell of the row, or one a person typed, is not a copied cell. *Avoid*: duplicate values, inherited values.

- **Dormant value** — a value a person stored on a row (a rate, a BCS cost, a category, a remark, a colour) before that row was known to be a **merged row**. It is kept as it was, never deleted, but it no longer counts: no screen shows it (the pricing editor and the sheet viewer alike), counts and totals skip it, and no download writes it, the sheet viewer's .xlsx included (owner, 2026-11-28). *Avoid*: orphan value, stale value, cleared value (nothing was cleared).

- **Merged-row marking** — the one pass, run in the background after the upgrade, that gives each upload-origin BoQ committed before merged rows were known its **merged rows** and blanks the **copied cells** under the client's merges, reading only the merges the client drew. A value a person typed over a copied cell stays and is reported; nothing else a person entered changes, so their values on those rows become **dormant values**. A template-origin BoQ, or one whose workbook cannot be read, is left as it was and reported. It also takes the mark off a row an earlier rule marked that holds its own Qty or Rate outside a merge over no Rate or Amount cell, and reports it; the figures that mark blanked stay blank. *Avoid*: rescan, re-parse (no workbook is parsed again). (Owner, 2026-11-27 and 2026-11-28; #1778, #1790.)

- **Area structure** — the mapping of a spreadsheet column to the project area it measures (e.g. column G → "7th floor / T-1"). It is carried by the sheet's *area names* (Section 2) + *column→area mapping* (Section 3), authored by the reviewer. It is **separate** from the header declaration: it is never auto-derived from the area-tier rows.

- **Excluded rows (manual)** — rows the reviewer explicitly removes from the data region *in addition to* the header row, expressed as a list of **skip definitions**. Each skip definition is either a **single row** (one row number) or a **row range** (a start row + an end row, inclusive). This is the primary tool for the two cases the single header row can't cover: extra header tiers *below* the header row (rate splits, area tiers), and a column-header that *repeats mid-sheet* or a stray banner between data rows. They exclude *by position* (not by classification), anywhere in the sheet.

## Expense workflow & settlement

- **Expense Request** — the one way a person raises an expense: every Expense raised in the app starts as one, whoever raises it. Screens call it simply an *Expense*. It is **not money**: it appears in no financial figure. A **Reviewer** decides it, unless its raiser **records without review**, in which case it is *approved on submit*. **Approval is what creates the actual Expense** — one only, either a Project Expense or a Non-Project Expense, depending on whether a project was named. From then on the request always shows its Expense's current status, as a **mirror**: the Expense is what gets approved and paid, and the request follows it, including a rejection or an undone payment. An invoice added to the request is copied onto its Expense. Deleting that Expense deletes the request with it. Rejection by a Reviewer is final and must carry a reason. (Owner, 2026-10-19: one door for every raiser.)

- **Reviewer** — the person who decides an Expense Request. An Admin may decide any request; HR and Accounts may decide a Project Manager's. Nobody may decide their own request. A request raised by someone who **records without review** has no Reviewer. (Owner, 2026-10-19.)

- **Records without review** — the role profiles whose Expense Requests are approved on submit, with no Reviewer. Admin always records without review; the others are chosen by Admin, only from profiles allowed to raise at least one expense type. It skips the Reviewer, never the amount rule: an HR raiser's ₹40,000 expense still waits for an Admin. Such a request is marked *Approved on submit (no review)*. *Avoid*: trusted recorder, direct access, skip list. (Owner, 2026-10-19.)

- **Expense type** — what an Expense was spent on (Office Rent, Travel Expenses (Bus), Petty Cash …). Admin keeps the list in **Packages Settings → Expense Packages**. Each type says which ledgers it may be recorded on — Project Expenses, Non-Project Expenses, or both — who may raise it, its **Request form**, and whether its **Expense payee** is asked. These belong to each site and Admin may change them at any time: no type is a project or a non-project type for good (Travel Expenses (Bus) began non-project only and is on both ledgers on some sites). *Avoid*: category (removed 2026-10-27). (Owner, 2026-11-02: the list is no longer shipped with the app; #1677.)

- **Request form (source format)** — the extra questions a particular expense type asks. Hotel and accommodation ask for the occupant, the property and the rent period; travel asks where and when. Most types ask nothing extra and use the plain form — that is normal, not a gap. Set up in **Packages Settings → Expense Packages**. When a request is approved, its answers are written onto the created Expense in readable form, so the accountant sees them where they already look.

- **Expense** — a cost recorded outside the Purchase Order / Service Request flow. Two kinds: a **Project Expense** (attributed to a specific Project; labelled "Misc Project Expense" in the UI) and a **Non-Project Expense** (company-wide, not tied to any Project). Both share the same three-stage approval lifecycle and are entered and managed together in one **Expense** area.

- **Direct Expense** — an Expense recorded straight from the Add Expense dialogs, with no Expense Request behind it. Its raiser is whoever recorded it, and it names its **Expense payee** the way a request does. *Avoid*: manual expense, new expense. (Owner, 2026-10-16.) **Retired 2026-10-19:** no new ones are recorded; every expense raised in the app now starts as an **Expense Request**. The term still names the older Expenses recorded that way. An Expense with no request behind it now comes only from an import or a PO adjustment.

- **Expense and Payment status** — the single field describing where an Expense or a Project Payment sits in its lifecycle. It advances in one direction: *Requested* → *CEO Pending* → *Approved* → *Reconciliation Pending* → *Paid*, with *Rejected* as the one way out. A record holds exactly one at a time. Not every record meets every step: only a payment above the CEO's threshold waits at *CEO Pending*, and a small Expense is auto-approved straight to *Approved*.
  - **Requested** — entered, awaiting approval; not yet sanctioned and no cash has gone out.
  - **CEO Pending** — approved by the team and waiting for the CEO, who may approve it in full or approve part of it and leave the balance here.
  - **Approved** — sanctioned to spend, but the money has **not** yet left. A staging state, not settled spend.
  - **Reconciliation Pending** — an Accountant has pressed **Mark as Done** (or it is a **Cheque payment**, which arrives here on its own the moment it is approved): the money has gone out of the bank, and the record is now waiting to be matched against the bank line that paid it. An Expense also waits here while the bank lines linked to it so far — its **linked total** — add up to less than its amount, which is how a run that left the bank as many transfers settles one Expense; it becomes *Paid* only once the linked total reaches the amount. Still not settled spend — the money is gone but nothing has proved it yet.
  - **Paid** — the cash has gone out **and** every bank line that paid it has been matched to it — one line for most records, and for an Expense as many as the run took — or somebody marked it reconciled by hand. The **final** state and the **only** one that counts as real spend.
  - **Rejected** — refused. It counts toward nothing, and re-approving it from here withholds Work Order tax as a first approval does. A PO or Work Order payment rejected from 2026-11-12 carries its **Rejection reason**.

- **Rejection reason** — why a PO or Work Order payment was rejected, saved on the payment itself and shown wherever the payment is listed as *Rejected*: the Reason column of All Payments and Payment Raised By Me, the Rejected view of Payment Raised By Me, and the PO or Work Order page under the payment (one line, the whole reason on hover). Every reject asks for one: a single reject, a bulk reject and a cheque's reject, at the L1 and the CEO step alike; the **30-day rule** writes its own. It is also written on the payment's timeline as "Rejected: …". A payment rejected before 2026-11-12 has none and shows "—". An Expense keeps its reason on its timeline only. *Avoid*: reject note, remarks. (Owner, 2026-11-12.)

- **30-day rule** — every night at 02:00 (India time) an Online PO or Work Order payment still *Requested* or *CEO Pending* more than 30 days after it was requested is *Rejected* by the system, with the reason "System rejected: Request is older than 30 days and was not approved." The request date is when the payment was raised. A Cheque payment, a payment on a live Payment cheque and a payment on a project under CEO Hold are left alone, as is anything already *Approved* or later, and every Expense. A rejected payment comes back only by deleting it and requesting the term again, which starts a fresh 30 days. *Avoid*: auto-expiry, stale cancel. (Owner, 2026-11-12.)

- **Mark as Done** — the Accountant's action that moves a record from *Approved* to *Reconciliation Pending*, meaning "the money has left the bank". It is the step that makes a record visible to Bulk Import: from 2026-09-16 the import settles a record only from *Reconciliation Pending*, never from *Approved*. A record still sitting at *Approved* cannot be matched to a bank line, and the import says so by name — "mark it as done first" — rather than refusing without explanation. *Avoid*: marking it paid, settling it. (2026-09-16, #1289.)

- **Mode of Payment** — how a Project Payment is paid: **Online** or **Cheque**. Chosen when a PO or Work Order payment is requested (a Work Order payment was always Online from 2026-10-16 until 2026-11-30). From 2026-10-20 a payment is Cheque only when it is requested that way on its PO or Work Order; an Online payment is never moved onto a Cheque. A Cheque payment whose Cheque is *Cancelled* is *Rejected* with it, not switched back to Online (owner, 2026-10-16). A payment whose mode is Cheque always has a Cheque linked. Every payment raised before 2026-09-19 is Online. *Avoid*: payment type (that is the PO payment term's own field — Advance, Credit, …). (Owner, 2026-10-13.)

- **Cheque payment** — a PO's or Work Order's Project Payment requested with a cheque's number and date (Work Orders were never paid by cheque from 2026-10-16 until 2026-11-30). A Work Order cheque is written for what the request leaves the vendor after TDS — ₹30,000 at 2% is a ₹29,400 cheque — and its approval withholds exactly what the cheque left off (₹600), so the payment becomes the cheque's amount, whatever the vendor's TDS % is by then. The cheque is already written, so there is nothing for an Accountant to pay: it is approved like an online payment, passing **through** *Approved*, and is then moved straight to *Reconciliation Pending* without a **Mark as Done**. It draws on exactly one **Payment cheque**, through one of that Cheque's lines. From 2026-10-20 a new Cheque carries exactly one payment, made with it on the PO page; an older Cheque may carry several. The payments on one Cheque are approved together or rejected together, never one without the others, and the **Cheque's total** decides which approvals they need. It is approved in full or rejected, never part-approved or re-amounted. It is never put on hold and never reverted to *Approved*: cancelling its Cheque is the way back. It is cleared by reconciling against the cheque number — no bank receipt is needed. It becomes *Paid* only when its Cheque is cleared by an imported bank-statement line, together with every other payment on that Cheque; it is never paid on its own, by a match made by hand or by editing the payment, and a *Paid* one is never set back. This holds for the payments on an **Old-type cheque** too. (Owner, 2026-09-19; approved as one Cheque, PO only, 2026-10-16; one payment per new Cheque 2026-10-20; paid only with its Cheque 2026-10-23; Work Orders again, TDS from the cheque, 2026-11-30.)

- **Cheque** — one paper cheque the company writes, recorded on its own with a photo of it. It is identified by the name of the bank it is drawn on together with its cheque number (the first six digits of the magnetic strip at its foot); no two cheques share both. It is made out to one payee: a **Payee**, or a name typed in when whoever is paid has no Payee (no bank account on record). Every Cheque is of one **Cheque type**: a **Payment cheque** or a **Security Deposit cheque**. Each change of its status records who made it. A Cheque never pays an Expense. *Avoid*: cheque document, cheque payment (that is the Project Payment that draws on it). (Owner, 2026-10-12; revised 2026-10-13; payee made a Payee 2026-10-14; types and Pending 2026-10-16.)

- **Payment cheque** — a **Cheque** the bank will cash, paying one or more **Cheque payments** listed as its **Cheque lines**. It is drawn on ICICI Bank, the only bank whose statement can clear it. It is **Approval Pending** while its payments wait for approval, **Issued** once they are approved, **Cleared** once the bank has paid it, and **Cancelled** when it is torn up, stopped or bounced. It needs no approval of its own: it is approved, or rejected, through its payments, all of them together. Its lines change only while it is Approval Pending, and its payments can be approved only once every line names its payment. Cancelling it rejects every payment on it. A cheque with a line already *Paid* cannot be cancelled: the money has left the bank. It becomes Cleared, and its payments *Paid*, only when a bank-statement line with its cheque number and amount is imported; nobody clears a cheque by hand. The import clears it whatever its status was: payments still waiting are approved by the import, and payments rejected with a Cancelled cheque become *Paid*, the cheque's history saying it was cancelled but the bank paid it. Every line on it is paid in full. A cheque recorded before 2026-10-16 that pays Expenses, has no lines or is made out to a typed name is an **Old-type cheque**: it is drawn on ICICI Bank like any other, it is kept as it is, is cleared by the import like any other and may still be cancelled by hand, but no new one like it is made. *Avoid*: Pending (say Approval Pending), cheque payment (that is the Project Payment), encashable cheque. (Owner, 2026-10-16; Approval Pending and import-only clearing 2026-10-20; no cancel once a line is Paid 2026-10-22.)

- **Security Deposit cheque** — a **Cheque** handed over as a guarantee, which nobody expects the bank to cash. It is made out to a Vendor or a typed name, pays no Project Payment, and may name the POs and Work Orders it secures. It is **Issued** from the moment it is recorded, on the issue date typed for it, and **Cancelled** when it comes back or is torn up, with a note saying why. Bank-statement lines are never matched to it. *Avoid*: security cheque, SD cheque, guarantee cheque. (Owner, 2026-10-16; Work Orders dropped 2026-10-20, allowed again 2026-10-30.)

- **Issue date** — the day a **Cheque** became *Issued*: for a **Payment cheque**, the day its payments reached *Approved*; for a **Security Deposit cheque**, the day it was handed over. *Avoid*: approval date (that is the payment's own). (Owner, 2026-10-16.)

- **Cheque/Payment date** — one date on a **Cheque** that changes meaning once. Until the cheque is *Cleared* it is the date written on the paper, which may be later than the day the cheque was handed over. When a bank-statement line clears a **Payment cheque**, it becomes the day the bank paid it, and the paper date is not kept on the Cheque. That day is also the payment date of every payment on it. A **Security Deposit cheque** is never cleared, so its date is always the paper date, and it may have none: a deposit is often handed over undated. A Payment cheque always has one. It is not the **Issue date**. *Avoid*: cheque date, clearance date (two names for what is now one date). (Owner, 2026-10-20; may be blank on a Security Deposit cheque, 2026-11-30.)

- **Cheque line** — one thing a **Cheque** pays, and the amount it pays for it: a **PO** of the cheque's Vendor, in a project, with the Project Payment drawn for it if there is one yet. Work Order payments and Expenses are never on a Cheque. A Cheque's lines may span projects. A payment sits on at most one Cheque that is not *Cancelled*. *Avoid*: cheque item, allocation. (Owner, 2026-10-13; expense lines dropped 2026-10-16.)

- **Ad-hoc cheque** — a **Cheque** with no lines, recorded with a description of what it pays for (rent, a deposit, …). *Avoid*: manual cheque, other cheque. (Owner, 2026-10-13.)

- **Raiser's own step** — an approval step the person raising a payment or expense already holds is not asked of them again. An **L1 approver** (the Admin profile, or `Administrator`) raising one between ₹15,000 and ₹50,000 lands it at *Approved*; above ₹50,000 it lands at *CEO Pending* with L1 already done. The **CEO** raising one lands it at *Approved* at any amount. Everyone else follows the plain amount rule. For an Expense the raiser is whoever raised its **Expense Request**, never the reviewer who approved that request. But when an L1 approver is that **Reviewer**, the review itself is the L1 step, so the Expense lands as it would for an L1 raiser; an HR or Accounts review is not. Accountants are not L1 for this rule. (Reviewer as L1: owner, 2026-10-19.) Applies to PO payments, Work Order payments, Project Expenses and Non-Project Expenses. (Owner, 2026-09-21.)

- **Revert to Approved** — sending a Project Payment at *Reconciliation Pending* back to *Approved*, meaning "it was marked done by mistake". From *Approved* it can be marked done again or deleted. It is refused while a bank line is matched to the payment. Admin, Accountant and Accountant Lead only. (Owner, 2026-09-21.)

- **Editing a record by status** — a PO or Work Order payment cannot be edited in the app at any status; the only correction is *Revert to Approved*. An Expense, once raised, is edited only by Accountant or Accountant Lead, never once *Rejected*; once *Paid*, only Admin and Accountant Lead may change it, and only its description, comment, invoice, project, vendor and type, never its payment details. **For Expenses the server enforces this** on every save, Desk included; its status changes only through the decision call (Owner, 2026-10-20, spec #1494 story 50). For PO and Work Order payments these remain **screen rules only**, with two server locks. A payment whose tax is in a TDS challan can't be deleted, rejected or have its amount changed anywhere, Desk included, and its tax record is locked too; the refusal names the challan. A **Cheque payment**'s status moves into or out of *Paid* only by its Cheque clearing, and a payment in Cheque mode always has its Cheque, except an older one already *Paid* or *Rejected* (Owner, 2026-10-23, ADR-0035 Amendment B). Otherwise a correction can still be made in Desk, and editing a *Paid* payment's amount there recounts its order. A tax record's figures may be corrected in Desk until its tax is in a challan, and each correction recounts the order; its challan and status are set only by Pay TDS. (Owner, 2026-09-21; the challan lock 2026-10-21, #1535.)

- **Payment reference** — what finds a payment, expense, inflow or refund again in the bank's records. A record made or settled from an imported line takes it from that line: a bank-statement line gives its **whole narration** (with the cheque number added on a cheque line), a payout gateway gives its bank reference, and a petty-cash wallet gives its transaction id. Bulk Import shows the reference it will save before anything is saved. *Avoid*: UTR, which names only one kind of reference. (Owner, 2026-10-15.)

- **Settled spend (outflow)** — expense money that has actually left, i.e. an Expense at status *Paid*. **Only** *Paid* Expenses are included in any financial rollup — project outflow, the cashflow gap / CEO-Hold, project Financials totals, the Outflow reports, and the 30-day payment dashboard. *Requested* and *Approved* Expenses are commitments, not settled spend, and are excluded from every such number.
- **Project outflow** — the money that has left for a project: every *Paid* Project Payment on the project, whatever state its order is in now, less the project's *Received* Vendor Refunds, plus its *Paid* Expenses, **plus the TDS on its Paid Work Order payments and the tax recorded on its Paid PO payments** — both the tax withheld from the vendor and the tax the company paid on top — counted on the payment's own date, not the challan's (a challan covers many projects). It counts **cash**, not orders, so money paid against an order later made Inactive or Merged still counts. One figure, used by the project's Financials, the cashflow gap / CEO-Hold and every report that totals a project's outflow. A list of bank cash-outs (the Outflow report, the WO Payment Voucher report) lists payments only and is not this figure; with one project selected, the Outflow report's note walks its list to it (list − refunds + TDS). **It is the only figure a screen calls "outflow"**: every other money-out figure is named for what it counts (*Payments + Paid Expenses*, *Cash Out (30 Days)*, *Paid on Active POs*, …). (Owner, 2026-10-15; TDS added 2026-10-19; PO tax 2026-10-21; the only "outflow" 2026-10-22.)
  *Avoid*: total paid, spend (for this figure); "outflow" for any other figure.

- **Auto-approval (of a small Expense)** — a positive Expense of less than ₹15,000 is created directly at *Approved*, skipping *Requested*. It is an **approval shortcut only** — it makes no claim that the money has been paid, so an auto-approved Expense is still not counted as settled spend until it is separately marked *Paid*. A refund (non-positive amount) or an amount of ₹15,000 or more follows the full *Requested → Approved → Paid* path. (2026-09-04: threshold raised from ₹5,000 to ₹10,000, inclusive. 2026-09-15: raised to ₹15,000 and made exclusive — exactly ₹15,000 needs approval — matching every payment and expense's amount tiers.)

- **Tier (of an Approve Payments row)** — the approvals a payment's or Expense's amount calls for, shown as a chip on Approve Payments and in its export: **AUTO** (above zero and under ₹15,000), **L1** (₹15,000 to ₹50,000, and a refund down to −₹50,000) or **L1+L2** (above ₹50,000, or a refund below −₹50,000). An Expense an import created from a Cashbook or Credit Card Statement line reads **SYSTEM** instead, at any amount, refunds included: it was recorded *Paid* and went through no approval. An Expense a person created by hand from a line the Cashbook import staged counts as the import's. The Tier is only shown; it never decides where a record goes. (Owner, 2026-11-18, #1710.)
  *Avoid*: approval level, for a SYSTEM row (nobody approved it).

- **Office Rent bill** — what a landlord bills for one month's office rent: the **base rent** plus **18% GST** on it. Every landlord is taken to have a GST number, so every Office Rent bill carries GST. The raiser enters the **bill total** (incl. GST); the base rent (the bill ÷ 1.18, to the paisa) and the GST (the bill less the base rent) are worked out from it, so the two always add up to the bill exactly. The landlord is paid the bill total less the *TDS withheld* on the base rent: a bill of ₹1,18,000 is base ₹1,00,000 + GST ₹18,000; the tax is 10% × ₹1,00,000 = ₹10,000; the landlord gets ₹1,18,000 − ₹10,000 = ₹1,08,000. The approvals it needs are decided on the bill total. Office Rent Expenses approved before this existed carry no GST, and Office Rent rows the imports create carry neither GST nor tax. *Avoid*: rent incl. tax, gross rent (for the bill total). (Owner, 2026-11-05, spec #1613.)
- **TDS withheld (on an Office Rent expense)** — rent tax (section 194-I) kept back from the landlord: always **10% of the base rent** of an *Office Rent bill*, never of its GST, whatever its size, and no other expense type. The raiser enters the bill total and is shown, before submitting, the base rent, the GST, what the tax will be and what the landlord gets. The tax is withheld **once, when the Expense is approved from an earlier step**, exactly as for a *Work Order payment* (see *TDS withheld (on a Work Order payment)*), so the approvals it needs are decided on the bill total. From then on the Expense's amount is the **net** (bill less tax) — what leaves the bank — the base rent survives on the tax record and the GST on the Expense; that amount can no longer be changed (except by the few rupees a bank line corrects it by, which leaves the tax as it was), the Expense cannot be deleted once its tax is paid under a challan, and tax withheld is never removed, not even by a rejection. The approvers are shown the bill total, the base rent, the GST, the tax and what the landlord gets. The tax is **not** spend while it is withheld: it counts only once it is paid to the government, as an Expense of its own, so no total counts it twice. That tax is paid to the department under the same challans as Work Order tax, each record naming its section. The raiser names the month and year the rent is for, the office, the landlord and the landlord's PAN, which become part of the Expense's description, and picks the landlord's bank account as who gets paid; the landlord is not a record of its own. An Office Rent Expense without the landlord's name and PAN is not approved until they are given, so no tax is withheld that cannot be filed; and once an Expense is approved, its type cannot be changed to or from Office Rent. Office Rent Expenses approved before this existed carry no tax. *Avoid*: rent deduction, TDS on rent payment. (Owner, 2026-10-20; GST added 2026-11-05, spec #1613.)

## Inflows

- **Project Inflow** — money received from a customer against a specific Project, optionally against one of that Project's invoices. It counts the moment it is recorded; there is no approval step.

- **Non-Project Inflow** — money the company receives that belongs to no Project and no customer. Like a Project Inflow it counts the moment it is recorded (no approval step), and it is never netted against spend. (2026-09-14: introduced; replaces the negative Non-Project Expense "receipt" as the way a bank-statement credit with no project is recorded.)
  *Avoid*: receipt, negative expense.

- **Inflow Type** — the kind of a Non-Project Inflow, exactly one of:
  - **Interest Payout** — interest paid to the company (e.g. on a deposit).
  - **FD Closure** — proceeds of a fixed deposit that was closed.
  - **Loan Received** — a loan disbursed to the company.
  - **Others** — anything else; a description saying what it is is then required.
  A vendor refund is **not** a Non-Project Inflow; it is a *Vendor Refund* (below).

- **Vendor Refund** — money a Vendor sends back to the company against one of its own orders (a Purchase Order, a Work Order, or a Misc. Expense). It lowers that order's paid amount, and it is never an Inflow. It is the **only** record of that money: a PO Adjustment settles part of its balance by pointing at a Vendor Refund, never by recording the money again as a negative payment. A Vendor Refund may exceed the order's current overpayment, because the money can arrive before the revision that explains it. It is *Reconciliation Pending* when it is recorded before its bank line is matched (the vendor says it sent the money), and *Received* once a bank credit line is matched to it; one recorded straight from a bank line starts at *Received*. **Only a Received refund counts**: a Reconciliation Pending one lowers no paid amount and clears no adjustment balance, but it holds back that much of the order's overpaid credit so nothing else spends it. A Reconciliation Pending refund that will never match ends either *Cancelled* (it counts for nothing and holds nothing) or, by an Admin with a stated reason, *Received* with no bank line (it counts, and its bank line may still be matched to it later). A *Cancelled* refund that no bank line was ever matched to may be deleted by an Admin or Procurement; its number is never given to another refund. (2026-09-17: introduced; replaces recording a refund as a Non-Project Inflow of type *Others*. 2026-10-09: made the only record of refunded money. 2026-10-13: a Cancelled refund may be deleted.)
  *Avoid*: refund inflow, negative payment (for a refund), RA Vendor.

- **Transaction direction (of an imported bank row)** — *Inflow* is money received (a bank credit); *Outflow* is money paid (a debit). A row whose source states no direction counts as Outflow. The import screen's own facet labels the same two values *Received* / *Paid*.

- **Total Unreconciled Outflow** — how much bank money has been paid out and still needs reconciling: every imported bank line whose direction is *Outflow* and which still owes somebody a decision, across every import, every source and all time. Shown on the Payments summary card with the number of lines. It excludes lines already settled, lines skipped, and transfers the bank refused, because none of those is outstanding work. It is the same figure Bulk Import shows as *Still open* under *Paid out* with no filters, and the two are never allowed to disagree. It is **not** a 30-day figure and is never added to the 30-day outflow beside it. (2026-09-16.)
  *Avoid*: unmatched outflow, open outflow, unreconciled payments.

- **Already imported (a bank statement line)** — a line of an uploaded statement that the system already holds, from an earlier import or from earlier in the same file: the same transfer with the same bank status, whatever that status is (a line still in flight included). It is **not saved**; the import keeps only a count of how many such lines it left out, and a file holding nothing else is refused. A line that repeats an earlier one with a **different** bank status (e.g. SUCCESS, later REVERSED) is not an exact repeat: it is saved as a skipped line whose reason names both statuses. A line still in flight (e.g. QUEUED) is never the earlier line of such a status change: its later SUCCESS is new work. (2026-10-01, [ADR-0031](docs/adr/0031-already-imported-lines-are-not-saved.md); any status added by Amendment B.)
  *Avoid*: duplicate row, skipped duplicate — an exact repeat is never a row.

- **Already recorded (an imported bank line)** — a line whose money a record already holds, found by that record's *payment reference* appearing in the line within 15 days of it. When the amounts agree within ₹5 the line is a **duplicate**: it is skipped, and nothing can be created or linked from it. When they disagree by more, the money may have been **recorded differently** — one record covering several bank lines, or a mistyped amount — so recording the line asks for confirmation first. A record that another bank line already accounts for is never *recorded differently* for this one: that line explains it whole. A bank branch code (IFSC) inside a reference never identifies the money — thousands of unrelated payers share one. (2026-10-15.)
  *Avoid*: duplicate, for a record whose amount disagrees — that is *recorded differently*, which a person must judge.

- **Statement month (of an imported statement)** — a calendar month that the statement's declared period overlaps; a statement whose period spans two months belongs to both. A statement with no declared period belongs to the month it was uploaded. It is **not** the Bulk Import screen's *Period*, which is when the money on a line moved. (2026-10-14.)
  *Avoid*: period, upload month.

- **Skipped by hand (an imported bank line)** — a line an Admin or Accountant Lead set aside because it has nothing to link, with a typed reason; the Skipped list shows who and when. Every other skipped line is a **system skip** — money already recorded, a transfer the bank refused, a bank-statement exclusion rule, or a repeat of an earlier statement whose bank status has since changed (an exact repeat is not saved at all — see *Already imported*) — so the same money is never recorded twice. Whether a skipped line can later be brought back is decided by its **skip kind** — the reason it was skipped, shown as Skip Type — and not by who skipped it: a hand skip can come back, and so can a line skipped as already recorded or by a bank-statement rule; a line already imported, repeated in the same file, carrying no amount, or refused by the bank never can, and nor can any Cashbook line. (2026-09-15, [ADR-0022](docs/adr/0022-unreconcile-and-unskip.md); what can be brought back amended 2026-09-17 by [Amendment C](docs/adr/0022-unreconcile-and-unskip.md).)
  *Avoid*: manual skip for a system skip a person merely confirmed.

- **Bounced transfer (an imported bank line)** — money that left the bank and was sent back, so the statement shows the same money twice: the transfer going out, and the transfer coming back. The out line is **skipped by hand** with the reason "bounced"; the line coming back is a **system skip** under the bank rule *Failed payment bounced back*. Neither line is linked to any record, and no record's amount is raised to cover it — the money never stayed out, so nothing was spent. Different from a transfer **the bank refused** outright, which never left the account and so appears only once. A bounced **wallet top-up** is different again: when the returning line names one of our wallets (by name or by its IFSC), both the top-up and its return are *Internal Transfers*, not skips. (2026-09-18, [ADR-0027](docs/adr/0027-many-lines-one-expense.md); wallet top-ups 2026-11-06, [ADR-0044](docs/adr/0044-an-internal-move-is-a-record-and-a-line-status.md).)
  *Avoid*: calling the pair a refused transfer — the bank refused nothing; the money left and came back.

- **Internal Transfer** — the company's own money moving between two of its own places: a top-up from the bank to
  the Cashfree, Cashbook or Porter wallet, unused wallet money coming back, the bank's own ledger move, the credit
  card bill paid from the bank, Cashbook moving money between its virtual account and an employee's wallet. Each
  such imported line is one **Internal Transfer record**, saying where the money came **From** and went **To** (one
  of a fixed list of places: ICICI Current Account, ICICI Bank Ledger, Cashfree Wallet, Cashbook Virtual Account,
  Cashbook Employee Wallet, Porter Wallet, ICICI Credit Card) and a short **detail** (the employee, the card's last four digits, the ledger
  numbers). The rule that recognised the line fills From and To; an Admin or Accountant Lead may also *Mark as
  Internal Transfer* by hand, with a reason, *Move* a wallet spend the import booked as an Expense to Internal Transfer
  (*Rectify*), or *Send back to Mismatched* a line wrongly marked. A record may carry **proof**: the bill of a
  wallet spend moved to Internal Transfer stays on its record, so the receipt is not lost. It is not spend
  or income, and it counts in no expense, inflow or payment figure. The two sides of one move (the bank statement
  and the wallet statement) are two records, not linked. Fixed deposit placements and closures are **not**
  Internal Transfers. (Owner, 2026-11-06, [ADR-0044](docs/adr/0044-an-internal-move-is-a-record-and-a-line-status.md).)
  *Avoid*: contra, contra entry, self transfer. Not an *Internal Transfer Memo* (ITM), which moves materials
  between projects.

- **Internal Transfer (a line status)** — the status of an imported line that is an Internal Transfer. It is
  final, like *Settled*: the match run never touches it, no open-work figure counts it, and it has its own tab,
  *Internal Transfers*. It is not *Skipped* (Skipped means there is nothing to record) and not *Settled* (nothing
  was paid or received). Every such line holds exactly one Internal Transfer record. A wallet move whose own line
  does not say the money moved is never one: it is skipped as *Bank refused*, even when an earlier statement showed
  the same move succeeding, whose line keeps its record. (Owner, 2026-11-06, [ADR-0044](docs/adr/0044-an-internal-move-is-a-record-and-a-line-status.md); refused repeats 2026-11-07.)

- **Send back to Mismatched (an Internal Transfer line)** — undoing an Internal Transfer, by an Admin or Accountant
  Lead with a typed reason: the line's Internal Transfer record is deleted and the line becomes an open
  *Mismatched* line again, showing who sent it back, when and why. It takes no other line with it: every Internal
  Transfer line holds its own record. Sending a line back is the only way a record is deleted; a record's proof is
  kept with the line. It is neither
  *Unskip* (the line was never skipped) nor *Unreconcile* (no record was settled). (Owner, 2026-11-06; one line
  only, 2026-11-07.)
  *Avoid*: unmark, unskip an internal transfer.

- **Unreconcile (an imported bank line)** — undoing a match on a settled bank line, with a typed reason, one record at a time or all at once (**Reverse all**, which changes nothing unless every record can be undone). Each record says first what will happen to it; a Project Payment goes back to *Reconciliation Pending* with its UTR and payment date cleared, and an existing Project Expense or Non-Project Expense goes back to *Reconciliation Pending* with its payment date, reference and "paid by" cleared — the status a bank line settles FROM, so the record can be matched to the right line without anyone pressing Mark as Done a second time; either is then free to match another line. A record the import itself created (a Project Inflow, a Non-Project Inflow, or a new expense) is deleted instead — unless someone edited it after the import made it — and a bank credit whose inflow was deleted can be recorded again. A **part payment** is joined back together — the leftover payment is deleted, the payment gets its full amount back and the PO's two payment terms become one — but only while the leftover is untouched; a leftover already paid by another transfer must have that transfer unreconciled first. The match record is kept, marked Reversed. A Reversed match record is history only: it never stops anyone deleting the record it names, which may then name a record that no longer exists. A live one always does, for everyone — the line must be unreconciled first, and the refusal names that line (owner, 2026-10-16). The line keeps its previous suggestion but is marked **Confirm by hand**: "Confirm all matched" leaves it out and refuses it, until a person settles it from the line itself. Unreconciling a Work Order payment **never changes its amount and never withholds tax** — see *TDS withheld*. Cashbook lines cannot be unreconciled yet. (2026-09-15, [ADR-0022](docs/adr/0022-unreconcile-and-unskip.md); the revert target amended 2026-09-16 by [Amendment B](docs/adr/0022-unreconcile-and-unskip.md).)

- **TDS withheld (on a Work Order payment)** — tax deducted at source, kept back from what a vendor is paid on a Work Order and later paid to the tax department under a challan. It is withheld **once, when the payment is approved from an earlier step**: when it is approved from *Requested*, *CEO Pending* or *Rejected*, or when it is created already *Approved*. A payment that comes back to *Approved* from *Reconciliation Pending* or *Paid* is **not** withheld from again, because that is an undo, not a decision to pay. Undoing a reconciliation no longer enters *Approved* at all — since 2026-09-16 it lands at *Reconciliation Pending* — so it is doubly clear of this rule; the *Approved* cases above are kept for every other way a payment can step back. The amount stored on the payment is the **net** figure, what actually leaves the bank; the original gross survives only on the tax record. None of these steps back removes tax already withheld. **Rejecting** a payment removes its tax record and puts its amount back to the full bill, so no tax is held for money that didn't go out; a payment whose tax is already in a TDS challan can't be rejected (2026-10-21, #1535). Tax is deposited under a challan (Pay TDS) only for *Paid* payments. A payment the CEO part-approves is the one deliberate exception: each part is taxed at its own approval, so such a payment can carry one tax record per part. A leftover created by splitting a payment in Bulk Import carries none — the tax stays withheld once, on the original. (2026-09-16, [ADR-0022 Amendment A](docs/adr/0022-unreconcile-and-unskip.md).)
- **TDS paid by company (Admin action)** — marks the tax on one Work Order payment, recorded as withheld from the vendor, as paid by the company on top instead. No amount changes: the payment still says what the vendor got, and the tax record keeps its figures. The tax then leaves the Work Order's *Amount Paid* (it was never the vendor's) and stays in its Total TDS and in *Project outflow*, so a Work Order whose vendor was paid the full bill reads its true Amount Due. Allowed before the payment is *Paid*, and after while its tax is not in a TDS challan; recorded with who did it and when. A payment whose tax was withheld can't have its amount raised; the refusal points here. (2026-10-22, #1537.)
  ⚠️ **Not the Technical Data Sheet**, which the same three letters name elsewhere in this system.
  *Avoid*: tax deducted again, re-deduction, TDS on Approved.
- **Payment Paid On (on a TDS record)** — the day the money a tax record was withheld from was paid: the Work Order or PO payment's payment date, or the Office Rent Expense's. It is filled only while that payment or Expense is *Paid* — not at *Reconciliation Pending* — and empties if it leaves *Paid*; if the payment date is corrected, it follows, even after the tax is in a challan. It is for reading, filtering and exporting the TDS register only: no figure, challan or filing rule is worked out from it. A payment split in Bulk Import shows the original payment's date, since the tax stays on the original. Shown as **Paid On** in the register. Not *Payment Approved On*, the day the tax was withheld. *Avoid*: payment date (on a TDS record), deducted on. (Owner, 2026-10-29.)

- **Payment Source** — the bank or wallet statement a payment or Expense was reconciled from: Cashfree, Cashbook, ICICI Bank Statement, Porter Statement or ICICI Credit Card Statement. When several bank lines settle one record, the line linked last names it; an unreconciled (Reversed) line never counts. A record no live bank line reaches has the source *Unknown*, shown as "—". A split payment's unpaid balance has no line of its own, so it is *Unknown* while its Paid half names the statement. Shown on Payment Done, Payment Raised By Me and All Payments, not on Reconciliation Pending. *Avoid*: payment mode (that is *Mode of Payment*, Online / Cheque). (Owner, 2026-11-06.)

- **Unskip (an imported bank line)** — bringing a skipped line back, with a typed reason; which lines may come back is decided by the **skip kind** (see *Skipped by hand*). The line goes back to matching and is checked again straight away: it may come back needing a record, matched to a record, or skipped again because its money has since been recorded. A line a bank-statement rule skipped gets no such re-check — those rules are applied when the statement is read in — so it comes back as open work, and the dialog warns that the line was read as money moving between our own accounts. (2026-09-15, [ADR-0022](docs/adr/0022-unreconcile-and-unskip.md); amended 2026-09-17 by [Amendment C](docs/adr/0022-unreconcile-and-unskip.md).)

## Porter deliveries

- **Porter Statement** — Porter's monthly export of every delivery booked on the company's Porter account, one line per order, each line naming the Porter Invoice that bills it. It is the record of what the Porter wallet actually spent: the bank only shows money moving *into* that wallet (a *Porter wallet top-up*, never a spend). Imported once a month; nothing from it is recorded unless every Porter Invoice it names agrees with it. (Owner, 2026-10-15.)
  *Avoid*: Porter payout report, Porter wallet statement.

- **Porter Invoice** — one tax invoice Porter issues for a month's completed orders in one city under one of its billing entities; a Porter Statement normally names several. Its total is the **Porter fare** of its completed orders only. (Owner, 2026-10-15.) It *agrees* with the Porter Statement when its PDF's Porter fare matches (within ₹1) and its invoice date falls between the statement's first order and seven days after its last; a GSTIN, tax or invoice-number difference does not stop it agreeing, and is shown only as a warning, since the GST is taken from the statement. (Spec #1554, 2026-10-25.)
  *Avoid*: consolidated note (Porter's own file name for it).

- **Porter Order** — one delivery booked on Porter, identified by its CRN, belonging to exactly one Porter Invoice. A completed Porter Order is recorded as exactly **one** Expense — a Project Expense when it can be attributed to a project, otherwise a Non-Project Expense — and the Porter Order keeps the delivery's details (addresses, who booked it, its fare and tax). A Porter Order is **not** itself an Expense. (Owner, 2026-10-15.)
  *Avoid*: Porter Expense, Porter transaction, trip.

- **Cancelled Porter order** — a line on a Porter Statement whose order did not complete. Porter does not bill it, so it counts toward no Porter Invoice and becomes no Expense; the import keeps it only as a skipped line. (Owner, 2026-10-15.)

- **Porter fare** — what Porter charges for an order, before GST; it is the amount the Porter wallet pays and therefore the **amount of the Expense**. Porter's GST is charged under **reverse charge**: the company, not Porter, pays it to the government, so it is never part of what Porter is paid and never part of the Expense's amount. It is kept on the Porter Order as the order's *reverse-charge GST*. (Owner, 2026-10-15.)
  *Avoid*: amount incl. GST, invoice amount (for the fare alone, which is ambiguous).

- **Not a project (a Porter Order)** — a person's deliberate choice, made while choosing projects for a Porter import, that a completed Porter Order belongs to no project, so it becomes a Non-Project Expense. It is recorded like any other choice a person makes there. A Porter Order becomes a Non-Project Expense only because a person chose Not a project for it, or because an earlier import taught a sure (Strong) Non-Project placement for the same remark and city; an order the system could not place is never made Non-Project by default, and Create waits until someone chooses. (Owner, 2026-10-25, spec #1554.)
  *Avoid*: blank project, no project found (that is the system's doubt, not a choice).

- **Rectify (an import-created expense)** — moving the Expense an import created for a statement line to where it belongs after the import: from Non-Project to a Won project, from one project to another, or from a project to Non-Project; a *Wallet spend* (or its refund), or an Expense created from a bank or Cashfree line, may also go to *Internal Transfer*, when it was really our own money moving (a card bill paid from a wallet): then no Expense is left, the line becomes an Internal Transfer, its record keeps the latest bill as its proof, and the Expense bills stay as history. Otherwise it **replaces** the Expense with one identical in money, date, reference and invoice, the account it was paid into and its approval dates, its expense type kept unless a person picks one the new ledger takes; its *Expense bills* follow it with their *Bill check*, and so do the comments people wrote on it; the import's record of the old placement is kept as reversed, with the typed reason. It is done for a completed Porter Order (the Porter Order itself never changes), for a *Wallet spend*, *Wallet refund expense* or *Wallet credit expense* (a wallet spend and its refund move together or not at all), for a *Card spend* (never a card refund, and never to Internal Transfer: a card statement is not one of our own places), and for an Expense a person created from a bank or Cashfree line with Create (never one a line was Linked to, and never a line that settled more than one record). Offered to Admin and Accountant Lead. On screen it is **Move**, worded by where the expense is now, on a Porter, Cashbook, card, bank or Cashfree line alike: "Move to a project" (from Non-Project), "Change project" (from a project), or "Move N expenses" when the lines differ; a move to Internal Transfer runs as "Move to Internal Transfer". The domain term stays Rectify. A Cashbook Move to a project may also teach the import a *Project alias*; no other Move does. (Owner, 2026-10-15; screen label #1558; Cashbook and Internal Transfer, 2026-11-25, #1757, #1762; card, #1761; bank and Cashfree, and what every Move keeps, 2026-11-26, #1760; Porter's wording, #1759; alias, #1758.)
  *Avoid*: unreconcile (which takes the Expense away and leaves the line open), re-import, edit project.

## Company credit cards

- **Credit Card Statement** — the bank's monthly statement for one company credit card, listing every spend and every credit on that card in its billing period. It is the record of what the card spent: the bank statement only shows the card's bill being paid, never what the card bought. A Credit Card Statement is known by its **card holder** and its billing period; the company receives one per card per month, and each card has one holder. The accountant decides a statement is a company card's when importing it; the company name printed on it does not decide it. (Owner, 2026-10-25; amended 2026-11-04.)
  *Avoid*: card bill, CC statement.

- **Card spend** — a line of a Credit Card Statement that is money the card paid out (a line not marked CR). Each one is recorded by the import as exactly one *Paid* **Non-Project** Expense, with no vendor, and then waits for its invoice. A person may *Rectify* (Move) it to a Won project, where it stays a card spend: it keeps its statement link, its card holder as Paid by, its place in the Credit Card invoice queue and its bills. (Owner, 2026-10-25; Move, 2026-11-25, #1761, ADR-0039 Amendment F.)

- **Card payment (a statement credit)** — money paid *into* the card to settle its bill (UPI or any other payment received, or an auto-debit return), or a cashback. It is not a spend and not a refund, so it is skipped by rule, with its reason shown. The bank's own auto-debit paying the card ("Autodebit Payment Recd.") is not a card payment but an *Internal Transfer* from the ICICI Current Account to the card. (Owner, 2026-10-25; auto-debit 2026-11-06, [ADR-0044](docs/adr/0044-an-internal-move-is-a-record-and-a-line-status.md).)

- **Paired card refund** — a credit from a merchant on the same Credit Card Statement as a spend from that same merchant of exactly the same amount. Both lines are skipped, each naming the other: the money came back, so nothing was spent. One credit cancels one spend, the latest one before it. (Owner, 2026-10-25.)

- **Unpaired card refund** — a merchant credit on a Credit Card Statement with no spend of the same merchant and exactly the same amount on that statement (a partial refund, a refund of an earlier month, or a charge reversed). It gives back money a card spend already took, so it is recorded as a *Paid* **Non-Project** Expense of minus its amount, with an expense type chosen as a card spend's is, no bill, and no link to any one spend. It is not income: income with no project is a *Non Project Inflow*. It lowers the payments dashboard's amounts but counts as no payment there (owner, 2026-11-18). Unlike a *Card spend*, it is never moved to a project: it stays Non-Project (#1761). (Owner, 2026-11-08; replaces *Unpaired card credit*, owner 2026-10-25.)
  *Avoid*: unpaired card credit, card credit, card inflow.

- **International card line** — a card spend or credit made in a foreign currency, such as a foreign
  subscription. Its amount is the rupee amount the card was charged, never the foreign amount; the foreign amount
  and currency are not kept. (Owner, 2026-11-25, #1751.)
  *Avoid*: foreign line, forex line, USD line.

## Petty-cash wallet (Cashbook)

- **Cashbook Statement** — the petty-cash wallet provider's export of every movement in the company's wallets over a period, one line per movement, with links to the bills employees attached to their spends. Only the export that carries those links is accepted; the older export without them is refused. Its links stop working a week after export, so a statement is uploaded within that week. (Owner, 2026-11-02.)
  *Avoid*: wallet statement, Obopay report, cashbook upload.

- **Line before 1 Apr 2026 (a Cashbook line)** — wallet spends are tracked only from 1 April 2026, so a Cashbook Statement line dated earlier is **left out**: it is not saved, becomes no record, and is not a skipped line. The import keeps only a count of them, shown as "N lines before 1 Apr 2026 left out" on the preview and in the import's history. A statement holding nothing else is refused, and nothing is created. A line whose date cannot be read is left out too, because nothing shows it is from 1 April 2026; the preview then says "or with no date". Such a line counts toward nothing else either: the import's period runs from its first to its last kept line, and a left-out top-up gives no old Internal Transfer record its amount. The date is fixed, not a setting, and applies to the Cashbook import only. (Owner, 2026-11-18, #1707; period and records, 2026-11-19, #1715.)
  *Avoid*: pre-April skip, cutoff skip (nothing is skipped: the line is never kept).

- **Wallet spend** — a Cashbook line where an employee paid a shop from their wallet, a *Collect payment* included (since 2026-11-18). Each one is recorded as exactly one *Paid* Expense, Project or Non-Project, and then waits for its invoice unless its bill came with it. A wallet spend recorded before invoices were chased (#1592) waits only when it is dated in this financial year, from 1 April 2026; older ones never wait. No new wallet spend is dated earlier (see *Line before 1 Apr 2026*). (Owner, 2026-11-02; this financial year, 2026-11-07.)

- **Collect payment** — a Cashbook line where a shop asked for money and the employee approved it in their payment app (Zomato, Urban Company, Blinkit). Money left the company, so it is never treated as a move between the company's own balances. It is a *Wallet spend* like any other: the import records it as one Expense, with its bills as the invoice, and it waits for its invoice when it has none. One refunded in full on the same statement is not recorded (see *Paired wallet refund*). (Owner, 2026-11-02; recorded on its own since 2026-11-18, [ADR-0015 Amendment C](docs/adr/0015-cashbook-import-creates-expenses.md). Before that it was kept open for a person to record or skip.)

- **Bill link** — a link on a wallet spend to a bill the employee attached in the wallet app. The bill becomes the Expense's invoice; two or more bills on one spend become one invoice of several pages. A bill added after the spend was imported (a **late bill**) arrives with a later statement and is attached then. Each becomes an *Expense bill* with its *Bill check*, a late bill too; one of several pages is Not checked. (Owner, 2026-11-02; Bill check, 2026-11-07.)

- **Paired wallet refund** — a refund on a Cashbook Statement that gives back the whole of a spend (exactly its amount) that the same statement records, a *Collect payment* included. Both lines are skipped, each naming the other, so neither becomes a record. A spend an earlier import already recorded never pairs: its refund is a *Wallet refund expense*. (Owner, 2026-11-02; 2026-11-18, #1709.)

- **Unknown Cashbook type** — the Skip Type of a Cashbook line whose Type the app does not know yet. Nothing is
  recorded for it, and it stays skipped, like every skip the Cashbook import makes, until the app learns that Type.
  A Cashbook move between the company's own balances that the wallet did not complete is not one of these: it is
  skipped as refused by the bank. (Owner, 2026-11-07.)
  *Avoid*: Cashbook internal movement (the old Skip Type of every non-spend Cashbook line, retired with seven others in 2026-11, #1628: their lines are Internal Transfers).

- **Unpaired wallet refund** — a refund that is not a *Paired wallet refund*: it gives back only part of a spend, or a spend from an earlier statement or already recorded, or it names no spend. It is recorded as a *Wallet refund expense*. (Owner, 2026-11-02; recorded since 2026-11-18, [ADR-0015 Amendment D](docs/adr/0015-cashbook-import-creates-expenses.md). Before that it was kept as an open line for someone to decide.)

- **Wallet refund expense** — the *Paid* Expense of minus an *Unpaired wallet refund*'s amount. It goes where the spend it names is booked: that Expense's ledger, project and expense type as they are now, an Expense a person linked the spend to included. When the spend has no Expense, or the refund names no spend, it goes where its own remark places it, as a *Wallet credit expense* does. It needs no bill, and it counts as no payment. When its spend's Expense is *Rectified*, it moves with it in the same Move, or neither moves; one whose spend was keyed in by hand stays beside it. (Owner, 2026-11-18; placed by its remark since #1720, before that always Non-Project; Move, 2026-11-25, #1757.)
  *Avoid*: negative spend, reversal.

- **Wallet credit** — money paid into an employee's wallet from outside the company (a person, a shop's refund, a sale of site scrap). It is not a move between the company's own balances, and a company top-up is never one (that is an Internal Transfer). It is recorded as a *Wallet credit expense*. (Owner, 2026-11-02; recorded since 2026-11-18, [ADR-0015 Amendment E](docs/adr/0015-cashbook-import-creates-expenses.md). Before that it was kept as an open line for someone to decide.)
- **Wallet credit expense** — the *Paid* Expense of minus a *Wallet credit*'s amount. It goes on a project when its remark names exactly one, typed from the remark; otherwise it is a Non-Project Expense typed from the remark, else Petty Cash. It needs no bill, and it counts as no payment. (Owner, 2026-11-18.)

- **Project alias** — a nickname people write in a wallet spend's remark for a Won project whose own name the remark does not carry: a shorter name, a short initialism, or a habitual misspelling. A remark naming the alias names that project. An alias names exactly one project. It is written down by hand, or learned when a person *Rectifies* a wallet spend to a project and keeps the "Next time…" box ticked: the remark's phrase then becomes that project's alias, unless it already names another project. The phrase offered is only a suggestion taken from the remark, never a word other Won projects' names share; the person edits it before it is saved. Only a wallet spend moved to a project teaches an alias: a Move of a Porter order, a card spend or a bank or Cashfree line never does, nor a Move to Non-Project or *Internal Transfer*. Case, spacing and punctuation do not make two aliases different. (Owner, 2026-11-25, #1756; learned by a Move, #1758; suggestion and Porter, 2026-11-26; card, bank and Internal Transfer, spec #1753 integration.)
  *Avoid*: project keyword, project rule (a rule gives an expense type).

- **Expense-type rule** — a word in a wallet spend's remark that gives its *Expense type*, set separately for the Project and the Non-Project ledger, so one word can mean a different type on each (courier: transport on a project, postage otherwise). When several rules' words appear, the longest word decides; when none does, or two types tie, the spend is Petty Cash. (Owner, 2026-11-25, #1756.)
  *Avoid*: keyword map, expense rule, category rule.

## Expense bills

- **Expense bill** — the bill attached to an Expense (a wallet spend, a card spend or any other Project or Non Project Expense), kept as its own record with its own approval. A replaced or rejected bill stays as history, as does one whose file is removed from its Expense; only the latest one counts. Expense bills are kept apart from *Vendor Invoices* for now and are meant to join them in one place later (ADR-0045). (Owner, 2026-11-07.) It holds the supplier's name and GSTIN, and the bill's base amount and GST beside its total, as a Vendor Invoice does; what the reader read is kept apart from what a person gave, so a later read never overwrites a person's correction. A shop with no GST has a GST of 0; one with no GSTIN has none. (Spec #1812, 2026-12-03.) Every invoice put on a Project or Non Project Expense becomes one, however it arrives (the edit dialogs, Expense Request approval, Mark as Paid, the Payment Done upload, the raiser adding it later). A card or wallet refund still needs no bill, and a Porter expense's invoice is its Porter Invoice. An Expense Request's invoice becomes an Approved bill in its approver's name when that person also approves Expense bills (they give its figures then); otherwise, an HR reviewer's approval or a request recorded without review, it waits Pending like any other. (Spec #1812, #1818, 2026-12-03.)
  *Avoid*: expense invoice, wallet invoice, card invoice.

- **Bill check** — the reading of an expense bill to see whether its total (incl. GST) equals the amount on the statement line that recorded the spend. Its result is **Matched** (within ₹1), **Mismatched**, **Not read** (the bill could not be read; the reason is kept), or **Not checked** (the spend carries several bills, or the bill is one PDF a person's dialog joined from 2 or more picked files; such a bill is not read, and its total is taken as the line amount). While the reading runs, the bill is **Checking**. A Bill check never stops a bill from being attached. The bill's number and date are taken from the bill only when it is Matched, and never over what a person typed. (Owner, 2026-11-07.) A bill on an Expense with no statement line (an ordinary expense, paid by bank) is compared with the Expense's own amount, even when bank lines settle it. (Spec #1812, #1818, 2026-12-03; joined files, owner 2026-12-05.)
  *Avoid*: invoice validation, autofill (that is the Vendor Invoice upload's form filling), AI check.

- **Expense bill approval** — an expense bill is *Pending*, *Approved* or *Rejected*, as a Vendor Invoice is. A bill the Cashbook import copies in is **approved on arrival** by the system (**auto-approved**), whatever its Bill check then says: the check is still made and its verdict and remark kept, so a mismatch stays visible, and a Matched one still fills the number and date. A wrong one is fixed by replacing it on the Expense. (Owner, 2026-11-25, #1755.) A bill a person uploads that reads Matched is approved by the system when its Bill check ends (**auto-approved**), but only when its base and GST were read too; any other bill waits in Pending Approval for Admin or an Accountant. Whoever approves a bill gives its total, base and GST (the GST may be 0), and may give or correct the supplier's name and GSTIN; a bill an Admin or Accountant Lead puts on a paid Expense from Payment Done needs the same. (Spec #1812, 2026-12-03.) A bill an Admin or Accountant Lead puts on a paid Expense from Payment Done is approved in that person's name. A rejected bill keeps its reason, and its Expense waits for a new bill again. (Owner, 2026-11-07.) Only an Expense's latest bill, once its Bill check has a result, waits for a decision; whoever approves it may first correct its number and date, which the Expense then carries too. (#1644.) A bill put on a paid Expense from Payment Done by anyone else waits like any other. The one an Admin or Accountant Lead puts there is still read, and its Bill check is kept beside the approval; it never replaces the number and date they typed. Changing only the number or date there is not a new bill. (#1643.) Who approved or rejected a bill, and when, is recorded on the bill; the rejecter's fields are the Expense bill's own, since a Vendor Invoice records no rejecter. (Story 35, spec #1637 review.)
  An Expense's Bill check and approval are those of its latest Expense bill. An Expense with no Expense bill (its bill came before launch, or it has none) has neither, shown as "—". Where an approval is shown, an auto-approved bill reads **Auto-approved**, apart from one a person approved. (#1640.)
  A PO or WO *payment* has no Bill check and shows no single bill, not even "—": one payment can cover many Vendor Invoices. (#1648.)

- **All Invoices** — Vendor Invoice Recon's list of every bill the company holds, one pill per kind: **PO** and **WO** (Vendor Invoices), **Cashbook** and **Credit Card** (Expense bills of wallet spends and card spends), **Other expenses** (Expense bills of every other Expense, paid by bank; #1818), and **Porter** (Porter Invoices, one row per invoice however many orders it bills). An Expense bill there is **Latest** (its Expense's latest bill, the one that counts) or **Replaced** (history). Porter Invoices show their own Validate result, never a Bill check or an approval. Admin and the Accountant profiles see every pill; anyone else who sees All Invoices sees PO and WO only. (#1646.)
  *Avoid*: invoice history, task history (its old names).

- **Details missing** — a filter on All Invoices' Expense bill pills: an Expense's latest bill that is approved (by a person or the system, as a Cashbook import bill is on arrival) yet lacks its total, or its base and GST (a total of 0 is no total; base and GST both 0 mean the split was not given; GST 0 beside a base is a real value), or whose Vendor is *Vendor not confirmed*. An Admin or Accountant opens one, sees the bill's file beside its Vendor, supplier name, GSTIN, total, base and GST (prefilled from the bill's own values, else the read ones) and clicks **Confirm**: the values become the bill's own, the Vendor is linked or created by the GSTIN given, and it leaves the list. Confirm never changes the bill's approval. (#1816, #1820, spec #1812.)
  *Avoid*: incomplete bills, re-approve.

- **Expense Vendor** — a Vendor the app creates from an expense invoice's supplier GSTIN, for a supplier the company does not order from: a Vendor type of its own, ID `VEN-Expense-####`, its PAN taken from its GSTIN. An Expense bill links the Vendor of any type that holds its supplier GSTIN; only when none does is an Expense Vendor created, and only from a **trusted** GSTIN: the bill read Matched, a person approved or confirmed it, or a Porter Invoice from its statement. The GSTIN must be 15 characters with a correct check digit and none of the company's own, and the trusted supplier name not blank; otherwise nothing is created and the bill keeps its supplier name and GSTIN. One GSTIN names one Vendor, so a marketplace bill (Amazon, Flipkart) gets one Expense Vendor per seller GSTIN. Never offered for an order; the credit job and bank-line suggestions skip it. An ordinary Vendor is any other type. A person's GSTIN on Approve or Confirm re-matches the bill: it moves to the Vendor that GSTIN names, and a bill they leave with no GSTIN has no Vendor. Whenever any Vendor comes to hold a GSTIN (created, or its GSTIN edited), every bill waiting with that GSTIN and no Vendor links to it. A promoted Expense Vendor keeps its GSTIN, so its promotion links nothing new. (Spec #1812, #1817, #1819, #1820, [ADR-0056](docs/adr/0056-one-vendor-per-gstin.md).)
- **Vendor Code** — a short label for a Vendor read from its GSTIN: the 6th character (the PAN's holder type: C Company, F Firm, P Individual…), the state code (1st–2nd), the PAN's four digits (8th–11th) and the 13th character, joined by "-": `29AARCA4819R2ZN` is **C-29-4819-2**. The system sets it on every save, so it follows a GSTIN edit; a Vendor with no GSTIN has none (no PAN fallback). It is **not unique**: two firms in one state whose PANs share the type letter and the four digits get the same code, and the Vendor ID (`VEN-…`) stays the key. Never typed and never on the Add / Edit Vendor forms; shown on the Vendor page, the Vendors table, Reports → Vendors and Reports → Audit View. *Avoid*: vendor ID (that is `VEN-…`). (Owner, 2026-12-05.)
- **PO/WO Vendors / Expense Vendors (Vendors page tabs)** — the Vendors page lists ordinary Vendors (Material, Service, Material & Service) under *PO/WO Vendors* and Expense Vendors under *Expense Vendors*, each with its own count, search, filters and Export; there is no "All Vendors" list. (Owner, 2026-12-05.)
  *Avoid*: expense supplier, shop vendor, one-time vendor.

- **Vendor not confirmed** — an approved Expense bill (its Expense's latest) with a supplier GSTIN, no Vendor, and no Matched read: its GSTIN is not trusted, so no Expense Vendor is made from it until a person confirms it. It shows in *Details missing* with that reason. Its GSTIN is its own, or, while no person gave its base and GST (only the system approved it, as a Cashbook import bill, or a person approved it before spec #1812 asked Approve for them), the one read. **Confirm** links the Vendor holding the GSTIN given, or creates an Expense Vendor named with the supplier name, and takes it off the list; a GSTIN no Vendor can be found or made by is refused there with the reason. A bill with no GSTIN is never Vendor not confirmed. It also stops being Vendor not confirmed by itself once any Vendor comes to hold its GSTIN. (#1820, spec #1812.)
  *Avoid*: unverified vendor, pending vendor.

- **Read again** — an Admin or Accountant Lead sends a Not read expense bill back to its Bill check: the bill is Checking again until the new result, which is treated as any first result (on a bill a person uploaded, Matched is auto-approved and anything else waits in Pending Approval; a bill approved on arrival stays approved). A Bill check whose reading **stopped** part-way (it never came back) counts as Not read, with that as its reason, so it can be read again or decided. (#1645.)
  *Avoid*: retry, re-validate, re-run.

## Vendor invoices & credit notes

- **Vendor Invoice** — a recorded vendor bill entered against a Purchase Order or a Work Order (Service Request). Distinct from a *Project Invoice*, which bills the Customer.

- **Invoice uploader** — the person who entered a Vendor Invoice, shown as **Invoice Added By** in Vendor Invoice Recon's Pending Invoice Approvals and All Invoices, and as **Invoice Uploaded By** on its PO and WO Invoices 2B Recon tabs. It is the invoice's own *uploaded by*, never the record's creator, which is Administrator on many old invoices loaded in bulk. Shown by the person's full name, or by their email when they have no name (#1647). *Avoid*: owner, created by (for this).

- **Invoice amounts (base, GST, total)** — every Vendor Invoice carries three figures: the **Invoice Base Amount** (the taxable value before GST), the **Invoice GST Amount** (all GST on the bill), and the **Invoice Amount** (the grand total incl. GST, which is what *Total Amount Invoiced* sums). All three are read from the bill by extraction and confirmed by the user, on Purchase Order and Work Order invoices alike. Base + GST need not equal the total exactly — round-off, other charges and TCS sit in the gap. The GST is IGST, or CGST + SGST, or a plain Tax line — exactly one of the three on any bill. *Avoid*: net amount, taxable amount, invoice value.

- **Vendor Invoice status** — the single field for where a Vendor Invoice sits: *Pending* → *Approved* or *Rejected*. A new invoice starts *Pending* and holds exactly one status at a time. *Rejected* never counts toward anything. **"Counts toward the invoiced total" is not one rule** — three different totals coexist, deliberately; see *Total Amount Invoiced* below before using either word.

- **Total Amount Invoiced** (`amount_invoiced`, stored on Procurement Orders and Service Requests) — the money a vendor has **billed and we have accepted**: `SUM(Vendor Invoices.invoice_amount WHERE status = 'Approved')`. *Approved only* — a *Pending* bill is not yet a liability of this kind. Credit notes are **included**, because they are stored negative and net off in the sum. It is a derived cache, recomputed from source by the Vendor Invoices doc events, never incremented by a delta. Do **not** confuse it with the two neighbouring totals that answer different questions: the invoice-approval tables total *Pending + Approved* (the two disagree on real data), and `invoice_qty` counts *Pending + Approved* **quantities** with credit notes **excluded**. Harmonising them is a bug, not a cleanup.

- **Amount Paid** (`amount_paid`, stored on Purchase Orders and Work Orders) — the money that has really reached the vendor for one order: its *Paid* Project Payments less its *Received* Vendor Refunds. A payment at *Reconciliation Pending* does not count yet, for the same reason a waiting refund does not: there is no bank proof. On a Work Order it is **what has been settled against the order**: what the vendor got **plus the TDS withheld from the vendor** on those payments, because that tax was the vendor's money, paid to the tax office for them. Tax the company pays **on top** (a Miscellaneous / Transportation Work Order) is **not** part of it: the vendor was never owed it, and it is shown beside Amount Paid instead (owner, 2026-10-19, reversing the 2026-10-15 "TDS is not part of it" ruling). A PO counts the same way: the vendor's tax recorded on its Paid payments is part of its Amount Paid, though no PO payment ever has tax withheld; the only PO tax records are on 86 old payments, which a one-time patch cut to what the vendor got. A PO payment still at the full bill with its old "tds" box filled in holds its tax inside its amount, and nothing is added on top (owner, 2026-10-21, [ADR-0034](docs/adr/0034-stored-amount-paid-is-the-one-paid-figure.md) Amendment B). What the vendor alone got is **Paid to vendor**. It is **the** paid figure of an order: every screen, report and total that shows what an order (or a set of orders) has been paid reads it, and none adds up payments again. It is a derived cache, recounted from source by every payment and refund change, never typed in by hand, and checked against its source by the *Amount Paid Mismatch* report ([ADR-0034](docs/adr/0034-stored-amount-paid-is-the-one-paid-figure.md)). (Owner, 2026-10-15.)
  *Avoid*: total paid (for anything else), amount paid till now, gross paid.

- **Paid to vendor (on a Work Order)** — the part of a Work Order's *Amount Paid* that reached the vendor's bank: Amount Paid less the TDS withheld from the vendor. Shown only as a breakdown of Amount Paid, never as a paid figure on its own. *Avoid*: net paid, amount paid (for this).

- **Amount Due** (`amount_due`, stored on both doctypes) — what is owed on an order, and **the formula differs by doctype on purpose**: a Purchase Order uses `amount_invoiced − amount_paid` ("billed to us and not yet paid"); a Work Order uses `total_amount − amount_paid` ("ordered value not yet settled"; the TDS withheld from the vendor is already inside Amount Paid, so it is not owed again), which is what WO screens have always shown and what their print footnote states (owner, 2026-10-19; before that the tax was taken off separately because Amount Paid left it out). Moving Work Orders onto the PO formula would change most rows. It may go **negative** when an order is overpaid. The split lives in one constant so neither side can drift.

- **Current Liabilities** — a **third, separate** figure: `max(0, po_amount_delivered − amount_paid)`, per PO before summing. Based on what physically **arrived**, not what was billed, and clamped at zero so an overpayment never reads as a negative liability. It is *not* Amount Due and the two disagree on roughly half of all POs. It feeds the CEO-Hold cashflow gap. **Merged, Cancelled and Inactive POs are left out**: what they delivered is counted on the PO that replaced them (owner, 2026-10-15).

- **Approved invoice** — a Vendor Invoice at status *Approved*: treated as financially committed (it counts toward the invoiced total and drives billing status). Editing or deleting one is restricted to an *Admin* — the rationale and the (deliberately uneven) enforcement live in [ADR-0014](docs/adr/0014-invoice-mutation-permissions.md). On a **Work Order** the server enforces all of it (ADR-0014 Amendment A): only the invoice-approval roles approve or reject, only Accountants and Admin edit, and only Admin changes an Approved one's amount, number or date; anyone else rejects it and uploads it again. On a **Purchase Order** only an *Invoice approver* approves or rejects, on every surface (#1638); its edits keep the rule above.

- **Invoice approver** — a person who may approve or reject a Vendor Invoice, on a Purchase Order or a Work Order: *Admin*, an Accountant or an Accountant Lead, the people who work Pending Invoice Approvals. Anyone else is refused, on the screen, in Desk and through the API. **Auto-approval** (an invoice that clears every check at upload or on a re-check is approved by the system, recorded as approved by "System") is the system's decision, not a person's, so it does not need one, whoever uploaded the invoice or pressed Re-check (#1638). On a **Work Order** the System approves by three rules instead of the PO checks (ADR-0050, ADR-0014 Amendment C): the signed copy of a *Generated invoice*, always; Approved Work Order invoices plus this one equal to the Work Order's total, ± ₹1; or equal to its *Amount Paid* (incl. TDS; base against base on a GST-on Work Order), ± ₹1. It checks them at upload, in the 05:00 daily re-check and when Re-check is pressed on the Work Order tab; when none matches, the *Not Auto-Approved Reason* column says why, with the figures, and the invoice waits for an Invoice approver. *Avoid*: approver role, invoice admin.
- **Not Auto-Approved Reason** — why the System did not approve a Pending Vendor Invoice, shown in Pending Invoice Approvals. On a Purchase Order, the checks the invoice failed; on a Work Order, which of ADR-0050's rules missed and the two figures each compared (the Work Order total or *Amount Paid* against the Approved invoices plus this one), or that a *Signed copy* is not signed. A Work Order invoice's reasons are judged again every morning, as payments move. *Avoid*: skip reason, rejection reason (that is a person's).

- **Credit Note** — a **Purchase-Order-only** Vendor Invoice variant recording a vendor credit: its amount is stored negative. It is one of two kinds, chosen by *Goods returned?*: a *Price credit* leaves the PO's invoiced quantity alone, and a *Returned-goods credit* lowers it. Work Orders (Service Requests) have no credit notes.
  - **Price credit** — a Credit Note for a lower price or a discount, with no goods coming back: it lowers the invoiced money and leaves the PO's invoiced quantity unchanged. The answer "No, only price / discount" to *Goods returned?*.
  - **Returned-goods credit** — a Credit Note for goods sent back: it also lowers the PO's invoiced quantity of the items it names. It can be recorded only when the credit note's lines are matched to the PO's items; when none is (the file could not be read, or its lines match no PO item), the credit note is a *Price credit* (owner, 2026-12-03). *Avoid*: return note (for this).

- **Generated invoice** — on a *GST-off Work Order*, the invoice the company drafts for the vendor to sign, because a vendor without a GST number cannot issue a tax invoice. It is saved as its own record (a **WO Generated Invoice**: *RA number*, type **RA** or **FINAL**, amount, invoice date, invoice number, status) and printed from that record, titled "Invoice". Its life: *Generated* → *Signed* (the vendor's **signed copy** is uploaded, which creates its Vendor Invoice) → *Approved* (that Vendor Invoice is approved). The signed copy comes in through Upload signed copy, trusted as signed and approved by the System at once, or through Add Invoice when the AI reads the generated invoice's number off the file, with its amount ± ₹1: approved by the System when the AI finds the "Authorized Signature" box signed or stamped, else left *Signed* and *Pending* for an *Invoice approver*; a number already *Signed* or *Approved* is refused as a duplicate (ADR-0050); it is *Voided* by hand before upload, with a reason, or when its Vendor Invoice is rejected. It is never edited: a wrong one is voided and a new one generated. It is deleted only on the Work Order page: an Admin may delete a *Voided* one, and deleting the Vendor Invoice its signed copy created deletes it too, whatever its status; Desk refuses both. Its amount lies between two figures, each less what is already billed or waiting (Approved and Pending Vendor Invoices, and generated invoices not yet uploaded): **at least** the Work Order's *Amount Paid* (incl. TDS, counted up to the Work Order's amount), so every paid rupee gets an invoice; **at most** the Work Order's amount, so an invoice may run ahead of payment. Once the invoices have caught up with or passed what is paid, the least is ₹0 (owner, 2026-11-06). The type is not chosen: the user enters only the amount, and the invoice that brings what is billed (counted as above) to the Work Order's amount, to within ₹10, is the **FINAL**; any other is an **RA**. A Work Order not yet fully paid may take its FINAL. At most one per Work Order; nothing is generated after it. Generate is offered only on a Work Order whose GST flag is off, and only to Admin, PMO, Procurement and Project Leads. (#1546, spec #1528, ADR-0040.) *Avoid*: tax invoice (for this), SR invoice.
- **Signed copy** — the vendor's signed or stamped print of a *Generated invoice*, booked as that invoice's one Vendor Invoice. It comes in through Upload signed copy, or through Add Invoice when the AI reads the generated invoice's number off the file. The System approves it whatever the payments (ADR-0050 rule 1), unless the AI finds its signature box empty: then only rule 2 or 3 can approve it. *Avoid*: signed upload, signed invoice.

- **RA number** — the running number of a Work Order's *generated invoices*: 1, 2, 3, … per Work Order, assigned by the system, never typed, one above the highest number the Work Order still holds (a voided invoice keeps its number; a deleted one frees it, so the next invoice takes it again when no later one holds a higher number; a gap below the highest is never filled), and not restarted by a new financial year. A FINAL takes the next number too, but prints no "RA-n" (and no "FINAL"): its invoice number is the bare one, -2 or -3 after a voided FINAL still kept (a deleted FINAL frees its place). On an older Work Order the first one starts after the highest "RA-n" already written on its *legacy print invoice number* or its Pending / Approved Vendor Invoices. "RA" is a running-account bill. *Avoid*: RA No. (typed), bill number.

- **Legacy print invoice number** — the invoice number (and date) an older Work Order kept from the retired "Generate Tax Invoice" print, from before *generated invoices* were records of their own. Nothing writes it now and no print in use shows it; an "RA-n" in it only moves the Work Order's next *RA number* past n. It is not the Work Order's invoice: a Work Order's invoices are its Vendor Invoices and its generated invoices. (#1811.) *Avoid*: saved invoice number, WO invoice number.

- **Admin (Nirmaan)** — the elevated actor these financial-mutation rules gate on: the *Administrator* user, an *Admin* or a *Software Developer* (see Users and logins). Deliberately narrower than the broader "privileged" role sets (e.g. PMO Executive, Accountant Lead) used on read/visibility surfaces.

## Work Order lifecycle

- **Finalized (Work Order)** — an *Approved* Work Order whose scope is closed: a flag on it, not a status. While finalized it cannot be amended or deleted, and its items, total, vendor, *GST flag* and terms cannot change, on the screen, in Desk or through the API, for anyone, Admin included. The one GST change allowed is *Match GST to vendor*. Payments, invoices, remarks, the Nirmaan GST, the PDF and *Generate invoice* stay open. It is set by **Finalize** and cleared only by **Revert Finalization**, each recorded as an undeletable remark; the flag cannot be ticked or unticked by hand. The Work Order page shows a banner naming what is locked, and the server refuses a locked change with the same words. *Avoid*: closed, locked, completed. (Spec #1528, #1539.)

- **Amendment (of a Work Order)** — a change to an *Approved* Work Order's items, vendor, categories or Nirmaan GST, typed with a reason in the Amend sheet, that waits for Admin or a Project Lead to **accept** it or **revert** it. Amend can't start while any payment on the Work Order is neither *Paid* nor *Rejected*; the refusal lists those payments. An amendment may not bring the total below *Amount Paid* or below the approved invoices, may not change the vendor once the Work Order has a payment that is not *Rejected* or an invoice (a Vendor Invoice not *Rejected*, or a generated invoice not *Voided*), and may not swap in a vendor on *GST Hold* (a held vendor's own Work Orders may still be amended). While it waits the Work Order is **under amendment**: it stays in All WO and the project's Work Order table with an "Under amendment" badge, and no payment can be requested on it. The approver sees the Amend sheet's reason. Accepting one that changed the vendor sets the *GST flag* from the new vendor. Reverting writes back the items, vendor, categories and Nirmaan GST from before. Each amendment's snapshot is kept and marked *Accepted* or *Reverted*. All of it is checked on the server, so Desk and the API meet the same rules. *Avoid*: revision (that is a PO's), edit, change request. (Spec #1528, #1540.)

## Work-order GST

- **GST flag (of a Work Order)** — whether a Work Order (Service Request) was raised with GST *on* or *off*. With GST on, the Work Order's total already includes 18% GST; with GST off, its total is the bare value with no GST in it. The UI labels it "Incl. GST" (Yes / No). **It follows the vendor:** on exactly when the vendor has a GST number. The server sets it at approval and when an accepted amendment changes the vendor; no one can switch it by hand, on the screen or in Desk. An existing Work Order never changes by itself: the one other way it moves is *Match GST to vendor*. It cannot be turned **off** while the Work Order's vendor has a GST number (owner, 2026-10-20), nor while the Work Order has a *GST payment* that is not deleted or a *GST Payment Request* that is *Pending*. ([ADR-0028 Amendment A](docs/adr/0028-gst-hold.md), [ADR-0030 Amendment A](docs/adr/0030-wo-gst-paid-as-its-own-payment.md).)

- **GST-off Work Order** — a Work Order whose *GST flag* is off (`gst = "false"`, labelled "GST Applicable" off on the approved WO page). A new Work Order starts GST-on; approval sets it from the vendor's GST number — off when the vendor has none. An older one can be GST-off although its vendor has a GST number (an approval bug left 46 so, and a vendor may register later); those are on the GST mismatch list for *Match GST to vendor*.

- **Match GST to vendor** — the Admin and Accountant action that sets one Approved Work Order's *GST flag* from its vendor's GST number, Finalized ones included. It only ever moves the flag towards the vendor, shows the new total and Amount Due before it is confirmed, is refused while turning GST off would orphan a *GST payment* or a *Pending* *GST Payment Request*, and is recorded as an undeletable remark on the Work Order. The Work Orders it is for are listed under All WO → *GST mismatch*: every Approved Work Order whose flag disagrees with its vendor, both directions. *Avoid*: GST switch, GST toggle. ([ADR-0028 Amendment A](docs/adr/0028-gst-hold.md).)

- **Notional GST** — the GST a GST-off Work Order *would* have carried: 18% of its total. It is not owed, paid or invoiced anywhere — a what-if figure showing how much GST was never charged on work ordered without it. A GST-on Work Order has none (its GST is real and already inside its total). Only **Approved** Work Orders count — the same set as the Work Order side of "PO + WO Amount" — so a Work Order under amendment drops out of both until it is approved again. *Avoid*: GST payable, GST liability, missing GST.

- **GST payment (on a Work Order)** — a Work Order payment that pays GST only, never base value. A payment is either a GST payment or a base payment, never a mix. No TDS is withheld from a GST payment, because TDS is only ever taken on base value. Every payment made before GST payments existed is a base payment. A GST payment is drawn from the Work Order as a whole, not from any one invoice. Since 2026-11-04 it exists only once a *GST Payment Request* is approved. ([ADR-0030](docs/adr/0030-wo-gst-paid-as-its-own-payment.md).)

- **GST Payment Request** — a request to pay a Work Order's GST, made from Request Payment ("Send to Accountant") **before any payment exists**. Its life: *Pending* → *Approved* (an Accountant, Accountant Lead or Admin approves the amount asked, which creates the *GST payment* already Approved and ready to pay, at any amount, with no L1 or CEO step (ADR-0030 Amendment B, 2026-11-18)) or *Rejected* (with a reason of at most 250 characters; nothing is created). An Approved request turns *Paid* when its payment is Paid, and back if the payment is not. Everyone's GST goes this way, the deciders' own included; only a split, a decider's Paid entry and the `Administrator` account record a GST payment directly, with its request written beside it already decided. A *Pending* request holds its amount in the *Work Order payment limit*; a *Rejected* one holds nothing. Deciders delete a Pending or Rejected request; an Approved or Paid one goes only with its payment. *Avoid*: GST approval (for the record), GST payment (before it is approved). ([ADR-0030 Amendment A](docs/adr/0030-wo-gst-paid-as-its-own-payment.md).)

- **GST Invoiced (of a Work Order)** — the GST a vendor has billed on a Work Order **and we have accepted**: the sum of the *Invoice GST Amount* over its **Approved** invoices only. It is the GST twin of *Total Amount Invoiced*, derived from the invoices and never kept by hand, so it falls again when an approved invoice is rejected, edited or deleted. It measures GST billed, not GST paid. *Avoid*: approved GST payment amount, GST pool.

- **Work Order payment limit (GST-on)** — how much may be requested on a GST-on Work Order. **Base left** = the Work Order's base value (its total without GST) minus its base payments, counted before TDS. **GST left** = the smaller of *GST Invoiced* and the Work Order's own GST, minus its GST payments. All payments together can never go above the Work Order's total incl. GST. A payment counts toward these limits at every status, *Rejected* included, until it is deleted; a *Pending* *GST Payment Request* counts toward GST left and total left too. An edit that raises a saved payment or moves it to another Work Order is held to the same limit, measured as if that payment were requested anew; lowering one never is (#1536). The Work Order's own GST caps GST left so that base value can never be paid out as GST and escape TDS. *Avoid*: payable pool, allowed payment.

- **Invoice check (on a Work Order payment)** — a new Work Order payment may be raised only while the Work Order's **raised** money is less than ₹100 above its *Total Amount Invoiced*. **Raised** is every payment on it that is not *Rejected*, base and GST alike, at any status, counted before TDS. The check looks at the Work Order **before** the new payment, so the payment itself may be any size the *Work Order payment limit* allows: a first payment (an advance) always passes, and each later one waits until approved invoices have caught up with what was raised. It applies to every Work Order, Misc and Transport included, and on every way a new payment is entered; a payment split from an existing one is not new. Nobody skips it: not Admin-profile users, not the **CEO**, not the `Administrator` system account (owner, 2026-10-30; Admin and the CEO skipped it until 2026-10-29, `Administrator` until 2026-10-30). A Work Order payment is never negative: money coming back is a *Vendor Refund*. *Avoid*: invoice gate, advance rule. (Owner, 2026-10-17, #1488.)

## Vendor holds

Two separate holds sit on a Vendor. They share the word "hold" and nothing else — never merge them in UI copy, code or reports.

- **Vendor Hold** — the *credit* hold: `vendor_status` = On-Hold when the vendor's available credit is used up. Blocks dispatch and payments on "PO Approved" POs. Set by the daily credit cron job; cleared automatically when credit frees up.

- **GST Hold** — the *GST* hold: the `gst_hold` checkbox. The daily GST cron job turns it ON for a Service or Material & Service vendor with **no GST number** whose **GST-off Work Orders** created this financial year (not Rejected) total **more than ₹15,00,000**, summed on their Work Order total. A vendor on GST Hold **cannot get a new Work Order**, nor be swapped into one by an *Amendment*; its existing Work Orders carry on. The cron job only ever turns it ON — it stays ON when the total drops, when the vendor gets a GST number and into the next financial year. Only *Remove GST Hold* (Admin) takes it off. A change by hand on the field switches no Work Order; an untick on a vendor that still qualifies is put back ON the next morning. *Avoid*: "vendor on hold" for this — that phrase means Vendor Hold. ([ADR-0028](docs/adr/0028-gst-hold.md).)

- **Remove GST Hold** — the Admin action on the Vendor page. It only clears GST Hold: it changes no Work Order, and no GST number is needed. If the vendor has registered, someone enters its GST number; its new Work Orders are then approved GST-on and its old GST-off ones appear on the GST mismatch list for *Match GST to vendor*. A vendor that still qualifies is put back on GST Hold the next morning. ([ADR-0028 Amendment A](docs/adr/0028-gst-hold.md).)

## Payees

- **Payee** — one bank account the company pays into, with the name of the person or business that holds it: account holder name, account number, IFSC, bank and branch. It is an address book entry: picking it fills in a payment's or Expense's **pay-to account**, and nothing paid points back at it. No two Payees share an account number and IFSC. A Vendor links to one Payee; one Payee may serve several Vendors (the same company listed once per branch or state). A Payee with no Vendor is used for Expenses, and, when it is a person's **own bank account**, for their Reimbursements. Every Payee has an account; someone with no bank account on record is not a Payee. When its holder moves banks, the Payee's account is edited and each edit records who made it; changing or removing a Payee never changes what was already paid. A Payee no Vendor links to may be deleted ([ADR-0033](docs/adr/0033-payee-is-one-bank-account.md)). *Avoid*: beneficiary, recipient, party, vendor bank details, bank account (for the record). (Owner, 2026-10-14; made an address book 2026-10-15.)

- **Payee type** — where a Payee was created, set once and never changed: *Users* (a person's **own bank account**, added from Raise Reimbursement), *Vendors* (a Vendor's bank details) or *Others* (anywhere else: the Payees page, an Expense's Add new payee). It records the origin, not current use: a Payee later linked to a Vendor or taken as someone's own account keeps its type. Payees made before it existed were typed once from what linked to them then. A *Users* Payee is never used on an Expense Request: its picker doesn't list them, and typing one's account in Add new payee says it can't be used (owner, 2026-10-27). (Owner, 2026-10-23.)

- **Pay-to account** — the holder name, account number, IFSC, bank and branch a PO or Work Order payment, Expense Request or Expense will be paid into, held on that record itself. It is copied from a Payee when the record is raised (a PO or Work Order payment from its Vendor's Payee), so the raiser sees where the money will go before submitting. On an Expense Request or Expense the raiser may change it until approval; after that only Accounts may, and only until it is paid. A PO or Work Order payment's is never edited by hand. If its Vendor's Payee has changed since it was raised, or it was raised with none, it takes the Vendor's current account when it is put in a bank file or marked paid, so it always records the account the money actually went to; the payer is told before that happens. Once a record is *Reconciliation Pending* or *Paid* its pay-to account says where the money went and can no longer change: for an Expense the server refuses it (2026-10-20, ADR-0033 Amendment A); for a PO or Work Order payment it is a screen rule, like **Editing a record by status**. Each change records who made it. *Avoid*: payee details, bank snapshot, paid-to. (Owner, 2026-10-15.)

- **Ineligible (payment or Expense)** — a PO or Work Order payment with no pay-to account whose Vendor has no Payee either, or an Expense of a *Required* type with no pay-to account. There is nowhere to send its money, so the payment screens don't let it be ticked, put in a bank file or marked paid until an account is added: on the Vendor's page, or with Change account on the Expense. A screen rule. (Owner, 2026-10-16.)

- **Kept out of the bank file** — an Expense of an *Optional* or *Not asked* type with no pay-to account (paid by card or cash), and any payment made by cheque. It can be ticked and marked paid, but is never put in an ICICI or Cashfree file, and the export says which rows it left out. Contrast **Ineligible**. (Owner, 2026-10-16.)

- **Expense payee** — whoever an Expense is to be paid to, named by picking an existing Payee or adding a new one, which fills in the **pay-to account**: on the Expense Request, where approval carries the account onto the Expense, or on a **Direct Expense** itself when it is recorded. A Project Expense or Expense Request may also name a Vendor; its pay-to account is then copied from that Vendor's Payee, and no other account can be typed while the Vendor is named. Each **expense type** says whether its pay-to account is *Required*, *Optional* or *Not asked*. *This replaces the 2026-08-18 rule that a request asks for no payee bank details.* (Owner, 2026-10-14; revised 2026-10-15.)

- **Own bank account** — the one Payee named on a person's user record, into which their Reimbursements are paid. A person has at most one; the Payee itself is unchanged and holds no link to the person. Only the person adds it, from Raise Reimbursement: an account already on record with nobody's name on it becomes theirs, one that is already another person's is refused, and a second is refused. The person may correct theirs (holder name, number, IFSC) from the Payee tab of their profile, unless a Vendor is also paid into it (that one Accounts changes); claims already raised keep the account they were raised with. Deleting a person keeps their account in Payees, linked to nobody, and keeps their claims, which carry their own copy of the claimant and the account ([ADR-0033 Amendment B](docs/adr/0033-payee-is-one-bank-account.md)). *Avoid*: user payee, employee account. (Owner, 2026-10-22.)

## Reimbursements

- **Reimbursement** — a Nirmaan user's claim to be repaid money they spent for work: a type (Travel, Food or Others), a title, a description (required above ₹2,000), an amount, the receipts (PDFs and pictures merged into one PDF, other files kept as they are) and the **pay-to account** copied from the **claimant**'s **own bank account**. It is never an Expense Request. It is *Pending Approval* until HR or Admin decide it (approved for the full amount, recording who approved it, or *Rejected*, final, with a reason). Approving it creates the Non-Project Expense that pays it (with no Expense Type: its link to the claim marks it), and from then on the claim carries that expense's status by the same name: *Requested* (waiting for L1), *CEO Pending*, *Approved* (waiting to be paid), *Reconciliation Pending* (marked as paid, waiting for the UTR and proof), *Paid*, or *Rejected* if the expense is rejected at a later approval (owner, 2026-11-19). Every later step happens on the Reimbursements page, on that expense. Reimbursement expenses are not listed in Project Payments & Expenses ([ADR-0040](docs/adr/0040-an-approved-reimbursement-becomes-a-non-project-expense.md) and its Amendment C, superseding [ADR-0041](docs/adr/0041-reimbursement-is-money-outside-the-ledgers.md)). The claimant may edit a claim only while it is Pending Approval, and delete it while it is Pending Approval or Rejected; a claim rejected after its first approval takes its Rejected expense with it (owner, 2026-10-27). *Avoid*: expense claim, reimbursement request, expense request (that is a different thing). (Owner, 2026-10-22; paid through a Non-Project Expense 2026-10-23.)

- **Claimant** — the person who raised a Reimbursement, always the person it repays. Taken from the login, never typed. Their name and role profile are saved on the claim when it is raised, so the claim still names them, and still goes to the right approver, if they are later renamed, move role or are deleted. *Avoid*: requester, raiser (for this record), employee. (Owner, 2026-10-22.)

- **Month total** — what a **claimant** is being reimbursed in one calendar month: the claim in hand plus their other approved claims (Requested, CEO Pending, Approved or Reconciliation Pending) and Paid claims raised in that month. Pending and Rejected claims don't count. A claim belongs to the month it was raised in, not the month it is approved. (Owner, 2026-10-28.)

- **Monthly reimbursement limit** — ₹2,000 of **month total** per claimant. Under it (₹1,999 or less), HR's approval of a claim finishes it. Once the month total reaches it (exactly ₹2,000 included), a claim HR approves also needs L1 in Payments, and the CEO above ₹50,000; every approver (HR, Admin, L1, the CEO) is warned how much the person has already been reimbursed that month and ticks to confirm before approving. It never blocks an approval. HR may approve a claim of any amount whose claimant is not in HR; Admin decides every claim raised by someone in HR, and may decide their own, and an Admin's approval counts as L1. Unrelated to the Expense and Payment amount tiers (₹15,000 / ₹50,000). Replaces the *HR approval limit* (owner, 2026-10-22), which capped what HR could approve on one claim ([ADR-0040 Amendment B](docs/adr/0040-an-approved-reimbursement-becomes-a-non-project-expense.md)). *Avoid*: HR approval limit, HR limit. (Owner, 2026-10-28.)

## Module residence

- **Placement vs residence** — *Placement* is which folder a file lives in (already legislated in CLAUDE.md). *Residence* is which single module **owns** a concept — a business calculation, a data shape, a document's state, or write-safety. A concept with no residence scatters across call sites and drifts. The residence rules (amended 2026-11-18) and the residence map live in [ADR-0010](docs/adr/0010-module-residence-rules.md).

- **Deep module** — a module whose interface is much smaller than its implementation: it owns a concept behind a narrow seam, so callers depend on the seam, not the internals. A *shallow* module (interface nearly as large as its implementation) leaks its concept to every caller. The codebase spans both: BoQ / ITM / PO-Adjustments are deep; Service Requests / Procurement are shallow.

- **Residence map** — the one-screen table (in ADR-0010) that answers "where does this go?" before code is written: calculations → a pure module; JSON/child-table shapes → one accessor; `workflow_state` → one deriver; endpoints → thin orchestrators; counts/aggregates → the database; mutations → the write-safety seam.

## Procurement approval

- **Awaiting approval (of a PR or Sent Back)** — a Procurement Request or Sent Back Category ready for line-item approval: its `workflow_state` is *Vendor Selected* or *Partially Approved* **and** at least one of its order-list items is still *Pending*. It is the single rule behind the sidebar "Approve" count and the approval screens; a PR and an SB share it (they share the order-list child table). Its one home is a single pure module (ADR-0010, rule B1) — replacing the copy of this rule that was scattered across the sidebar-count and approval endpoints.
## BoQ concurrency & directional guard

- **Upstream stage** — a BoQ pre-pricing stage whose output a later stage consumes: *Config*, *Review*, and the backward actions *re-parse*, *re-commit*, *un-finalize*, and *root-metadata* (tax treatment / version) edits. Contrast *Downstream stage*.

- **Downstream stage** — the stage that consumes an upstream stage's output. For a committed sheet the downstream stage is **Pricing** of its current committed version (*Tendering* is a later downstream stage). The BoQ phases form a one-way ladder: Config → Review → Commit → Pricing/Tendering.

- **Orphanable work** — priced cells on a sheet's *current committed version*: the work an upstream change would strand. On a re-commit they survive on the now-frozen version but are not carried into the new one (only rates copy forward, and only partially). Zero orphanable work means an upstream change is free forward progress.

- **Live (downstream)** — an orphanable sheet is *Live* when **another** user holds a fresh single-editor pricing lock on its current committed version. A *Live* directional warning names that user. Contrast *Vacated*. A lock held by the *same* user performing the upstream action does not count as Live (you are never warned about yourself).

- **Vacated (downstream)** — orphanable work exists but no other user is currently *Live* on it (nobody holds a fresh pricing lock). A *Vacated* directional warning states only the count — no name.

- **Pricing lock** — one user's hold on one sheet's committed version in the pricing editor (the *draft lock* is the same hold on the Config and Review screens). The first edit takes it; while it is *fresh* (an edit or **heartbeat** in the last 2 minutes) every other user is refused, and once *stale* another user may take it over. Once the lock is held, the holder's heartbeat and save never fail each other, even when they arrive at once, and a release or takeover waits for a holder's save already in flight; a save that overlaps the release of the lock still fails and writes nothing (#1652). *Avoid*: sheet lock (that is the deliberate *Lock sheet* action), editing lock. [[0011-boq-concurrency-locking]]

- **Heartbeat** — the open pricing screen's request, about every 30 seconds, that keeps its holder's *pricing lock* fresh while they read without editing. *Avoid*: ping, keep-alive.

- **Presence-escalated warning** — the directional guard's response: an unmissable warning that always fires when *orphanable work* exists (*Vacated* → count only) and escalates with the editor's name when the downstream stage is *Live*. It never blocks — the user may proceed after acknowledging. Surfaced at two touchpoints: on entering a pre-phase screen (a banner) and on saving within it (an interrupting confirm). [[0011-boq-concurrency-locking]]

## BoQ create-from-template & quantities

- **Template-origin BoQ** — a BoQ created by cloning the master template rather than by uploading a workbook. It has **no source spreadsheet**, so it cannot be re-parsed, and both its structure and its later priced spreadsheet are *generated*, never read back from an original. Contrast an **upload-origin BoQ**.

- **Area (quantity area)** — a named subdivision of the project (e.g. a tower or a floor) whose quantities are measured separately. Areas are **BoQ-wide** — one set for the whole BoQ — and are fixed when the BoQ is created from a template. A *single-area* BoQ has one implicit area; a *multi-area* BoQ carries a quantity per area on each line item. (Distinct from *Area structure* under sheet parsing, which maps an uploaded spreadsheet column to an area; here the areas are declared by the user at create time, not discovered from a file.)

- **Total Quantity (of a line item)** — a line item's quantity across the whole BoQ: the single entered quantity when the BoQ is single-area, and the **sum of the per-area quantities** when it is multi-area. In the multi-area case it is a *derived* total — never entered directly — and always equals the sum of the areas. In the review grid a multi-area Total updates live as the areas are typed.

- **Priced BoQ (download)** — the spreadsheet a user downloads once a BoQ is priced, carrying the entered rates and the amounts they imply. For an **upload-origin** BoQ it is the original workbook with prices stamped into it and the client's layout unchanged: every merge stays as the client drew it, and a **merged item**'s rate is written in the top cell of its merge. A rate, remark or colour stored on a merged row, or a rate aimed at a cell a merge covers, is not written, and the download says how many it left out on each sheet ([ADR-0052](docs/adr/0052-a-priced-download-keeps-every-merge-of-the-clients-file.md), which supersedes ADR-0051's split). A column the download adds (the remarks, and in the internal copy the BCS figures) goes after the client's own, in the first column where nothing is written and no merge reaches from the header row down; a title merged across the top does not count (#1786). For a **template-origin** BoQ — which has no original — it is **generated from the committed BoQ** as a plain but lightly-styled workbook, and comprises the priced trade sheets, the approved-makes list, and a computed cost summary.

- **Priced BoQ with BCS (download)** — the internal copy of an upload-origin **Priced BoQ**, for admins and the estimation team only: the same workbook with the same rates, plus what each line costs us (**BCS Cost**, **BCS Total Amount**) and the **% Margin** between the two, in columns after the client's own. It treats merged items exactly as the client download does: every merge stays, and every figure, the rate and the three BCS figures alike, is written on a merged item's top row only. A cost saved on a row below the top is left out and counted. It is never sent to a client. (#1782, [ADR-0052](docs/adr/0052-a-priced-download-keeps-every-merge-of-the-clients-file.md).) *Avoid*: BCS export, cost sheet.

## Snag tracking

- **Snag** — a single defect, incomplete item or observation recorded against a Project during a site walk (e.g. "detector cables are hanging and not properly laid"). It is a unit of work to be closed, not a financial or procurement record. A Snag belongs to exactly one Project.

- **Snag Batch** — one sheet's worth of Snags, brought into the system by a single import of one worksheet. A Batch is the unit a Snag arrives in and the unit it can be removed in. Snags outside any Batch exist only when added by hand. *Avoid*: upload, import job, snag list (the "Snag List" is the whole set for a Project, not a Batch).

- **Category (of a Snag)** — the discipline or trade a Snag belongs to as written by whoever produced the source list (e.g. *Fire & Life Safety*, *Electrical*, *Lighting*, *Documentation*). It is the source author's vocabulary, recorded verbatim; it is deliberately **not** a Nirmaan *Work Header* and carries no relationship to Work Packages. *Avoid*: work header, discipline, trade.

- **Area (of a Snag)** — the place in the building a Snag was observed, as written by the source author (e.g. *Food Box – General*, *LT Room*, *Opp. McD Shop*). Free text in the author's own words; two spellings of the same place are two Areas. *Avoid*: zone, location.

- **Snag Status** — the single field describing how far a Snag is from closed. Values: *Pending* (nothing done yet — the state every imported Snag starts in), *WIP* (being worked), *Completed* (closed), *Not Applicable* (judged not to be a real Snag, or no longer relevant). A Snag holds exactly one Status at a time.

- **Skipped row** — a row in a source worksheet that the import declined to read as a Snag ON ITS OWN,
  always with a stated reason (blank, repeated header, summary block, no description, above the header
  row). A skipped row is only ever a DEFAULT: it is shown unticked with its reason, and anyone may tick
  it, after which it is imported like any other. The importer never overrides a human's tick.

- **Remark (of a Snag)** — the one free-text field on a Snag. It arrives holding whatever the source
  author wrote against that row, and from then on it is the working note: anyone who may change the
  Snag's Status may rewrite it in the same action. It is therefore the CURRENT remark, not a record of
  the original one — an edit overwrites, and the imported text survives only in the batch's stored
  source file and the version log. Singular, because the plural collides with the import mapping's
  `remarks` key, which names an Excel COLUMN rather than any text. *Avoid*: comments, notes,
  source remarks.

- **Manual Snag** — a Snag entered by hand rather than imported, belonging to no Batch. It behaves identically to an imported Snag in every other respect.

## Technical Data Sheets (TDS)

⚠️ **"TDS" names two unrelated things in this system.** This section is the **Technical Data Sheet**:
a manufacturer's datasheet PDF for a product, kept in a shared catalogue and bundled per project into a
signed submittal report. It is **not** *TDS withheld* (tax deducted at source) above. When the context
does not make it obvious, say "Technical Data Sheet" or "tax TDS" in full.

The catalogue is three levels deep: an **Items SKU** belongs to a **TDS Item** (the group), and each
**TDS Repository Entry** is one Make's datasheet for that group. Decisions:
[ADR-0023](docs/adr/0023-tds-item-grouping-model.md) (the grouping model),
[ADR-0024](docs/adr/0024-tds-phase1-restructure-in-place-freeze-consumption.md) (Phase 1),
[ADR-0025](docs/adr/0025-tds-phase2-group-driven-consumption.md) (Phase 2),
[ADR-0026](docs/adr/0026-tds-membership-n1-owned-by-item.md) (membership).

- **TDS Item** *("TDS SKU")* — the **group**: a named set of catalogue items that one datasheet family
  covers. It belongs to **one Work Package**; its members may come from **several Categories** inside
  that package, so a TDS Item has no category of its own. It has **no Make and no datasheet** — those
  live on its Repository Entries, one per Make. **Members are optional**: a TDS Item with none is a
  *Unlinked TDS Item*. "TDS SKU" is an informal synonym; the canonical noun is **TDS Item**.
  *Avoid*: TDS group record, spec group.

- **TDS Repository Entry** — one datasheet: a **(TDS Item, Make)** pair plus its PDF and a
  *Verified / Not Verified* status. A group has at most one entry per Make.
  *Avoid*: TDS row, repository item.

- **TDS Repository** — the company-wide catalogue of TDS Items and their Repository Entries. Not tied to
  any project. Maintained by Admins.

- **Items SKU** — a row of the **Items** master (item code, name, category). It belongs to **at most one**
  TDS Item, and the **item owns that link** — a group's members are simply the items that name it
  (ADR-0026, which replaced the original many-to-many).

- **Members mirror** — a read-only copy of a group's members kept on the TDS Item, only so the Frappe
  Desk form can list them. It is **not** a second source of truth: nothing in the product reads it, and
  membership changes only by changing an item's link, never by editing the mirror (ADR-0026 Amendment B).

- **Project TDS** — the per-project workflow: picking TDS Items for a project, sending them for
  approval, and exporting the merged project TDS report PDF.

- **Project TDS row** *(`Project TDS Item List`)* — one picked **TDS Item + Make** on a project, with its
  own approval status (*New*, *Pending*, *Approved*, *Rejected*). It is a **snapshot**: the group id and
  name, make, work package and datasheet are copied onto the row when it is picked, so a signed report
  does not change when someone later edits the catalogue. A row waiting for approval is *New* only when
  approving it will add a Make to the catalogue; every other waiting row is *Pending*. Users see both as
  *Pending*, and see *Approved* as **Approved by Admin**, to tell it apart from the client's answer.

- **Client Status** — the client's answer on a Project TDS row the Admin has already approved:
  **Approved by Client** or **Rejected by Client**, or none yet. It is a second decision on top of the
  Admin's approval, not a replacement: the row stays *Approved by Admin*. Only an Admin-approved row can
  carry one. Each mark records who set it and when; a rejection may carry the client's reason. It can be
  switched between the two answers, which records who and when again; only an Admin can clear it back to
  none. A row with a Client Status **cannot be deleted by anyone**. A row *Rejected by Client* still holds
  its TDS Item + Make on the project: that Make cannot be picked again (the way back is switching the row
  to *Approved by Client*), but another Make of the same TDS Item can. (2026-10-08,
  [ADR-0025 Amendment B](docs/adr/0025-tds-phase2-group-driven-consumption.md).)
  *Avoid*: client approval, final approval, Approved (alone, for the client's answer).

- **Resolve (a rejected Project TDS row)** — fixing a row the Admin *Rejected* by switching it to another
  Make of the same TDS Item. It stays the same request, with the same request id, and goes back to waiting
  for approval as an ordinary *Pending* pick that carries the new Make's datasheet. If the row was a New
  Make, the datasheet it uploaded is discarded. Only the Make changes. The new Make must have a Repository
  Entry for this TDS Item, and must not already be on the project at any status, *Rejected* included. A
  **Project Custom** row is resolved by editing it like a request on the approval page: its name, Work
  Package, Category, Make (from the make list), BOQ line, description and datasheet may all change, but it
  stays a Project Custom item. At least one of them must change. A new datasheet is never required: once
  anything changes, the user is asked to check the current one still matches. A rename to a name already on
  the project joins that item; the name + Make must not already be on the project at any status. A legacy
  row can't be resolved. The Admin's rejection reason is kept, but it is shown
  only while the row is *Rejected*. Admin and PMO Executive may resolve, and the server checks this. A
  *Rejected* row is deleted from the same Resolve dialog, not from the table. It differs from re-sending
  the same item + Make on a new request, which replaces the rejected row with a new row under a new
  request id. (Owner, 2026-11-03; Project Custom full edit 2026-11-03.)
  *Avoid*: resubmit, reopen, edit (for this).

- **Request Type** — what a waiting Project TDS row asks the approver for: **From Repository** (an
  existing Repository Entry), **New Make** (a Make the TDS Item has no entry for yet; approval adds it to
  the catalogue), or **Project Custom** (a *Project Custom Item*; approval touches nothing outside the
  project). It matters only while the row awaits approval.
  *Avoid*: From TDS, New Item, Custom Item (as request labels).

- **Project TDS Setting** — a project's report branding: client, architect, consultant and contractor
  names and logos, used on the report cover.

- **TDS Stakeholder** — a company in the shared list a Project TDS Setting's six boxes (Client, Project
  Manager, Architect, Consultant, GC Contractor, MEP Contractor) pick from: a name, a Type and an optional
  logo. The Type only helps find it; any box may pick any company. Two names equal apart from capitals and
  extra spaces are the same company. A project keeps **its own copy** of the name and logo it picked, so a
  change to the list never reaches a project already set up. A new setup's MEP Contractor starts as
  Nirmaan. Anyone who can edit a setup can add one; only an Admin changes or removes one. (Owner, 2026-12-03.)
  *Avoid*: stakeholder master, company master, vendor (for this).

- **Import TDS from Other Project** — copying rows of another project's TDS list into this project's
  request cart as **new requests**: a pick takes its Repository Entry's datasheet today; a New Make or
  Project Custom Item brings a **copy** of its own datasheet. The source's status, Client Status and
  request id are never carried over, and nothing is saved until the cart is sent, with the send's usual
  checks. Only those who may request new (Admin, Software Developer, PMO Executive) may import a New Make or
  Project Custom row; others see it greyed. Rows from before August 2026 are not listed (the
  dialog only says how many). (Owner, 2026-12-03; 2026-12-04.)
  *Avoid*: copy project TDS, clone TDS, TDS transfer.

- **Unlinked TDS Item** — a TDS Item in the shared catalogue with **no member SKUs**. It is inferred from
  having zero members, not from a flag. Legacy `CUS-` catalogue rows became Unlinked TDS Items.
  *Avoid*: Custom Item, custom group.

- **Project Custom Item** — an item one project needs that the catalogue does not hold, recorded only on
  that project's TDS rows with its own name, work package, category, make and datasheet. It belongs to
  that project alone and **never enters the TDS Repository**, even when approved. Each row is one name +
  one Make; the same name in two Makes is two rows. (2026-10-07: reinstated; reverses ADR-0025's rule
  that every approved custom joins the shared catalogue.)
  *Avoid*: Custom Item, PCUS item, project-only custom.

- **Approval-time promotion** — approving a request for a **new Make** on an existing TDS Item writes the
  catalogue: the Make becomes a new Repository Entry, born *Verified*. Admin-only. A project can no longer
  create a new TDS Item this way; something the catalogue lacks entirely becomes a *Project Custom Item*.

- **Verified / Not Verified** — a Repository Entry's status: has this datasheet been vetted. Approving any
  project row that uses the entry marks it *Verified*. It is separate from a project row's approval
  status — every project pick still needs its own approval, whatever the entry's status.

- **Coverage** — the member items of a picked group, shown for information on the project row and the
  report (the report's *Model No.* is the members' categories, and its sample description lists the
  member names). Coverage is **read live from the catalogue** when the report is built, so it can move
  after signing; only the **datasheet** is the frozen, signed artefact. The row also keeps a frozen copy of
  the categories, used only when the group no longer exists or has no members.
  ⚠️ *Open question, 2026-09-17:* the code that freezes that category copy says it exists "so the signed
  PDF stays historically accurate", but the report prefers the live categories whenever the group still
  has members. The two intents disagree; which one is right is an owner call.

### Who can do what (TDS)

- **Admin** (and the *Software Developer*, allowed wherever Admin is) — full control of the TDS Repository (groups and entries). The
  **only** approver of Project TDS rows. Sets and clears a row's Client Status. Deletes any Project TDS
  row, at any status, unless it has a Client Status.
- **PMO Executive** — project-level manager. Uses **Request New** to request a new Make or a Project Custom Item, manages
  Project TDS setup, and may set an item's TDS group from the Items side. Sets a row's Client Status, but
  cannot clear it. Deletes Project TDS rows **at any status**, like an Admin (owner ruling, changed from
  Pending/Rejected-only), unless the row has a Client Status. Resolves a *Rejected* row, as an Admin can.
  Cannot approve, and cannot author groups or entries.
- **Project user** (leads, managers, others) — can only pick existing catalogue entries for their
  projects. No edit, no delete, no Request New.

⚠️ **The delete rules and the approver rule are screen-level only, not enforced.** Project TDS rows are
deleted straight through the standard document API with no server check, and every Nirmaan role holds
write and delete on them — so any role can delete any row, *Approved* included, through the REST API.
Approval is checked only inside the approve endpoint. Closing either gap needs a server-side check.

## Assets

- **Holder** — the one person an asset is assigned to right now. Only the holder signs its declaration, asks to
  return it and sends its monthly audit. *Avoid*: owner, user (both mean other things here).

- **Declaration** — the form the holder signs to say they have received the asset and will look after it. Every
  holder signs their own in the app, Admin included. An asset with no declaration yet is **Pending Declaration**.

- **Return Request** — the holder saying "I've given this back". The asset stays assigned until a manager
  approves (it becomes unassigned) or rejects (the holder keeps it). *Avoid*: return by.

- **Monthly audit** — once a month, the holder of an asset whose category needs it answers "Is it working?" -- with
  optional remarks if it is, a description and an optional image if it isn't -- to show the asset still exists and
  how it is. Only assigned assets with a signed declaration owe one. Until it is sent, the app is locked (the app
  access gate).

- **Audit month** — the month an audit is FOR, written `MM/YYYY`. From the 28th, a new audit is for the next
  month; an audit sent late is still for the month it belonged to.

- **Grace days** — the 28th to the 7th of the next month: an audit still unsent from the month just ended can be
  sent without counting as missed.

- **Audit Requested / Audit Fulfilled / Audit Missed** — the three audit entries in an asset's history: an audit
  was opened, sent, or not sent by the 7th after its month.

- **Overdue (audit)** — the holder has missed at least one month in a row; shown as "overdue since" the first
  missed month, and cleared when an audit is sent. There is deliberately no count of missed months.

- **Red answer / issue** — an audit answer that points to a problem: today "No, it is not working" (older audits:
  not with me, damaged, missing parts). It must carry a description (since 2026-10-21; older ones may have none).
  "2 issues" means two red answers. The audit never changes the asset's condition; people read the answers.

- **App access gate / locked app** — while a person has asset tasks pending, or (Project Manager, Project Lead and
  material procurement) no project assigned, the app shows them only the dashboard card that says what to do;
  the sidebar and every other page come back when it is done. *Avoid*: blocked user (that is Frappe's disabled
  user).

- **Asset history** — the permanent, append-only record of everything that happened to an asset. Seen by Admin
  and HR only.

## Reminders

- **Reminder** — a recurring compliance deadline (GSTR-3B, TDS, PF…) set up once: how often it falls due
  (monthly on a day, or on fixed dates for quarterly, half-yearly and custom), how many days before to remind,
  and which role profiles it is for. Switching it off stops new cycles; it keeps its last Next Due Date until
  switched back on. *Avoid*: alert, notification (reminders never use the bell), schedule (on its own).
  (Owner, 2026-07-30.)

- **Cycle** — one occurrence of a Reminder, named by its due date (the 20-Nov cycle). It appears in the Action
  Center as a task on its **Reminds On** date. One person marking it Done completes it for everyone the
  Reminder targets. A Reminder that stays on the 20th keeps every cycle on the 20th, however late an earlier one
  was done. *Avoid*: occurrence, instance, log. (Owner, 2026-10-30.)

- **Next Due Date** — the first due date from today whose cycle is not Done. Marking a cycle Done moves it to
  the following cycle at once; reopening moves it back; an overdue cycle never holds it back. A Reminder's
  schedule never restarts from the day a cycle was completed
  ([ADR-0042](docs/adr/0042-a-reminders-next-due-date-is-its-next-open-cycle.md)). *Avoid*: next reminder,
  deadline. (Owner, 2026-10-30.)

- **Reminds On** — the Next Due Date less the Reminder's remind-before days: the day the cycle's task appears
  in the Action Center. (Owner, 2026-07-30.)

- **Overdue (reminder)** — a cycle whose due date has passed without being marked Done. It stays in the Action
  Center, marked Overdue, until someone marks it Done; the Reminders page has already moved on to the next
  cycle. Not the same as **Overdue (audit)**. (Owner, 2026-10-30.)

- **Done / Reopen (cycle)** — marking a cycle Done records who completed it and when, as a permanent compliance
  record that is never deleted; Reopen returns it to pending. Once its Reminder is deleted, a Done cycle is
  history and can no longer be reopened. (Owner, 2026-07-30; deleted-reminder rule 2026-10-30.)

## Users and logins

- **Admin** — a person holding the Admin role profile, and only that profile. The Administrator login passes every
  Admin check too, but is not an Admin. A *Software Developer* is not an Admin, but wherever a rule in this glossary
  allows an Admin, it allows a Software Developer too. *Avoid*: Admin profiles (plural), counts as Admin.
  ([ADR-0055](docs/adr/0055-software-developer-profile-mirrors-admin.md); owner, 2026-11-27.)

- **Software Developer** — a person of the company's software development team, holding the Software Developer role
  profile. Allowed wherever an *Admin* is, with no exception, and included wherever Admin is picked to receive work
  or a message; every such rule names the Software Developer beside Admin. One way only: a Software Developer sees
  the reminders aimed at Admin, an Admin does not see those aimed only at Software Developers. A badge of their own;
  there is no Software Developer Lead. *Avoid*: developer admin, tech admin, IT.
  ([ADR-0055](docs/adr/0055-software-developer-profile-mirrors-admin.md); owner, 2026-11-27.)

- **Technology** — the department the software development team belongs to, a department like any other. *Avoid*:
  IT, Tech, Software. (Owner, 2026-11-27.)

- **User admin** — a person who may create users and give or change role profiles: an Admin, a Software Developer, a
  PMO Executive, an HR Executive or an HR Lead (the same people who see the Users page). A User admin may give any role
  profile, Admin included. Nobody else may, on the screen, in Desk or through the API. *Avoid*: user manager, HR access.
  (Owner, 2026-11-05; HR Lead added 2026-12-03.)

- **Nirmaan user** — a person who works in the app: one who has a Nirmaan Users record. Only Nirmaan users appear
  in the user list, hold a role profile in the app, and may log in (Administrator excepted). *Avoid*: employee,
  login, account. (Owner, 2026-11-05.)

- **Exited employee** — a person whose Nirmaan Users record was removed when they left. Their login record stays,
  because other records point to it, but it is switched off and stripped of its roles, API key and sessions.
  They are no longer a Nirmaan user: they are not in the user list, cannot log in, and never get a role profile
  back. Taking one back on (rehiring) is not supported yet
  ([ADR-0043](docs/adr/0043-an-exited-employees-login-is-switched-off-and-stripped-not-deleted.md)). *Avoid*:
  deleted user, inactive user. (Owner, 2026-11-05.)

## Background operations

- **Background operation** — a unit of work the system carries out after the screen that started it already has its
  answer back: a TDS export, a BoQ upload's parse, one engine's classification of a sheet (a Classify click
  with two engines starts two), a rate suggestion, a sheet's AI check, a daily check. It waits
  in a queue (*queued*, shown to the user as "waiting in the queue"), runs, and ends *finished*, *failed* or *lost*
  (the server stopped while running it, dropped it from the queue, or no longer has its status record). *Lost* is
  the server's best guess: when the operation's worker does end it after all, its finished or failed outcome replaces
  *lost*. Nothing replaces finished or failed. One started from a
  screen belongs to the user who started it, and only that user follows it or collects its result. A **run** (such as a
  BoQ AI Run Log or a Rate Suggestion Run) is the business record; one run can span several background operations
  (suggest, then match). *Avoid*: job (a construction project), task (the Task records and Action Center tasks),
  request, batch, reading; "worker" for the operation (a worker is the server process that runs operations).
  ([ADR-0047](docs/adr/0047-a-screen-follows-a-background-operation-by-reading-its-status-record.md).)
  (Owner, 2026-11-08.)

- **Status record** — the record of one background operation that its owner's screen reads to follow it: its state,
  its progress, and once it ends its result or the server's words on why it failed. Only the user who started the
  operation may read it; it expires after a day. A live message only tells the screen to read it now. *Avoid*: job
  status, task status. ([ADR-0047](docs/adr/0047-a-screen-follows-a-background-operation-by-reading-its-status-record.md).)
  (Spec #1654.)

- **Finished file** — the file a finished background operation leaves for its owner (a TDS export, the handover
  binder, a commission or bulk PDF download, a Snag List PDF). Only that user can collect it, by the operation, for a day after it is
  made; no link to it works for anyone else. *Avoid*: download token, temp file. (Spec #1654.)

- **One at a time per user** — the rule that a user may have only one background operation of a given kind waiting
  in the queue or running (a commission reports download, a handover binder, one handover document's download, a Snag
  List PDF), so one user cannot hold every worker. A second start of that kind is refused with words naming the one
  still being prepared; once that one ends, however it ends, the user may start again. Different kinds do not hold
  each other back: a handover binder waiting in the queue never holds back one document's download. *Avoid*: lock,
  per-user lock. (Spec #1654, follow-up on #1663 and #1664, 2026-11-19; the document's own kind, #1671.)

- **Raw enqueue** — work put on the server's queue without a background operation, so it has no status record
  and no screen can follow it. Every way of queuing work counts as one except the background-operation
  module's own, and except reading the queue to see what waits on it; the ones that stay (a cron job's rebuild,
  the statement imports) are each named with the reason. *Avoid*: direct job, plain enqueue. (#1671, widened
  #1795.)

- **Cron job** — a background operation the system starts on a fixed schedule (such as daily), not a user; it has no
  owner and no screen follows it. Always the two words. *Avoid*: bare "job" (a construction project), "daily job".
  (Owner, 2026-11-08.)

- **Action-item reconcile** — the background operation that rebuilds one project's action items (record a delivery
  note, upload a delivery challan) from its purchase orders and their delivery documents, so the project holds exactly
  one action item per obligation, Open while it is owed and Resolved once it is not. A purchase order, delivery note or
  challan change starts one, and the nightly cron job runs one per active project. **One per project at a time:** a
  second reconcile of the same project waits until the first has ended, then sees everything it did; reconciles of
  different projects never wait for each other. *Avoid*: bare "reconcile" (that is bank reconciliation), action-item
  sync, refresh. (#1651, 2026-11-30.)

- **Calls at once** — how many AI calls one background operation (a rate match's judge, the spec cards) may have
  waiting on the AI provider at the same moment; set in the BoQ AI settings. *Avoid*: concurrency, parallelism.

- **Site-wide AI call limit** — how many AI calls every background operation on the site, on every worker, may have
  waiting on the AI provider together ("Calls at once, whole site" in the BoQ AI settings). An operation's own
  *calls at once* still applies; the lower of the two holds. An operation that finds the site full waits for a free
  place; it does not stop. A place held by a worker that died is freed after a short while. *Avoid*: quota, rate
  limit (the provider's own limit). (#1718, 2026-11-18.)

## Pasted links

- **Pasted link** — the address of a document kept outside the app (mostly a shared Google Drive file, sheet or
  folder) that a person pastes in, instead of uploading the file: a project's **Drive link**, a Customer PO's link, a
  Design Tracker task's design file link, a Commission Report task's report link and a client bill's **bill document
  link**. It is kept whole, however long, and opens at that address. *Avoid*: attachment (an uploaded file), "bill
  link" for a client bill's document (a *Bill link* is a wallet spend's bill, see *Petty-cash wallet*).
  (Owner, 2026-11-09, #1680.)

- **Cut link** — a pasted link stored shortened by the old 140-character limit, so it no longer opens. It cannot be
  rebuilt from what was stored; its owner pastes it again. A link that looks long is not cut: Google's own share links
  end in `&rtpof=true&sd=true`. (#1680, 2026-11-10.)

## PR walks

- **PR walk** — a run through every change a pull request claims, on screen, as each role that uses it, once on the
  PR's head (*after*) and once on its merge base (*before*). A rerun is a new walk. *Avoid*: demo, screen test, verify
  run (one proof of one screen). (#1734, 2026-11-23.)

- **Walk page** — the one page a reviewer reads for a PR walk: its verdict, its problems, and every step's screen.
  *Avoid*: report, PR walk HTML. (#1734, 2026-11-23.)

- **Claimed change** — one thing a PR's description says it does, walked as a unit. It ends *seen*, *failed* or *not
  walked*, with the reason. *Avoid*: feature, item. (#1734, 2026-11-23.)

- **Click box** — the box on a step's screen around the control the walk clicks next. *Avoid*: highlight, target.
  (#1734, 2026-11-23.)

- **Pin** — a numbered note placed on a step's screen where something wrong, odd or worth noting shows, ranked
  *must*, *should*, *nit* or *info*, and marked *seen* or *guess*. *Avoid*: comment, annotation, finding.
  (#1734, 2026-11-23.)

- **Box sheet** — every screen of a walk in one image with its click box and pins drawn, to check by eye that each
  box sits on the control its step names. *Avoid*: contact sheet, thumbnail grid. (#1734, 2026-11-23.)

- **Least limited login** — for one role profile, the enabled login limited to the fewest projects. It may still be
  locked out of the app. *Avoid*: best user, test user. (#1734, 2026-11-23.)

- **Graduation** — after a walked PR merges, turning each of its claimed changes into a *graduated walk*, or writing
  down why it has none. Check W1 refuses a commit or merge that brings in a walked PR with a claim not graduated.
  *Avoid*: porting, promoting the walk. (Owner, 2026-11-23.)

- **Graduated walk** — a verify walk of one feature, built from the *after* half of a PR walk: it takes the env as
  an argument, picks its records and users by query, and writes `Last walked (<walk>): <date> UTC at <commit>,
  passed.` into its feature file when a full run passes. It outlives the PR and is rerun on later code. *Avoid*:
  PR walk (that one compares before and after, once). (Owner, 2026-11-23.)

- **Graduation ledger** — `.claude/skills/verify/features/graduated.json`: for each merged walked PR, each claimed
  change mapped to its graduated walk or to `skip: <reason>`. (Owner, 2026-11-23.)

## Issue decisions

- **Owner decision** — a choice the owner makes on an issue after it was written, posted on it as a comment headed
  *Decision* and its date. A later owner decision on the same point overrides an earlier one. *Avoid*: ruling,
  answer, resolution. (#1809, 2026-12-02.)

- **Decisions section** — the `## Decisions (latest wins)` section of an issue's body: one dated line per owner
  decision, newest first, each linking its comment. Where it and the rest of the body disagree, it wins. *Avoid*:
  Decisions-so-far (that is a wayfinder map's own list of context pointers). (#1809, 2026-12-02.)

## Historical matching

- **Match pool** — the priced rows (never a *merged row*) of earlier BoQs that historical matching may offer a row, with the index that finds
  them; built from the live data by a background operation and kept as one file, never in the database. *Avoid*:
  bench pool (that one is the H2 bench's own copy), cache. (DEV2-B2.)

- **Migrate mark** — the note, kept beside the match pool, of which database a migrate last finished on. A match pool
  is built only while the live database is that one: a restore makes a new database, so until the next migrate
  finishes nothing builds one, by schedule or by itself; only a person building it by hand goes past it. Every
  migrate also marks it "migrating" while it runs, so nothing builds during a migrate either, nor after one that
  failed until the next one succeeds. *Avoid*:
  ready flag, site ready (a flag inside the database would come back from the backup already set). (#1741, owner
  2026-11-25.)

- **Pool build clock** — the time a match pool build has used against the queue's hard limit on it, counted from the
  moment its background operation starts (the wait for another build included). The build's slowest step, measuring
  which fields drive a price, gets what is left of it minus a reserve for the steps after; when that is too little the
  step is skipped and the match pool is saved without those fields, and the build says so. *Avoid*: job clock (a job is
  a construction project here), timer. (#1741.)

- **Pool alarm** — the warning, written to the error log, that users may be matching against an old match pool: a
  migrate has kept the migrate mark at "migrating" for over an hour (it died, or is stuck), or the match pool was last
  built more than a day ago. Each is said once per **episode**: from the moment it becomes true until it stops (a
  migrate finishes or a new one starts; the next build lands), so it is said again only when it becomes true again. It notifies no
  one and builds nothing. Never on a dev site, whose match pool is built by hand if at all. *Avoid*: pool notification, stale-pool
  error. (#1794, owner 2026-11-28.)

## Releases

- **Release check** — the read-only verdict, PASS or FAIL, on whether a site has taken the code it runs: every patch
  in the app's patch list has run there, and every data field has its column. It lists each gap it finds and changes
  nothing. Run on production after a merge, by hand; not a step of the deploy. *Avoid*: migrate check, health check
  (that one asks whether the site is up). (#1808, owner 2026-12-02.)

- **Unrun patch** — a patch-list entry with no run recorded for it on the site, so the next migrate would run it. An
  entry is matched exactly as written, its trailing `#v2`-style tag included: changing the tag makes a new entry, which
  is unrun until a migrate runs it. A run recorded as skipped (it failed and was passed over) does not count as run.
  *Avoid*: missing patch, pending migration.

- **Data field** — a doctype field that holds a value in its doctype's own table, so it has a column there. Layout
  fields (section, column and tab breaks, headings, HTML), child-table fields and every field of a Single doctype are
  not data fields. *Avoid*: column field, real field.

## Rate Master catalogue versions

- **Catalogue asset** — one numbered, committed file holding a whole discipline's rate-master catalogue (its items and
  its category configs) as minted at that number (v1, v2, …, the newest last). Loading one makes it a site's **live
  catalogue**. *Avoid*: asset alone (an *Asset* is company equipment, see Assets), data file, backup.

- **Catalogue version held** — the number of the newest catalogue asset a site's live catalogue equals: every config
  whole, and every item on each field that asset states. Nothing records which file was loaded, so it is read from the
  content. A live catalogue equal to no catalogue asset holds no version. *Avoid*: loaded version, data version,
  backup date. (#1785.)

- **Live-catalogue version test** — a test that asserts what the live catalogue holds after a given load; that load's
  number is the version it **needs**. On a site holding an older version it skips and names both numbers; on one
  holding that version or newer, or no version at all, it runs, so a wrong catalogue still fails it. *Avoid*:
  live test (many tests read live data), known-failing test. (#1785.)

## Box tasks

- **Box task** — an agent task the laptop hands to a dev box: the agent works there in its own env, from a brief, and
  writes a report there. *Avoid*: remote task, box job. (#1807, 2026-12-02.)

- **Final report** — a box task's report whose Status is *DONE*, or *BLOCKED* with a reason, and that does not say
  "provisional" or "in progress" anywhere in its Status section, in any case (the workflow state "In Progress" and the BoQ's "provisional
  sum" included). Only a final report makes the task *finished*; a DONE one also needs its Definition of Done to
  pass. A report that is not final is a *draft*, whatever its first word. A report written before the task's latest
  **note from the laptop** is a draft too, until the agent writes it again. *Avoid*: finished report, done report.
  (#1807, 2026-12-02; #1837, 2026-12-03.)

- **Blocker** — a box task that builds a check refusing something: a lint ratchet, a CI gate, a privacy wrapper, a
  hook. Its brief says so, and names its **threat**. *Avoid*: gate task, guard task. (#1834, 2026-12-03.)

- **Threat** — what a **blocker**'s check stands against: an *accident* (a mistake, such as stale tools, a wrong path
  or a forgotten step) or an *attacker* (someone trying to get past it, as a privacy wrapper or a permission rule
  must hold). *Avoid*: risk, threat model. (#1834, 2026-12-03.)

- **Bypass hunt** — fresh agents, who wrote none of the code, trying to get past an *attacker* **blocker**'s check,
  pass after pass, until a pass finds nothing; at most 3 passes, after which a bypass still found makes the task
  BLOCKED for the owner. An *accident* blocker has none. *Avoid*: red team, pen test. (#1834, 2026-12-03.)

- **Note from the laptop** — text added to a running box task's brief after it started, under its own dated heading,
  so the brief stays the one place the agent takes instructions from. *Avoid*: message, ping. (#1807, 2026-12-02.)

- **Nudge** — the one line typed into a box agent's terminal that tells it to read the newest note from the laptop. It
  carries no instruction of its own. *Avoid*: message, orchestration send. (#1807, 2026-12-02.)

## Dev boxes & test envs

- **Box** — a machine the owner's laptop hands agent tasks to (r7, contabo, air). It holds its own copy of the repo
  and its own copy of the dev data. *Avoid*: server, VM (contabo is one, r7 is not), desktop. (#1806, 2026-12-02.)

- **Task env** — the isolated place one task's code is tested in on a box: its own checkout of a branch and its own
  database, cloned from the **env template**. It never shares a database with another task or with the box's main
  site. *Avoid*: sandbox, test site, bench (a task env has one, but is more than it). (#1806, 2026-12-02.)

- **Env template** — the copy of a box's dev data that every **task env** database is cloned from. It is rebuilt each
  time new data is loaded on the box, and holds no **AI provider key**. *Avoid*: base DB, seed, snapshot. (#1806,
  2026-12-02.)

- **AI provider key** — a secret that lets the app call a paid AI service (Anthropic's for BoQ review, Google's for
  Document AI). The box's main site keeps its keys for manual work; no **task env** or **env template** may hold one,
  since a test could spend money or print it. *Avoid*: API key (also names Map and push keys, which are not this),
  AI token. (#1806, 2026-12-02.)
